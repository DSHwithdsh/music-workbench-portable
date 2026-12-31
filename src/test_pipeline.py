"""Real local codec tests. No network, account access, or music-library changes."""
import dataclasses
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from music_core import FOLDER_LAYOUT_LABELS, Pipeline, Settings, download_command, parse_links, scan_folder
from music_library import scan_music_library
from test_music_tags import fixture_settings


class BundledToolsTests(unittest.TestCase):
    def test_legacy_tool_paths_are_ignored_and_not_saved(self):
        import music_core as core

        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "settings.json"
            config.write_text(json.dumps(dict(amdl_root="old-amdl", freac="old.exe",
                                              output="音乐库", transcode_output="转码", workers=3)))
            with patch.object(core, "CONFIG", config):
                settings = core.Settings.load()
                self.assertEqual(Path(settings.freac), core.ROOT / "tools/freac/freaccmd.exe")
                self.assertTrue(settings.downloader.is_relative_to(core.ROOT / "tools/amdl"))
                settings.save()
                saved = json.loads(config.read_text(encoding="utf-8"))
                self.assertFalse({"amdl_root", "freac"} & saved.keys())
                self.assertEqual((saved["output"], saved["transcode_output"], saved["workers"]),
                                 ("音乐库", "转码", 3))


class SidecarRetryTests(unittest.TestCase):
    def test_disk_full_retry_repairs_sidecars_without_encoding(self):
        import music_core as core
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(core, "ROOT", root))
        pipe = Pipeline(Settings(output=str(root)))
        source, target = root / "input.wav", root / "output.wav"
        source.write_bytes(b"synthetic audio")
        source.with_suffix(".lrc").write_bytes(b"[00:01]lyrics")
        source.with_suffix(".txt").write_bytes(b"plain text")
        info = core.AudioInfo("pcm_s16le", 44100, "stereo", 1)
        self.enterContext(patch.object(pipe, "probe", return_value=info))
        self.enterContext(patch.object(pipe, "validate_audio"))
        self.enterContext(patch.object(core.engine, "write_metadata", return_value=""))

        def render(pipe, src, staged, *args, **kwargs):
            staged.write_bytes(src.read_bytes())
            return {}

        def disk_full(reader, writer):
            writer.write(reader.read(3))
            raise OSError(28, "disk full")

        def encode():
            return pipe.encode(source, target, core.engine.resolve_profile("wav"), core.engine.DspOptions(),
                               (info, core.source_identity(source)), metadata=({}, []))

        renderer = self.enterContext(patch.object(core.engine, "render", side_effect=render))
        with patch.object(shutil, "copyfileobj", side_effect=disk_full), self.assertRaisesRegex(OSError, "disk full"):
            encode()
        self.assertTrue(target.is_file())
        self.assertFalse(target.with_suffix(".lrc").exists())
        self.assertFalse(list(root.glob(".amdl-sidecar-*")))
        record = json.loads(target.with_suffix(".wav.amdl.json").read_text(encoding="utf-8"))
        self.assertEqual(encode().status, "已验证并跳过")
        target.with_suffix(".lrc").write_bytes(b"[00")
        target.with_suffix(".txt").unlink()
        self.assertEqual(encode().status, "已验证并跳过")
        for ext in (".lrc", ".txt"):
            self.assertEqual(target.with_suffix(ext).read_bytes(), source.with_suffix(ext).read_bytes())
            self.assertEqual(record["sidecars"][ext], core.file_hash(source.with_suffix(ext)))
        # A previous release could leave a partial copy without any sidecar entries.
        record.pop("sidecars")
        target.with_suffix(".wav.amdl.json").write_text(json.dumps(record), encoding="utf-8")
        target.with_suffix(".lrc").write_bytes(b"[00")
        target.with_suffix(".txt").write_bytes(b"unrelated")
        self.assertEqual(encode().status, "已验证并跳过")
        self.assertEqual(target.with_suffix(".lrc").read_bytes(), source.with_suffix(".lrc").read_bytes())
        self.assertEqual(target.with_suffix(".txt").read_bytes(), b"unrelated")
        renderer.assert_called_once()


