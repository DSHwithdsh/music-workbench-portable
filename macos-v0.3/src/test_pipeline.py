"""Real local codec tests. No network, account access, or music-library changes."""
import dataclasses
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

from music_core import FOLDER_LAYOUT_LABELS, Pipeline, Settings, download_command, parse_links, rename_new, scan_folder
from music_library import scan_music_library
from mac_files import remove_entry, remove_private_tree


class UnicodeFilesystemTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "APFS symlink safety")
    def test_private_cleanup_leaves_linked_library_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            private, library = base / "private-staging", base / "library"
            private.mkdir()
            library.mkdir()
            audio = library / "original.flac"
            audio.write_bytes(b"keep")
            (private / "linked-library").symlink_to(library, target_is_directory=True)
            remove_private_tree(private)
            self.assertFalse(private.exists())
            self.assertEqual(audio.read_bytes(), b"keep")

    def test_cleanup_handles_listed_spellings_of_accented_names(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT")) as tmp:
            root = Path(tmp) / "private-staging"
            root.mkdir()
            for form, name in (("NFC", "Été"), ("NFD", "Noël")):
                album = root / unicodedata.normalize(form, name)
                album.mkdir()
                (album / unicodedata.normalize(form, "Café.flac")).write_bytes(b"music")
                listed, = (p for p in album.iterdir() if not p.name.startswith("."))
                remove_entry(listed)
                self.assertFalse(any(not p.name.startswith(".") for p in album.iterdir()))
                (album / unicodedata.normalize(form, "Déjà.cue")).touch()
            remove_private_tree(root)
            self.assertFalse(root.exists())

    def test_spelling_retry_checks_identity_and_rejects_ambiguous_siblings(self):
        folder = Path("library")
        created = folder / "Café.flac"
        listed = created.with_name(unicodedata.normalize("NFD", created.name))
        first = os.stat_result((0, 11, 3, 1, 0, 0, 1, 0, 0, 0))
        other = os.stat_result((0, 12, 3, 1, 0, 0, 1, 0, 0, 0))
        for alternative, entries, owned, succeeds in (
                (first, [listed.name], first, True),
                (other, [listed.name, created.name], first, False),
                (first, [listed.name, listed.name], first, False),
                (first, [listed.name], other, False)):
            with self.subTest(entries=entries, inode=alternative.st_ino, expected=owned.st_ino):
                with (patch("mac_files.sys.platform", "darwin"),
                      patch("mac_files.os.stat", side_effect=[first, alternative]),
                      patch("mac_files.os.listdir", return_value=entries),
                      patch("mac_files.os.unlink", side_effect=[FileNotFoundError(), None]) as unlink):
                    if succeeds:
                        remove_entry(listed, expected=owned)
                        self.assertEqual([args[0][0] for args in unlink.call_args_list], [listed, created])
                    else:
                        with self.assertRaises(OSError):
                            remove_entry(listed, expected=owned)
                        unlink.assert_called_once_with(listed)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT")))).resolve()
        self.source = self.root / "待归档.wav"
        self.target = self.root / "输出.wav"
        self.source.write_bytes(b"new")

    def force_unsupported_rename(self):
        if sys.platform != "darwin":
            self.enterContext(patch("music_core._darwin_copy_file", side_effect=shutil.copyfileobj))
            self.enterContext(patch("music_core.sys.platform", "darwin"))
        self.enterContext(patch("music_core._darwin_rename_exclusive",
                                side_effect=OSError(errno.ENOTSUP, "exclusive rename unsupported")))

    def test_existing_destination_survives_exclusive_publication(self):
        self.target.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            rename_new(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b"original")
        self.assertEqual(self.source.read_bytes(), b"new")
        self.target.unlink()
        published = rename_new(self.source, self.target)
        self.assertTrue(os.path.samestat(published, self.target.stat()))
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertFalse(self.source.exists())

    def test_unsupported_rename_preserves_metadata_and_returns_target_identity(self):
        native_mac = sys.platform == "darwin"
        if native_mac:
            subprocess.run(["/usr/bin/xattr", "-w", "com.musicworkbench.test", "marker", self.source], check=True)
        os.utime(self.source, (1_700_000_000, 1_700_000_000))
        self.force_unsupported_rename()
        self.target.write_bytes(b"other")
        with self.assertRaises(FileExistsError):
            rename_new(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b"other")
        self.target.unlink()
        source_time = self.source.stat().st_mtime_ns
        published = rename_new(self.source, self.target)
        self.assertTrue(os.path.samestat(published, self.target.stat()))
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertFalse(self.source.exists())
        if native_mac:
            self.assertEqual(self.target.stat().st_mtime_ns, source_time)
            self.assertEqual(subprocess.check_output(["/usr/bin/xattr", "-p", "com.musicworkbench.test",
                                                      self.target]).strip(), b"marker")

    def test_unsupported_rename_removes_only_its_own_failed_copy(self):
        self.force_unsupported_rename()
        observations = []
        def identity(st):
            return st.st_dev, st.st_ino, st.st_size, st.st_nlink
        def fail(src, dst):
            observations.append(("empty", identity(os.fstat(dst.fileno())), identity(os.lstat(self.target))))
            dst.write(b"partial")
            observations.append(("written", identity(os.fstat(dst.fileno())), identity(os.lstat(self.target))))
            raise OSError(errno.ENOSPC, "disk full")
        with patch("music_core._darwin_copy_file", side_effect=fail), self.assertRaises(OSError) as raised:
            rename_new(self.source, self.target)
        self.assertEqual(raised.exception.errno, errno.ENOSPC, repr(raised.exception))
        if self.target.exists():
            observations.append(("closed", identity(os.lstat(self.target))))
            self.fail(f"Partial output remains: {observations}, {getattr(raised.exception, '__notes__', [])}")
        self.assertEqual(self.source.read_bytes(), b"new")

    @unittest.skipIf(os.name == "nt", "requires rename of an open file")
    def test_failed_copy_keeps_competing_replacement_while_descriptor_is_open(self):
        self.force_unsupported_rename()
        rival = self.root / "rival.wav"
        rival.write_bytes(b"other output")
        def replace_and_fail(src, dst):
            dst.write(b"partial")
            os.replace(rival, self.target)
            raise OSError(errno.ENOSPC, "disk full")
        with patch("music_core._darwin_copy_file", side_effect=replace_and_fail), self.assertRaises(OSError) as raised:
            rename_new(self.source, self.target)
        self.assertEqual(raised.exception.errno, errno.ENOSPC)
        self.assertEqual(self.target.read_bytes(), b"other output")
        self.assertEqual(self.source.read_bytes(), b"new")

    def test_unsupported_rename_detects_competing_replacement(self):
        self.force_unsupported_rename()
        rival = self.root / "rival.wav"
        rival.write_bytes(b"somebody else's file")
        original_lstat = os.lstat
        def replace_before_commit(path, *args, **kwargs):
            if path == self.target and rival.exists():
                os.replace(rival, self.target)
            return original_lstat(path, *args, **kwargs)
        with patch("music_core.os.lstat", side_effect=replace_before_commit), self.assertRaises(FileExistsError):
            rename_new(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b"somebody else's file")
        self.assertEqual(self.source.read_bytes(), b"new")

    def test_unsupported_rename_rolls_back_if_source_cannot_be_removed(self):
        self.force_unsupported_rename()
        original_unlink = os.unlink
        def prevent_source_removal(path, *args, **kwargs):
            if path == self.source:
                raise PermissionError(errno.EACCES, "source in use")
            return original_unlink(path, *args, **kwargs)
        with patch("music_core.os.unlink", side_effect=prevent_source_removal), self.assertRaises(PermissionError):
            rename_new(self.source, self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), b"new")


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(cls.enterClassContext(tempfile.TemporaryDirectory(
            dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT")))).resolve()
        cls.enterClassContext(patch("music_core.ROOT", cls.base))
        cls.source = cls.base / "inputs" / "测试艺人" / "测试专辑"
        cls.source.mkdir(parents=True, exist_ok=True)
        cls.settings = Settings(output=str(cls.base / "output"), workers=2)
        cls.settings.check(True)

        def ff(*args):
            result = subprocess.run([str(cls.settings.ffmpeg), "-y", "-v", "error", *map(str, args)],
                                    capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise RuntimeError(result.stderr.decode("utf-8", "replace"))

        cls.ff = staticmethod(ff)
        cover = cls.base / "cover.jpg"
        ff("-f", "lavfi", "-i", "color=c=teal:s=64x64", "-frames:v", "1", cover)
        cls.track = cls.source / "01. 中文 曲目.m4a"
        ff("-f", "lavfi", "-i", "sine=frequency=997:sample_rate=96000:duration=2.5",
           "-i", cover, "-map", "0:a", "-map", "1:v", "-ac", "2", "-c:a", "alac",
           "-sample_fmt", "s32p", "-c:v", "copy", "-disposition:v", "attached_pic",
           "-metadata", "title=测试标题", "-metadata", "artist=测试艺人",
           "-metadata", "album=测试专辑", "-metadata", "lyrics=测试歌词", cls.track)
        cls.track.with_suffix(".lrc").write_text("[00:00.00]测试歌词\n", encoding="utf-8")

    def pipeline(self, name):
        output = self.base / name
        # All tests use their own output; don't erase anything from prior runs.
        suffix = 1
        while output.exists():
            output = self.base / f"{name}-{suffix}"
            suffix += 1
        return Pipeline(dataclasses.replace(self.settings, output=str(output)))

    def test_real_alac_to_flac_and_aac_metadata_and_resume(self):
        pipe = self.pipeline("roundtrip")
        pipe.convert([self.track], self.source.parent.parent, ("flac", "aac"))
        self.assertEqual([r.status for r in pipe.results], ["完成", "完成"], [r.detail for r in pipe.results])
        for result in pipe.results:
            output = Path(result.output)
            self.assertTrue(output.with_suffix(".lrc").is_file())
            _, info = pipe.run_process([pipe.settings.ffmpeg, "-hide_banner", "-i", output])
            for text in ("测试标题", "测试艺人", "测试专辑", "测试歌词", "attached pic"):
                self.assertIn(text, info)
        flac = Path(pipe.results[0].output)
        self.assertEqual(pipe.pcm_hash(self.track), pipe.pcm_hash(flac))
        aac = pipe.probe(Path(pipe.results[1].output))
        self.assertEqual((aac.codec, aac.profile, aac.rate), ("aac", "LC", 96000))
        pipe.convert([self.track], self.source.parent.parent, ("flac", "aac"))
        self.assertEqual([r.status for r in pipe.results[-2:]], ["已验证并跳过", "已验证并跳过"])
        report = pipe.finish()
        self.assertEqual(len(report["results"]), 4)
        self.assertTrue(pipe.report_path.is_file())

    def test_corrupt_owned_target_is_not_overwritten(self):
        pipe = self.pipeline("corrupt")
        pipe.convert([self.track], self.source, ("flac",))
        self.assertEqual(pipe.results[0].status, "完成", pipe.results[0].detail)
        target = Path(pipe.results[0].output)
        target.write_bytes(b"broken file")
        pipe.convert([self.track], self.source, ("flac",))
        self.assertEqual(pipe.results[-1].status, "失败")
        self.assertEqual(target.read_bytes(), b"broken file")

    def test_encoder_failure_does_not_publish_partial_output(self):
        pipe = self.pipeline("encoder-failure")
        real_run = pipe.run_process

        def fail_encoder(args, **kwargs):
            if str(args[0]) == pipe.settings.freac:
                path = Path(args[args.index("-o") + 1])
                path.write_bytes(b"partial")
                return 1, "simulated encoder failure"
            return real_run(args, **kwargs)

        with patch.object(pipe, "run_process", side_effect=fail_encoder):
            pipe.convert([self.track], self.source, ("flac",))
        self.assertEqual(pipe.results[0].status, "失败")
        self.assertFalse(list(Path(pipe.settings.output).rglob("*.flac")))
        self.assertFalse(list(Path(pipe.settings.output).rglob(".amdl-stage-*")))

    def test_cancel_does_not_start_encoder(self):
        pipe = self.pipeline("canceled")
        pipe.stop.set()
        pipe.convert([self.track], self.source, ("flac", "aac"))
        self.assertEqual([r.status for r in pipe.results], ["已取消", "已取消"])
        self.assertFalse(Path(pipe.settings.output).exists())

    def test_lossy_input_is_rejected(self):
        source = self.source / "有损.mp3"
        self.ff("-f", "lavfi", "-i", "sine=duration=1", "-c:a", "libmp3lame", source)
        pipe = self.pipeline("lossy")
        pipe.convert([source], self.source, ("flac", "aac"))
        self.assertTrue(all(r.status == "失败" and "有损" in r.detail for r in pipe.results))

    def test_192k_aac_and_corrupt_source(self):
        source = self.source / "192k.wav"
        self.ff("-f", "lavfi", "-i", "sine=sample_rate=192000:duration=1", "-ac", "2", "-c:a", "pcm_s24le", source)
        pipe = self.pipeline("highrate")
        pipe.convert([source], self.source, ("aac",))
        self.assertEqual(pipe.results[0].status, "完成", pipe.results[0].detail)
        self.assertEqual(pipe.probe(pipe.results[0].output).rate, 96000)
        broken = self.source / "broken.m4a"
        broken.write_bytes(b"broken")
        pipe.convert([broken], self.source, ("flac",))
        self.assertEqual(pipe.results[-1].status, "失败")

    def test_collision_detected_before_encoding(self):
        other = self.track.with_suffix(".flac")
        shutil.copyfile(self.track, other)
        pipe = self.pipeline("collision")
        with self.assertRaisesRegex(ValueError, "同名"):
            pipe.convert([self.track, other], self.source, ("flac",))
        self.assertFalse(pipe.results)

    def test_download_command_and_missing_service(self):
        album = "https://music.apple.com/us/album/example/123"
        song = album + "?i=456"
        links = parse_links(album + "\n" + song + "\n" + song)
        self.assertEqual(len(links), 2)
        self.assertNotIn("-song", download_command(self.settings, album, self.base))
        self.assertIn("-song", download_command(self.settings, song, self.base))
        with self.assertRaises(ValueError):
            parse_links("https://music.apple.com.evil.example/album/123")
        pipe = self.pipeline("service")
        with patch("music_core.service_status", return_value={10020: False, 20020: False}):
            with self.assertRaisesRegex(ValueError, "尚未就绪"):
                pipe.download(links, ("flac",))

    def test_scan_excludes_generated_outputs(self):
        pipe = self.pipeline("scan")
        output = Path(pipe.settings.output)
        (output / "FLAC").mkdir(parents=True)
        (output / "FLAC" / "generated.flac").write_bytes(b"x")
        (output / "._Track.flac").touch()
        (output / ".Trashes").mkdir()
        (output / ".Trashes" / "Track.flac").touch()
        self.assertFalse(scan_folder(output, output))

    def staged_download(self, pipe, presets, source=None, observe=None):
        run = pipe.run_process
        def downloader(args, **kwargs):
            if str(args[0]) != str(pipe.settings.downloader):
                return run(args, **kwargs)
            folder = Path(args[args.index("-alac-save-folder") + 1])
            self.assertTrue(folder.is_relative_to(Path(pipe.settings.output) / ".staging" / pipe.id))
            dest = folder / "Disc 1" / self.track.name
            dest.parent.mkdir()
            shutil.copyfile(source or self.track, dest)
            dest.with_name("._" + dest.name).write_bytes(b"AppleDouble")
            shutil.copyfile(self.track.with_suffix(".lrc"), dest.with_suffix(".lrc"))
            if observe:
                observe()
            return 0, ""
        with patch.object(pipe, "run_process", side_effect=downloader), patch("music_core.service_status", return_value={10020: True, 20020: True}):
            pipe.download([{"url": "https://music.apple.com/us/song/id/41", "kind": "song"}], presets, prepared=True)

    def test_download_layout_matrix_and_verified_publication(self):
        for layout in FOLDER_LAYOUT_LABELS:
            for presets in ((), ("flac",), ("flac", "aac")):
                with self.subTest(layout=layout, presets=presets):
                    pipe = self.pipeline(layout)
                    pipe.settings.folder_layout = layout
                    root = Path(pipe.settings.output)
                    self.staged_download(pipe, presets, observe=lambda: self.assertEqual(scan_music_library(root), []))
                    self.assertEqual(pipe.downloads[0]["status"], "完成", pipe.downloads)
                    self.assertFalse((root / ".staging").exists())
                    self.assertEqual(len(pipe.results), max(1, len(presets)))
                    for result in pipe.results:
                        profile = {"alac": "ALAC", "flac": "FLAC", "aac": "AAC-LC 256k"}[result.preset]
                        base = root / profile if layout == "legacy_task" or len(presets) > 1 else root
                        album = {"artist_album": Path("测试艺人/测试专辑"), "flat_album": Path("测试艺人 - 测试专辑"),
                                 "flat": Path(), "legacy_task": Path(pipe.id, "001", "Disc 1")}[layout]
                        name = self.track.with_suffix(".flac" if result.preset == "flac" else ".m4a").name
                        target = base / album / name
                        self.assertEqual(Path(result.output), target)
                        self.assertTrue(target.is_file())
                        self.assertEqual(target.with_suffix(".lrc").read_bytes(), self.track.with_suffix(".lrc").read_bytes())
                    self.assertEqual(len(scan_music_library(root)), len(pipe.results))

    def test_download_preserves_collision_and_rejects_invalid_alac(self):
        pipe = self.pipeline("flat-conflict")
        pipe.settings.folder_layout = "flat"
        root = Path(pipe.settings.output)
        root.mkdir()
        existing = root / self.track.name
        existing.write_bytes(b"original")
        existing.with_suffix(".lrc").write_bytes(b"keep")
        self.staged_download(pipe, ())
        self.assertEqual(pipe.downloads[0]["status"], "完成")
        self.assertNotEqual(Path(pipe.results[0].output), existing)
        self.assertEqual(existing.read_bytes(), b"original")
        self.assertEqual(existing.with_suffix(".lrc").read_bytes(), b"keep")
        corrupt = self.base / "incomplete.m4a"
        corrupt.write_bytes(b"partial")
        for presets in ((), ("flac",)):
            failed = self.pipeline("invalid-download")
            self.staged_download(failed, presets, source=corrupt)
            self.assertEqual(failed.downloads[0]["status"], "失败")
            self.assertEqual(scan_music_library(failed.settings.output), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
