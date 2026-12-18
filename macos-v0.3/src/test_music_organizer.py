"""Integration tests for both directions of the filename organizer."""
import shutil
import errno
import os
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
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT"))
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

    def test_transcode_name_preserves_numeric_titles(self):
        from music_organizer import transcode_name
        for stem in ("01. 前奏曲", "1 - 前奏曲", "01 前奏曲", "03_前奏曲"):
            source = Path(stem + ".wav")
            self.assertEqual(transcode_name("", source, ".flac"), "前奏曲.flac")
            self.assertEqual(transcode_name("99 Luftballons", source, ".m4a"), "99 Luftballons.m4a")
        self.assertEqual(transcode_name("", Path("1989.wav"), ".flac"), "1989.flac")
        self.assertEqual(transcode_name("A/B", Path("1.wav"), ".flac"), "A_B.flac")

    def test_sanitized_template_fallback_and_unchanged(self):
        set_tags(self.source, {"title": 'a<>:"/\\|?*b. ', "track": "3", "album": "AUX"})
        item, = plan_rename([self.source], self.dest, DEFAULT_TEMPLATE)
        self.assertEqual(item.destination, self.dest.resolve() / "未知艺人" / "_AUX" / "03 - a_________b.flac")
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
            if src == lrc.resolve():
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
        crossed = []
        def cross_device(src, dst):
            if src == self.source.resolve():
                crossed.append(src)
                raise OSError(errno.EXDEV, "different volumes")
            rename(src, dst)
        with patch("music_organizer._rename_new", side_effect=cross_device):
            result, = execute_rename(plan)
        self.assertEqual(result.status, "moved")
        self.assertEqual(crossed, [self.source.resolve()])
        self.assertEqual(result.destination.read_bytes(), original)
        shutil.copy2(self.fixture, self.source)
        self.assertEqual(plan_rename([self.source], self.dest, "copy")[0].status, "conflict")
        self.assertEqual(result.destination.read_bytes(), original)

    def test_system_and_library_volume_roundtrip(self):
        # Native CI points self.directory at the selected music volume and
        # leaves tempfile's default on the system disk.
        with tempfile.TemporaryDirectory() as temporary:
            system = Path(temporary).resolve()
            library = self.directory.resolve()
            cross_device = system.stat().st_dev != library.stat().st_dev
            if os.environ.get("MUSIC_WORKBENCH_TEST_CROSS_DEVICE") == "1":
                self.assertTrue(cross_device, "Expected the library and system temp to be on separate volumes")
            source = system / "01. 往返.flac"
            shutil.copy2(self.fixture, source)
            audio = source.read_bytes()
            lyrics = "[00:01.00]跨盘歌词\r\n".encode()
            source.with_suffix(".lrc").write_bytes(lyrics)
            for folder, stem in ((library, "外置保存"), (system, "系统恢复")):
                with self.subTest(folder=folder, cross_device=cross_device):
                    plan = plan_rename([source], folder, stem)
                    self.assertEqual(plan[0].status, "ready", plan[0].reason)
                    target = folder / (stem + ".flac")
                    other = target.with_suffix(".lrc")
                    other.write_bytes(b"keep existing lyrics")
                    blocked, = execute_rename(plan)
                    self.assertEqual(blocked.status, "conflict", blocked.reason)
                    self.assertEqual(other.read_bytes(), b"keep existing lyrics")
                    self.assertFalse(target.exists())
                    self.assertEqual(source.read_bytes(), audio)
                    self.assertEqual(source.with_suffix(".lrc").read_bytes(), lyrics)
                    other.unlink()
                    # A spy preserves real filesystem operations and proves
                    # the cross-volume staging path actually copied both files.
                    with patch("music_organizer.shutil.copy2", wraps=shutil.copy2) as copied:
                        moved, = execute_rename(plan)
                    self.assertEqual(moved.status, "moved", moved.reason)
                    if cross_device:
                        self.assertEqual({call.args[0] for call in copied.call_args_list},
                                         {source, source.with_suffix(".lrc")})
                    self.assertEqual(target.stat().st_dev, folder.stat().st_dev)
                    self.assertEqual(target.read_bytes(), audio)
                    self.assertEqual(other.read_bytes(), lyrics)
                    self.assertFalse(source.exists())
                    self.assertFalse(source.with_suffix(".lrc").exists())
                    source = target

    def test_rejects_traversal_and_stale_sources(self):
        for template in ("../{title}", "/{title}", "C:/{title}", "{title.__class__}", "{track:>200d}"):
            with self.subTest(template=template), self.assertRaises(ValueError):
                plan_rename([self.source], self.dest, template)
        plan = plan_rename([self.source], self.dest, "{title}")
        set_tags(self.source, {"title": "changed"})
        self.assertEqual(execute_rename(plan)[0].status, "conflict")
        self.assertFalse(self.dest.exists())

    def test_sidecar_edit_with_same_coarse_timestamp_is_a_conflict(self):
        sidecar = self.source.with_suffix(".lrc")
        sidecar.write_bytes(b"aaaa")
        timestamp = 1_750_000_000_000_000_000
        os.utime(sidecar, ns=(timestamp, timestamp))
        plan = plan_rename([self.source], self.dest, "renamed")
        self.assertEqual(plan[0].status, "ready")
        sidecar.write_bytes(b"bbbb")
        os.utime(sidecar, ns=(timestamp, timestamp))
        result, = execute_rename(plan)
        self.assertEqual(result.status, "conflict")
        self.assertEqual(sidecar.read_bytes(), b"bbbb")
        self.assertTrue(self.source.is_file())

    def test_directory_alias_and_leaf_links(self):
        alias = self.directory / "source alias"
        try:
            alias.symlink_to(self.directory.resolve(), target_is_directory=True)
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EOPNOTSUPP) and getattr(exc, "winerror", None) != 1314:
                raise
            self.skipTest("Directory symlinks unavailable: " + str(exc))
        self.addCleanup(alias.unlink)
        linked_audio = self.directory / "linked.flac"
        linked_audio.symlink_to(self.source)
        with self.assertRaisesRegex(ValueError, "真实音频文件"):
            plan_rename([linked_audio], self.dest, "linked")
        self.assertTrue(linked_audio.is_symlink())
        self.dest.mkdir()
        outside = self.directory / "outside"
        outside.mkdir()
        (self.dest / "escape").symlink_to(outside, target_is_directory=True)
        escape, = plan_rename([alias / self.source.name], self.dest, "escape/out")
        self.assertEqual(escape.status, "conflict")
        self.assertFalse((outside / "out.flac").exists())
        self.source.with_suffix(".lrc").write_bytes(b"lyrics")
        ready, = plan_rename([alias / self.source.name, self.source], alias / self.dest.name, "renamed")
        moved, = execute_rename([ready])
        self.assertEqual(moved.status, "moved", moved.reason)
        self.assertEqual(moved.destination.with_suffix(".lrc").read_bytes(), b"lyrics")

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
            self.assertEqual(item.destination.relative_to(self.dest.resolve()).parts[1:], ("乐队 - 专辑", "a.flac"))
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
        backup = Path(result["originals"][str(self.source.resolve())]["backup"])
        self.assertEqual(backup.read_bytes(), old)