class IntegrationTests(unittest.TestCase):
    def test_staging_receipt_does_not_skip_a_download(self):
        from music_core import file_hash
        pipe = self.pipeline("staging-history")
        url = "https://music.apple.com/cn/song/test/190035"
        path = Path(pipe.settings.output) / ".staging" / "pending.m4a"
        path.parent.mkdir(parents=True)
        shutil.copy2(self.track, path)
        old = {"url": url, "verified": [{"path": str(path), "sha256": file_hash(path)}]}
        pipe.report_path.write_text(json.dumps({"downloads": [dict(old, status="完成"), old]}), encoding="utf8")
        self.assertEqual([i["url"] for i in pipe.prepare_downloads([url])], [url])
        self.assertFalse(pipe.downloads)

    def test_legacy_mono_aac_is_not_a_256k_receipt(self):
        pipe = self.pipeline("legacy")
        mono = self.base / "单声道.wav"
        self.ff("-f", "lavfi", "-i", "sine=frequency=720:duration=2", "-ac", "1", mono)
        # Check recognition without depending on encoder support for 256k mono.
        from music_core import source_identity, file_hash
        import freac_engine as engine
        target = self.base / "legacy.m4a"
        target.write_bytes(b"unchanged")
        receipt = target.with_name(target.name + ".amdl.json")
        identity = source_identity(mono)
        receipt.write_text(json.dumps({"source": identity, "sha256": file_hash(target),
                            "spec": {"version": 1, "encoder": "aac", "profile": "AAC-LC 128kbps/channel"}}))
        with self.assertRaises(FileExistsError):
            pipe.encode(mono, target, engine.resolve_profile("aac"), engine.DspOptions(),
                        (pipe.probe(mono), identity), result_id="aac")
        self.assertEqual(target.read_bytes(), b"unchanged")

    def test_silent_child_times_out_and_next_command_runs(self):
        pipe = self.pipeline("deadline")
        pipe.process_timeout = 1
        with self.assertRaisesRegex(TimeoutError, "超时"):
            pipe.run_process([pipe.settings.ffmpeg, "-nostdin", "-v", "error", "-re", "-f", "lavfi",
                              "-i", "anullsrc", "-t", "15", "-f", "null", "-"], stream=True)
        pipe.process_timeout = 30
        self.assertEqual(pipe.run_process([pipe.settings.ffmpeg, "-version"])[0], 0)

    def test_orphan_receipt_and_exclusive_publication(self):
        import music_core
        pipe = self.pipeline("receipt race")
        dest = Path(pipe.settings.output) / "FLAC" / "测试标题.flac"
        dest.parent.mkdir(parents=True)
        receipt = dest.with_name(dest.name + ".amdl.json")
        receipt.write_bytes(b"external")
        self.assertEqual(pipe.transcode(self.track, "flac").status, "失败")
        self.assertEqual(receipt.read_bytes(), b"external")
        self.assertFalse(dest.exists())
        receipt.unlink()
        publish = music_core.rename_new
        def competing_write(source, target):
            if target == receipt:
                receipt.write_bytes(b"other writer")
            publish(source, target)
        with patch("music_core.rename_new", side_effect=competing_write):
            self.assertEqual(pipe.transcode(self.track, "flac").status, "失败")
        self.assertFalse(dest.exists())
        self.assertEqual(receipt.read_bytes(), b"other writer")

    def test_scan_skips_hidden_staging_and_preserves_special_names(self):
        tmp = self.base / "中文 & [卷] #"
        tmp.mkdir()
        visible = tmp / "题目 & [01] #.flac"
        visible.touch()
        (tmp / "._bad.flac").touch()
        (tmp / ".cache").mkdir()
        (tmp / ".cache/test.flac").touch()
        self.assertEqual(scan_folder(tmp, self.base / "out"), [visible])

    @classmethod
    def setUpClass(cls):
        cls.base = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.enterClassContext(patch("music_core.ROOT", cls.base))
        cls.source = cls.base / "inputs" / "测试艺人" / "测试专辑"
        cls.source.mkdir(parents=True, exist_ok=True)
        cls.settings = dataclasses.replace(fixture_settings(cls.base / "output"), workers=2)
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
            self.assertEqual(output.stem, "测试标题")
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

    def test_shared_title_keeps_both_tracks(self):
        first = self.base / "01. 前奏.m4a"
        second = self.base / "02. 前奏.m4a"
        for path in (first, second):
            shutil.copyfile(self.track, path)
        pipe = self.pipeline("shared-title")
        pipe.convert([first, second], self.base, ("flac",))
        self.assertEqual({Path(r.output).name for r in pipe.results}, {"测试标题.flac", "测试标题 (2).flac"})
        again = Pipeline(pipe.settings)
        again.convert([second, first], self.base, ("flac",))
        self.assertEqual([r.status for r in again.results], ["已验证并跳过"] * 2)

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
                        name = "测试标题" + Path(result.output).suffix if presets else self.track.name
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
