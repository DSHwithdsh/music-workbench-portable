"""Offline integration tests using the shipped encoders and real tag containers."""
import dataclasses
import json
import os
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

import freac_engine as engine
import music_core
from mac_files import remove_private_tree
from music_core import Pipeline, Settings
from music_tags import mutagen
from mutagen.id3 import APIC, COMM, TALB, TCOM, TIT2, TPE1, TXXX, USLT


class MetadataIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.wav = self.root / "disc.wav"
        self.write_pcm(1)
        self.pipe = Mock()
        self.pipe.run_process.return_value = (0, "")
        self.pipe.prepare_source.side_effect = lambda p: (None, music_core.source_identity(p))
        self.pipe.settings.transcode_presets = []

    def write_pcm(self, sample):
        with wave.open(str(self.wav), "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", ""))
            wav.writeframes(bytes([sample, 0]) * 8000)

    def test_cue_encodings_and_explicit_override(self):
        cue = self.root / "disc.cue"
        for encoding, artist, title in (
                ("cp1252", "Mötley", "Metal"), ("cp1252", "Café", "Jazz"),
                ("utf-8", "周杰伦", "晴天"), ("utf-8-sig", "测试", "晴天"),
                ("gbk", "周杰伦", "晴天"), ("gbk", "测试", "A晴天B"),
                ("gbk", "M鰐ley", "测试")):
            with self.subTest(encoding=encoding, artist=artist):
                raw = (f'PERFORMER "{artist}"\nFILE "disc.wav" WAVE\n'
                       f'TRACK 01 AUDIO\nTITLE "{title}"\nINDEX 01 00:00:00\n').encode(encoding)
                cue.write_bytes(raw)
                sheet = engine.parse_cue(cue)
                self.assertEqual((sheet.encoding, sheet.performer, sheet.tracks[0].title),
                                 (encoding, artist, title))
                if artist == "Mötley":
                    forced = engine.parse_cue(cue, encoding="gbk")
                    self.assertEqual((forced.encoding, forced.performer), ("gbk", "M鰐ley"))
                    self.assertEqual(engine._parse_cue(cue, None, None, forced.encoding), forced)

    def test_id3_languages_and_timed_lyrics_roundtrip(self):
        from mutagen.id3 import SYLT
        target = self.root / "out.wav"
        target.write_bytes(self.wav.read_bytes())
        audio = mutagen.File(self.wav)
        audio.add_tags()
        frames = [USLT(lang="eng", desc="", text="English"), USLT(lang="jpn", desc="", text="日本語"),
                  COMM(lang="eng", desc="", text=["one", "two"]), COMM(lang="jpn", desc="", text=["注釈"]),
                  USLT(lang="eng", desc="alternate", text="translation"),
                  COMM(lang="eng", desc="notes", text=["recording"]),
                  SYLT(lang="eng", desc="sync", encoding=1, format=2, type=1, text=[("a", 7), ("b", 300)])]
        for frame in frames:
            audio.tags.add(frame)
        audio.save()
        metadata = engine.read_metadata(self.wav, self.pipe)
        self.assertFalse(engine.write_metadata(target, *metadata, reset_gain=True))
        saved = mutagen.File(target).tags
        self.assertEqual(set(saved), {f.HashKey for f in frames})
        for frame in frames:
            actual = saved[frame.HashKey]
            for attr in ("lang", "desc", "text") + (("encoding", "format", "type") if isinstance(frame, SYLT) else ()):
                self.assertEqual(getattr(actual, attr), getattr(frame, attr))
        with patch.object(mutagen, "File", return_value=Mock(tags={})):
            note = engine.write_metadata(target, *metadata)
        for kind in ("USLT", "COMM", "SYLT"):
            self.assertIn(kind, note)

    def test_cue_rejects_equal_duration_pcm_and_ignored_cue_edits(self):
        import os
        cue = self.wav.with_suffix(".cue")
        cue.write_bytes(b'FILE "disc.wav" WAVE\nTRACK 01 AUDIO\nINDEX 01 00:00:00\n')
        sheet = engine.parse_cue(cue)
        before = self.wav.stat()
        self.write_pcm(2)
        os.utime(self.wav, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, "预览后"):
            engine.split_cue(sheet, self.root, pipeline=self.pipe)
        sheet = engine.parse_cue(cue)
        cue.write_bytes(cue.read_bytes() + b"REM ignored\n")
        with self.assertRaisesRegex(ValueError, "预览后"):
            engine.split_cue(sheet, self.root, pipeline=self.pipe)
        self.pipe.encode.assert_not_called()


