"""Integration tests for both directions of the filename organizer."""
import shutil
import errno
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from music_core import file_hash
from music_organizer import (DEFAULT_TEMPLATE, apply_extracted_tags, apply_legacy_plan, execute_rename,
                             flatten_legacy_task_folders, plan_legacy_task_folders, plan_rename, preview_extract_tags)
from music_tags import TagWriter, read_track, set_tags
from test_music_tags import fixture_settings


class OrganizerTests(unittest.TestCase):
    def test_transcode_name_preserves_numeric_titles(self):
        from music_organizer import transcode_name
        for stem in ("01. 前奏曲", "1 - 前奏曲", "01 前奏曲", "03_前奏曲"):
            source = Path(stem + ".wav")
            self.assertEqual(transcode_name("", source, ".flac"), "前奏曲.flac")
            self.assertEqual(transcode_name("99 Luftballons", source, ".m4a"), "99 Luftballons.m4a")
        self.assertEqual(transcode_name("", Path("1989.wav"), ".flac"), "1989.flac")
        self.assertEqual(transcode_name("A/B", Path("1.wav"), ".flac"), "A_B.flac")

    def test_coarse_timestamp_same_size_change_blocks_rename(self):
        import os
        from music_organizer import _plan_move
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            src, dst = root / "初 & [1].flac", root / "目标.flac"
            src.write_bytes(b"first")
            os.utime(src, (1710000000, 1710000000))
            item = _plan_move(src, dst, root, False)
            src.write_bytes(b"later")
            os.utime(src, (1710000000, 1710000000))
            self.assertEqual(execute_rename([item])[0].status, "conflict")
            self.assertEqual(src.read_bytes(), b"later")
            self.assertFalse(dst.exists())

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        cls.settings = fixture_settings(cls.base / "library")
        cls.fixture = cls.base / "fixture.flac"
        subprocess.run([str(cls.settings.ffmpeg), "-v", "error", "-f", "lavfi", "-i",
                        "sine=duration=0.4", str(cls.fixture)], check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.source = self.directory / "01. Song.flac"
        shutil.copy2(self.fixture, self.source)
        self.dest = self.directory / "library"

    def test_sanitized_template_fallback_and_unchanged(self):
        set_tags(self.source, {"title": 'a<>:"/\\|?*b. ', "track": "3", "album": "AUX"})
        item, = plan_rename([self.source], self.dest, DEFAULT_TEMPLATE)
        self.assertEqual(item.destination, self.dest / "未知艺人" / "_AUX" / "03 - a_________b.flac")
        self.assertEqual(item.status, "ready")
        self.assertFalse(self.dest.exists())
        same, = plan_rename([self.source], self.directory, "01. Song")
        self.assertEqual(same.status, "unchanged")

    def test_execute_moves_audio_and_sidecar_byte_exactly(self):
        lrc = self.source.with_suffix(".lrc")
        lrc.write_bytes(b"[00:00.00]Hello")
        before = file_hash(self.source)
        plan = plan_rename([self.source], self.dest, DEFAULT_TEMPLATE)
        self.assertTrue(lrc.is_file())
        item, = execute_rename(plan)
        self.assertEqual(item.status, "moved")
        self.assertEqual(file_hash(item.destination), before)
        self.assertEqual(item.sidecar_lrc_dst.read_bytes(), b"[00:00.00]Hello")
        self.assertFalse(self.source.exists())
        self.assertFalse(lrc.exists())
        self.assertEqual(execute_rename(plan)[0].status, "conflict")

    def test_conflicts_with_other_tracks_and_late_sidecar(self):
        other = self.directory / "Other.flac"
        shutil.copy2(self.source, other)
        plan = plan_rename([self.source, other], self.dest, "{album}")
        self.assertEqual([p.status for p in plan], ["conflict", "conflict"])
        self.assertFalse(self.dest.exists())
        plan = plan_rename([self.source], self.dest, "new")
        self.dest.mkdir()
        orphan = self.dest / "new.lrc"
        orphan.write_bytes(b"keep")
        self.assertEqual(execute_rename(plan)[0].status, "conflict")
        self.assertEqual(plan_rename([self.source], self.dest, "new")[0].status, "conflict")
        self.assertEqual(orphan.read_bytes(), b"keep")
        self.assertTrue(self.source.exists())

    def test_rollback_when_second_move_fails(self):
        import music_organizer
        lrc = self.source.with_suffix(".lrc")
        lrc.write_bytes(b"keep")
        plan = plan_rename([self.source], self.dest, "new")
        move = music_organizer._move_new
        def fail_sidecar(src, dst):
            if src == lrc:
                raise PermissionError("locked")
            move(src, dst)
        with patch("music_organizer._move_new", side_effect=fail_sidecar):
            self.assertEqual(execute_rename(plan)[0].status, "conflict")
        self.assertTrue(self.source.exists())
        self.assertTrue(lrc.is_file())
        self.assertFalse(plan[0].destination.exists())

    def test_cross_volume_copy_verifies_and_never_replaces(self):
        import music_organizer
        plan = plan_rename([self.source], self.dest, "copy")
        original = self.source.read_bytes()
        rename = music_organizer._rename_new
        def cross_device(src, dst):
            if src == self.source:
                raise OSError(errno.EXDEV, "different volumes")
            rename(src, dst)
        with patch("music_organizer._rename_new", side_effect=cross_device):
            result, = execute_rename(plan)
        self.assertEqual(result.status, "moved")
        self.assertEqual(result.destination.read_bytes(), original)
        shutil.copy2(self.fixture, self.source)
        self.assertEqual(plan_rename([self.source], self.dest, "copy")[0].status, "conflict")
        self.assertEqual(result.destination.read_bytes(), original)

    def test_rejects_traversal_and_stale_sources(self):
        for template in ("../{title}", "/{title}", "C:/{title}", "{title.__class__}", "{track:>200d}"):
            with self.subTest(template=template), self.assertRaises(ValueError):
                plan_rename([self.source], self.dest, template)
        plan = plan_rename([self.source], self.dest, "{title}")
        set_tags(self.source, {"title": "changed"})
        self.assertEqual(execute_rename(plan)[0].status, "conflict")
        self.assertFalse(self.dest.exists())

    def legacy_track(self, relative):
        path = self.dest / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.fixture, path)
        set_tags(path, {"album_artist": "乐队", "album": "专辑"})
        path.with_suffix(".lrc").write_bytes(b"lyrics")
        return path

    def test_flatten_preview_collision_hidden_and_empty_cleanup(self):
        task_id = "20261130-110509-ab0123"
        task = self.dest / "FLAC" / task_id
        good = self.legacy_track(Path("FLAC", task_id, "001/deep/01.flac"))
        good.with_name(good.name + ".amdl.json").write_bytes(b'{"sha256":"fixture"}')
        blocked = self.legacy_track(Path(task_id, "002/02.flac"))
        hidden = [self.legacy_track(Path(prefix, task_id, "03.flac")) for prefix in (".staging", ".hidden")]
        target = self.dest / "乐队/专辑/01.flac"
        orphan = target.with_name("02.lrc")
        orphan.parent.mkdir(parents=True)
        orphan.write_bytes(b"keep")
        plan = plan_legacy_task_folders(self.dest)
        self.assertEqual(sorted(i.status for i in plan[0]), ["conflict", "ready"])
        self.assertTrue(good.exists())
        self.assertFalse(target.exists())
        with patch("music_core.service_status") as ports:
            result = apply_legacy_plan(plan)
            self.assertEqual(result, dict(moved=1, skipped=1, errors=[]))
            self.assertEqual(flatten_legacy_task_folders(self.dest), dict(moved=0, skipped=1, errors=[]))
            ports.assert_not_called()
        self.assertFalse(task.exists())
        self.assertFalse(task.parent.exists())
        self.assertTrue(all(p.is_file() for p in [blocked, *hidden]))
        self.assertEqual(orphan.read_bytes(), b"keep")
        self.assertEqual(target.with_suffix(".lrc").read_bytes(), b"lyrics")
        self.assertEqual(target.with_name(target.name + ".amdl.json").read_bytes(), b'{"sha256":"fixture"}')

    def test_flatten_multi_profile_tasks_and_late_conflict(self):
        task = "20201130-213512-a70"
        for profile in ("FLAC", "custom_123"):
            self.legacy_track(Path(profile, task, "001/disc/a.flac"))
        plan = plan_legacy_task_folders(self.dest, "flat_album")
        for item in plan[0]:
            self.assertEqual(item.destination.relative_to(self.dest).parts[1:], ("乐队 - 专辑", "a.flac"))
        blocked = plan[0][0]
        blocked.destination.parent.mkdir(parents=True)
        blocked.destination.write_bytes(b"late")
        self.assertEqual(apply_legacy_plan(plan), dict(moved=1, skipped=1, errors=[]))
        self.assertEqual(blocked.destination.read_bytes(), b"late")
        self.assertTrue(blocked.source.is_file())
        self.assertEqual(flatten_legacy_task_folders(self.dest, "flat_album"), dict(moved=0, skipped=1, errors=[]))

    def test_extract_filename_and_folder_patterns(self):
        cases = (("Radio - Sun", "{artist} - {title}", {"artist": "Radio", "title": "Sun"}),
                 ("04 - Sun", "{track} - {title}", {"track": "04", "title": "Sun"}),
                 ("04. Sun", "{track}. {title}", {"track": "04", "title": "Sun"}),
                 ("Artist/Album/04 - Sun", DEFAULT_TEMPLATE,
                  {"album_artist": "Artist", "album": "Album", "track": "04", "title": "Sun"}),
                 ("[Sun] + Radio", "[{title}] + {artist}", {"title": "Sun", "artist": "Radio"}),
                 ("x - Sun", "{track} - {title}", {}))
        for name, pattern, fields in cases:
            path = self.directory / (name + ".flac")
            self.assertEqual(preview_extract_tags([path], pattern), [(path, fields)])

    def test_extracted_tags_transaction_and_pcm(self):
        with patch("music_tags.ROOT", self.directory), patch("music_core.ROOT", self.directory):
            writer = TagWriter(self.settings)
        old = self.source.read_bytes()
        pcm = writer.pipeline.pcm_hash(self.source)
        preview = preview_extract_tags([self.source], "{track}. {title}")
        self.assertEqual(self.source.read_bytes(), old)
        result, = apply_extracted_tags(preview, writer=writer)
        saved = read_track(self.source)
        self.assertEqual((saved["tag_title"], saved["track"]), ("Song", "1"))
        self.assertEqual(writer.pipeline.pcm_hash(self.source), pcm)
        backup = Path(result["originals"][str(self.source)]["backup"])
        self.assertEqual(backup.read_bytes(), old)