class ProfileTests(unittest.TestCase):
    def test_cue_ignores_appledouble_during_automatic_file_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio, sidecar = root / "整轨.flac", root / "._整轨.flac"
            audio.touch()
            sidecar.touch()
            self.assertEqual(engine._cue_audio(root / "整轨.cue", "original.wav", None), audio)

    def test_cue_automatic_selection_ignores_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "another.wav").touch()
            (root / "disc.wav").symlink_to(root / "another.wav")
            with self.assertRaises(FileNotFoundError):
                engine._cue_audio(root / "disc.cue", "missing.wav", None)

    def test_windows_relative_cue_reference_keeps_subfolder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "Disc 1" / "整轨.wav"
            audio.parent.mkdir()
            audio.touch()
            self.assertEqual(engine._cue_audio(root / "record.cue", r"Disc 1\整轨.wav", None), audio)

    def test_builtins_and_aliases(self):
        self.assertEqual(set(engine.BUILTIN_PROFILES), {
            "flac", "aac_256", "aac_320", "aac_128", "mp3_320", "mp3_v0", "opus_192", "alac", "wavpack", "wav"})
        self.assertIs(engine.resolve_profile("aac"), engine.BUILTIN_PROFILES["aac_256"])
        self.assertEqual(engine.resolve_profile("flac").compression, 5)
        for profile in engine.BUILTIN_PROFILES.values():
            self.assertEqual(profile, engine.TranscodeProfile.from_dict(profile.to_dict()))
            self.assertTrue(profile.extension.startswith("."))

    def test_old_settings_and_custom_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(music_core, "CONFIG", Path(tmp) / "settings.json"):
            music_core.CONFIG.write_text('{"storefront":"jp","workers":2}', encoding="utf-8")
            settings = Settings.load()
            self.assertEqual(settings.active_transcode_preset, "aac_256")
            self.assertEqual(settings.transcode_output, "")
            self.assertEqual(settings.effective_transcode_output, Path(settings.output))
            dsp = engine.DspOptions("44100", "24", "replaygain")
            profile = engine.save_custom_preset(settings, "档案", "flac", compression=8, dsp=dsp)
            settings.dsp_sample_rate, settings.dsp_bit_depth, settings.dsp_loudness = "44100", "24", "replaygain"
            settings.save()
            loaded = Settings.load()
            self.assertEqual(engine.DspOptions.from_settings(loaded), dsp)
            self.assertEqual(engine.resolve_profile(loaded.active_transcode_preset, loaded.transcode_presets), profile)
            self.assertEqual((loaded.storefront, loaded.workers), ("jp", 2))
            for changes in ({"compression": 9}, {"bitrate": 128}):
                with self.assertRaises(ValueError):
                    engine.save_custom_preset(loaded, "Invalid", "flac", **changes)
            with self.assertRaises(ValueError):
                engine.save_custom_preset(loaded, "FLAC", "flac")
            engine.delete_custom_preset(loaded, profile.id)
            loaded.save()
            self.assertEqual(Settings.load().transcode_presets, [])
            self.assertEqual(Settings.load().active_transcode_preset, "aac_256")


class NativeCodecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT")))
        cls.addClassCleanup(remove_private_tree, cls.base)
        root_patch = patch.object(music_core, "ROOT", cls.base)
        root_patch.start()
        cls.addClassCleanup(root_patch.stop)
        settings = Settings()
        settings.check()
        cls.settings = settings
        pipe = Pipeline(settings)
        cls.source = cls.base / "整轨.wav"
        cls.cover = cls.base / "cover.png"
        for args in (["-f", "lavfi", "-i", "aevalsrc=0.125*sin(2*PI*997*t):s=48000:d=3.1",
                      "-ac", "2", "-c:a", "pcm_s24le", "-metadata", "genre=Classical", cls.source],
                     ["-f", "lavfi", "-i", "color=c=teal:s=16x16", "-frames:v", "1", cls.cover]):
            code, output = pipe.run_process([settings.ffmpeg, "-nostdin", "-v", "error", *args])
            if code:
                raise RuntimeError(output)
        wav = mutagen.File(cls.source)
        wav.add_tags()
        for frame in (TIT2(text=["原曲"]), TALB(text=["专辑"]), TPE1(text=["艺人"]), USLT(text="歌词"),
                      COMM(lang="und", desc="", text=["录音"]), TCOM(text=["作曲者"]),
                      TXXX(desc="replaygain_album_gain", text=["+4.00 dB"]),
                      APIC(mime="image/png", type=3, data=cls.cover.read_bytes())):
            wav.tags.add(frame)
        wav.save()

    def setUp(self):
        self.output = self.base / self._testMethodName
        self.pipe = Pipeline(dataclasses.replace(self.settings, output=str(self.output)))

    def encode(self, preset, dsp=None):
        result = self.pipe.transcode(self.source, preset, dsp)
        self.assertEqual(result.status, "完成", result.detail)
        return Path(result.output)

    def test_all_native_profiles_and_encoder_routes(self):
        for key, p in engine.BUILTIN_PROFILES.items():
            with self.subTest(profile=key), patch.object(self.pipe, "run_process", wraps=self.pipe.run_process) as run:
                out = self.encode(p)
                media = mutagen.File(out)
                self.assertEqual(media.info.channels, 2)
                info = self.pipe.probe(out)
                self.assertEqual(info.rate, 48000)
                if p.lossless:
                    self.assertEqual(info.bits, 24)
                self.assertAlmostEqual(media.info.length, 3.1, delta=.075)
                fields, covers = engine.read_metadata(out, self.pipe)
                for tag, value in (("title", "原曲"), ("artist", "艺人"), ("lyrics", "歌词"), ("genre", "Classical"),
                                   ("composer", "作曲者"), ("comment", "录音")):
                    self.assertEqual(fields[tag], [value])
                self.assertEqual(covers, [self.cover.read_bytes()])
                exe = self.settings.ffmpeg if key == "alac" else self.settings.freac
                self.assertTrue(any(str(c.args[0][0]) == str(exe) for c in run.call_args_list))
                if key == "mp3_320":
                    self.assertEqual(media.info.bitrate, 320000)
                self.assertEqual(self.pipe.transcode(self.source, p).status, "已验证并跳过")

    def test_dsp_resample_depth_and_tag_preservation(self):
        for key in ("flac", "alac", "wavpack", "wav"):
            for depth in ("16", "24"):
                with self.subTest(profile=key, depth=depth):
                    p = engine.save_custom_preset(self.pipe.settings, f"{key} {depth}", key)
                    out = self.encode(p, {"sample_rate": "44100", "bit_depth": depth})
                    info = self.pipe.probe(out)
                    self.assertEqual((info.rate, info.bits, info.layout), (44100, int(depth), "stereo"))
                    self.assertAlmostEqual(mutagen.File(out).info.length, 3.1, delta=.001)
                    fields, pictures = engine.read_metadata(out, self.pipe)
                    self.assertEqual((fields["title"], pictures), (["原曲"], [self.cover.read_bytes()]))

    def test_replaygain_loudnorm_and_lossy_dsp(self):
        out = self.encode("flac", engine.DspOptions(loudness="replaygain"))
        self.assertEqual(self.pipe.pcm_hash(out), self.pipe.pcm_hash(self.source))
        self.assertRegex(mutagen.File(out)["replaygain_track_gain"][0], r"[+-][\d.]+ dB")
        self.assertGreater(float(mutagen.File(out)["replaygain_track_peak"][0]), 0)
        self.assertNotIn("replaygain_album_gain", mutagen.File(out))
        norm = self.encode("wav", engine.DspOptions(loudness="ebu_r128"))
        self.assertNotEqual(self.pipe.pcm_hash(norm), self.pipe.pcm_hash(self.source))
        self.assertNotIn("replaygain_album_gain", engine.read_metadata(norm, self.pipe)[0])
        for p, rate in (("mp3_v0", "44100"), ("opus_192", "48000"), ("aac_128", "44100")):
            with self.subTest(profile=p):
                out = self.encode(p, engine.DspOptions(rate, "16"))
                self.assertEqual(self.pipe.probe(out).rate, int(rate))
                self.assertEqual(engine.read_metadata(out, self.pipe)[1], [self.cover.read_bytes()])

    def cue(self, encoding="utf-8-sig"):
        path = self.output / "整轨.cue"
        path.parent.mkdir(exist_ok=True)
        path.write_text('REM DATE 2026\nREM GENRE "爵士"\nPERFORMER "乐队"\nTITLE "冬日"\n'
                        'FILE "整轨.flac" WAVE\n TRACK 01 AUDIO\n TITLE "序曲"\n INDEX 01 00:00:00\n'
                        ' TRACK 02 AUDIO\n TITLE "雪"\n PERFORMER "嘉宾"\n INDEX 00 00:00:74\n INDEX 01 00:01:17\n'
                        ' TRACK 03 AUDIO\n TITLE "终章"\n INDEX 01 00:02:38\n', encoding=encoding)
        return path

    def test_cue_frames_tags_art_and_pcm_boundaries(self):
        cue = self.cue("gbk")
        shutil.copyfile(self.source, cue.with_suffix(".wav"))  # exact stem, different extension from FILE
        cover = cue.parent / "folder.jpg"
        code, output = self.pipe.run_process([self.settings.ffmpeg, "-v", "error", "-i", self.cover, cover])
        self.assertEqual(code, 0, output)
        sheet = engine.parse_cue(cue, self.pipe.probe)
        self.assertEqual([t.start_sec for t in sheet.tracks], [0, 92 / 75, 188 / 75])
        tracks = engine.split_cue(sheet, self.output, "flac", pipeline=self.pipe)
        self.assertEqual([r.status for r in tracks], ["完成"] * 3, [r.detail for r in tracks])
        pcm = []
        for result, track in zip(tracks, sheet.tracks):
            path = Path(result.output)
            self.assertEqual(path.name, f"{track.title}.flac")
            audio = mutagen.File(path)
            self.assertEqual(audio.info.total_samples, round((track.end_sec - track.start_sec) * 48000))
            for key, value in (("tracknumber", str(track.number)), ("tracktotal", "3"), ("title", track.title),
                               ("artist", track.performer), ("albumartist", "乐队"), ("album", "冬日"),
                               ("genre", "爵士"), ("date", "2026")):
                self.assertEqual(audio[key], [value])
            self.assertEqual(audio.pictures[0].data, cover.read_bytes())
            raw = path.with_suffix(".pcm")
            code, output = self.pipe.run_process([self.settings.ffmpeg, "-v", "error", "-i", path, "-map", "0:a:0",
                                                   "-f", "s24le", raw])
            self.assertEqual(code, 0, output)
            pcm.append(raw.read_bytes())
        self.assertEqual(self.source.read_bytes().split(b"data", 1)[1][4:4 + len(b"".join(pcm))], b"".join(pcm))
        self.assertTrue(all(r.status == "已验证并跳过" for r in engine.split_cue(sheet, self.output, pipeline=self.pipe)))

    def test_legacy_numbered_cue_and_repeated_titles_keep_their_own_segments(self):
        cue = self.cue()
        shutil.copyfile(self.source, cue.with_suffix(".wav"))
        cue.write_text(cue.read_text(encoding="utf-8-sig").replace('TITLE "雪"', 'TITLE "序曲"'), encoding="utf-8")
        sheet = engine.parse_cue(cue, self.pipe.probe)
        results = engine.split_cue(sheet, self.output, pipeline=self.pipe)
        self.assertEqual([r.status for r in results], ["完成"]*3, [r.detail for r in results])
        tracks = [Path(r.output) for r in results]
        self.assertEqual([t.name for t in tracks], ["序曲.flac", "序曲 (2).flac", "终章.flac"])
        for index, path in enumerate(tracks, 1):
            self.assertEqual(mutagen.File(path)["tracknumber"], [str(index)])
        legacy = self.output / "03 - 终章.flac"
        tracks[-1].rename(legacy)
        tracks[-1].with_name("终章.flac.amdl.json").rename(legacy.with_name(legacy.name+".amdl.json"))
        rerun = engine.split_cue(sheet, self.output, pipeline=music_core.Pipeline(self.settings))
        self.assertEqual([r.status for r in rerun], ["已验证并跳过"]*3)
        self.assertEqual(Path(rerun[-1].output), legacy.resolve())
        self.assertFalse(tracks[-1].exists())

    def test_invalid_cue_and_changed_output_are_rejected(self):
        cue = self.cue()
        cue.write_text(cue.read_text(encoding="utf-8-sig").replace("00:01:17", "00:01:75"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "INDEX"):
            engine.parse_cue(cue, audio_path=self.source)
        out = self.encode("flac")
        receipt = json.loads(out.with_name(out.name + ".amdl.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["spec"]["compression"], 5)
        self.assertEqual(self.pipe.transcode(self.source, "flac", engine.DspOptions(bit_depth="16")).status, "失败")
        self.assertEqual(music_core.file_hash(out), receipt["sha256"])

    def test_cp1252_and_stale_cue_preview(self):
        self.output.mkdir()
        cue = self.output / "Café.cue"
        cue.write_bytes('TITLE "Café"\nFILE "disc.wav" WAVE\nTRACK 01 AUDIO\nINDEX 01 00:00:00'.encode("cp1252"))
        sheet = engine.parse_cue(cue, self.pipe.probe, audio_path=self.source)
        self.assertEqual(sheet.title, "Café")
        cue.write_bytes(cue.read_bytes().replace(b"disc.wav", b"other.wav"))
        with self.assertRaisesRegex(ValueError, "预览后"):
            engine.split_cue(sheet, self.output, pipeline=self.pipe)

    def test_split_into_other_containers_with_dsp(self):
        self.output.mkdir()
        cue = self.output / "song.cue"
        cue.write_text('PERFORMER "合奏"\nTITLE "现场"\nFILE "整轨.wav" WAVE\n'
                       'TRACK 01 AUDIO\nTITLE "返场"\nINDEX 01 00:01:17', encoding="utf-8")
        for profile in ("aac_256", "alac", "mp3_320", "opus_192", "wavpack", "wav"):
            with self.subTest(profile=profile):
                dsp = engine.DspOptions("48000" if profile == "opus_192" else "44100", "16")
                result, = engine.split_cue(cue, self.output / profile, profile, dsp,
                                            pipeline=self.pipe, audio_path=self.source)
                self.assertEqual(result.status, "完成", result.detail)
                out = Path(result.output)
                fields, covers = engine.read_metadata(out, self.pipe)
                self.assertEqual((fields["title"], fields["albumartist"]), (["返场"], ["合奏"]))
                self.assertEqual(fields["tracknumber"][0].split("/")[0], "1")
                self.assertEqual(covers, [self.cover.read_bytes()])
                self.assertEqual(self.pipe.probe(out).rate, int(dsp.sample_rate))
                self.assertAlmostEqual(mutagen.File(out).info.length, 3.1 - 92 / 75, delta=.075)

    def test_legacy_receipt_and_canceled_single_file(self):
        out = self.encode(dataclasses.replace(engine.resolve_profile("flac"), compression=6))
        receipt = out.with_name(out.name + ".amdl.json")
        record = json.loads(receipt.read_text(encoding="utf-8"))
        record["spec"] = {"version": 1, "encoder": "flac", "profile": "FLAC level 6"}
        receipt.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.pipe.transcode(self.source, "flac").status, "已验证并跳过")
        p = dataclasses.replace(engine.resolve_profile("flac"), compression=0)
        self.assertEqual(self.pipe.transcode(self.source, p).status, "失败")
        self.pipe.stop.set()
        self.assertEqual(self.pipe.transcode(self.source, "aac").status, "已取消")

    def test_reject_lossy_hybrid_wavpack(self):
        self.output.mkdir()
        hybrid = self.output / "hybrid.wv"
        code, text = self.pipe.run_process([self.settings.freac, "--encoder=wv", "-o", hybrid, "--", "-b320",
                                            self.source], cwd=Path(self.settings.freac).parent)
        self.assertEqual(code, 0, text)
        result = self.pipe.transcode(hybrid, "flac")
        self.assertEqual(result.status, "失败")
        self.assertIn("有损", result.detail)


if __name__ == "__main__":
    unittest.main()
