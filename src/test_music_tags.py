import os
import sys
import tempfile
import json
from pathlib import Path
import shutil
import subprocess
import time
import unittest
import uuid
from unittest.mock import patch
import io

from music_core import Settings, Pipeline, file_hash, source_identity
from music_matching import candidate_score, ranked, lyric_text, PublicClient
from music_tags import (TagWriter, apply_batch_edits, embed_lrc_file, export_cover, export_embedded_lyrics,
                        extract_cover_bytes, image_info, mutagen, proposed_changes, read_track, replace_cover,
                        search_lyrics, set_tags, shift_lrc_timestamps, track_lock)


class LyricsSourcesTests(unittest.TestCase):
    def setUp(self):
        from music_matching import Matcher
        self.matcher = Matcher("cn")
        self.local = dict(title="测试歌曲", artist="甲 & Band", duration=230)
        self.apple = dict(self.local, country="cn", id="123", ready=True, score=1)

    def test_apple_full_first(self):
        xml = '<tt xmlns="urn:tt"><body><p begin="1:02.34"><span>测试</span>行</p></body></tt>'
        with patch("music_matching.apple_tokens", return_value=("test-dev", "test-user")), \
                patch("music_matching.urlopen") as request, patch.object(self.matcher, "_qq") as qq:
            request.return_value.__enter__.return_value.read.return_value = json.dumps(
                {"data": [{"attributes": {"ttml": xml}}]})
            row, = self.matcher.lyrics(self.local, [self.apple])
            req = request.call_args.args[0]
            self.assertEqual(req.full_url, "https://amp-api.music.apple.com/v1/catalog/cn/songs/123/lyrics")
            self.assertFalse(req.headers)
            self.assertEqual(row["provider"], "Apple Music")
            self.assertEqual(lyric_text(row)[0], "[01:02.34]测试行")
            qq.assert_not_called()

    def test_preview_only_checks_version(self):
        import base64
        preview = "一二三四五六七八九十甲乙"
        text = "[00:01.00]" + preview + "\n[00:03.00]完整内容"
        song = dict(songname="测试歌曲", songmid="abcd", interval=230, singer=[dict(name="Band")])
        search = {"data": {"song": {"list": [dict(song, interval=19), song, dict(song, songname="测试歌曲 (伴奏)")]}}}
        with patch("music_matching.apple_full", side_effect=OSError), \
                patch("music_matching.apple_excerpt", return_value=preview), \
                patch.object(self.matcher.client, "get", side_effect=[search, {"lyric": base64.b64encode(text.encode())}]):
            row, = self.matcher.lyrics(self.local, [self.apple])
            self.assertTrue(row["ready"])
            self.assertEqual(lyric_text(row)[0], text)
            self.assertEqual(row["provider"], "QQ 音乐")

    def test_no_preview_write_and_cancel(self):
        from music_matching import MatchCancelled
        with patch("music_matching.apple_full", return_value={}), \
                patch("music_matching.apple_excerpt", return_value="一二三四五六七八九十甲乙"), \
                patch.object(self.matcher, "_qq", return_value=[]), \
                patch.object(self.matcher, "_lrclib", return_value=[]):
            self.assertEqual(self.matcher.lyrics(self.local, [self.apple]), [])
            self.matcher.stop.set()
            with self.assertRaises(MatchCancelled):
                self.matcher.lyrics(self.local, [self.apple])


def fixture_settings(output):
    return Settings(output=str(output))


class TransactionRecoveryTests(unittest.TestCase):
    def test_pending_restore_checks_bytes_if_progress_write_was_interrupted(self):
        import music_tags
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with patch.object(music_tags, "ROOT", root):
            writer = TagWriter(fixture_settings(root))
        path, stage = root / "song.flac", root / "stage"
        path.touch()
        lyric = path.with_suffix(".lrc")
        stage.write_bytes(b"new")
        backup = writer.backup_dir(path)
        manifest = backup / "manifest.json"
        save = music_tags.atomic_json

        def interrupt(dest, record):
            if lyric.exists():
                raise KeyboardInterrupt
            save(dest, record)

        with patch.object(music_tags, "atomic_json", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            writer.commit(path, [(lyric, stage)], backup, {"audio_sha256": "pcm"}, {lyric: None})
        record = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "pending")
        self.assertFalse(record["originals"][str(lyric)]["committed"])
        with patch.object(writer.pipeline, "pcm_hash", return_value="pcm"):
            lyric.write_bytes(b"external")
            with self.assertRaises(ValueError):
                writer.restore(path, manifest)
            self.assertEqual(lyric.read_bytes(), b"external")
            lyric.write_bytes(b"new")
            writer.restore(path, manifest)
        self.assertFalse(lyric.exists())

    def test_finalize_and_rollback_failures_leave_retryable_manifest(self):
        import music_tags
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with patch.object(music_tags, "ROOT", root):
            writer = TagWriter(fixture_settings(root))
        path = root / "音乐.flac"
        lyric = path.with_suffix(".lrc")
        receipt = path.with_name(path.name + ".amdl.json")
        path.write_bytes(b"original")
        receipt.write_bytes(b"receipt")
        prior = {path: file_hash(path), lyric: None, receipt: file_hash(receipt)}
        changes = []
        for target in prior:
            stage = target.with_name("stage-" + target.name)
            stage.write_bytes(b"edited")
            changes.append((target, stage))
        backup = writer.backup_dir(path)
        manifest = backup / "manifest.json"
        save, copy = music_tags.atomic_json, shutil.copy2
        primary = OSError("disk full")

        def finalize(dest, record):
            if record["status"] == "committed":
                raise primary
            if not manifest.exists():
                self.assertEqual(record["status"], "pending")
                self.assertEqual(path.read_bytes(), b"original")
                self.assertFalse(any(x["committed"] for x in record["originals"].values()))
            save(dest, record)

        def fail_receipt(src, dest):
            if Path(src).parent == backup and Path(src).name.endswith(receipt.name):
                raise OSError("disk full")
            return copy(src, dest)

        with patch.object(music_tags, "atomic_json", side_effect=finalize), \
             patch.object(shutil, "copy2", side_effect=fail_receipt), self.assertRaises(OSError) as caught:
            writer.commit(path, changes, backup, {"audio_sha256": "pcm"}, prior)
        self.assertIs(caught.exception, primary)
        record = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "rollback_incomplete")
        self.assertEqual(record["rollback_errors"], {str(receipt): "disk full"})
        for target, digest in prior.items():
            entry = record["originals"][str(target)]
            self.assertEqual(entry["committed"], target == receipt)
            self.assertEqual(entry["existed"], digest is not None)
            if digest:
                self.assertEqual(file_hash(Path(entry["backup"])), digest)
        self.assertEqual(path.read_bytes(), b"original")
        self.assertFalse(lyric.exists())
        self.assertEqual(receipt.read_bytes(), b"edited")
        with patch.object(writer.pipeline, "pcm_hash", return_value="pcm"):
            undo = writer.restore(path, manifest)
        self.assertEqual(receipt.read_bytes(), b"receipt")
        restored = Path(undo["backup"], "manifest.json")
        self.assertEqual(json.loads(restored.read_text(encoding="utf-8"))["status"], "committed")


class TrackLockTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "曲目.flac"
        self.lock = self.path.with_name(self.path.name + ".tag-lock")

    def test_live_owner_blocks_second_writer(self):
        with track_lock(self.path):
            owner = json.loads(self.lock.read_text(encoding="utf-8"))
            self.assertEqual(owner["pid"], os.getpid())
            self.assertGreater(owner["created_at"], 0)
            with self.assertRaisesRegex(ValueError, "正在进行"), track_lock(self.path):
                self.fail("second writer acquired a live lock")
            self.assertTrue(self.lock.exists())
        self.assertFalse(self.lock.exists())

    def test_dead_owner_is_reclaimed(self):
        cmd = [os.environ.get("ComSpec", "cmd.exe"), "/c", "exit", "0"] if os.name == "nt" else ["/bin/sh", "-c", "exit 0"]
        with subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            child.wait(timeout=10)
            self.lock.write_text(json.dumps(dict(pid=child.pid, created_at=time.time())), encoding="utf-8")
            with track_lock(self.path):
                self.assertEqual(json.loads(self.lock.read_text(encoding="utf-8"))["pid"], os.getpid())
        self.assertFalse(self.lock.exists())

    def test_invalid_lock_has_grace_period(self):
        for content in (b"", b"not json"):
            self.lock.write_bytes(content)
            with self.assertRaises(ValueError), track_lock(self.path):
                self.fail("fresh lock was removed")
            old = time.time() - 10
            os.utime(self.lock, (old, old))
            with track_lock(self.path):
                self.assertTrue(self.lock.is_file())
            self.assertFalse(self.lock.exists())


class TagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name)
        core_root = patch("music_core.ROOT", cls.base)
        core_root.start()
        cls.addClassCleanup(core_root.stop)
        cls.settings = fixture_settings(cls.base / "library")
        cls.fixtures = cls.base / "fixtures"
        cls.fixtures.mkdir()
        ff = cls.settings.ffmpeg
        def run(*args):
            result = subprocess.run([str(ff), "-nostdin", "-y", "-v", "error", *map(str, args)], capture_output=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise RuntimeError(result.stderr.decode("utf-8", "replace"))
        for extension, encoder in (("m4a", "alac"), ("mp4", "aac"), ("flac", "flac"), ("mp3", "libmp3lame"),
                                   ("opus", "libopus"), ("wv", "wavpack")):
            run("-f", "lavfi", "-i", "sine=frequency=977:sample_rate=44100:duration=1.5", "-ac", "2", "-c:a", encoder,
                "-metadata", "title=原始歌名", "-metadata", "artist=测试艺人", cls.fixtures / ("track." + extension))
        run("-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", cls.fixtures / "cover.png")
        cls.cover = (cls.fixtures / "cover.png").read_bytes()
        run("-f", "lavfi", "-i", "color=c=blue:s=1600x1200", "-frames:v", "1", cls.fixtures / "large.jpg")

    def source(self, extension="m4a"):
        folder = self.base / uuid.uuid4().hex[:8]
        folder.mkdir()
        path = folder / ("01. 测试曲目." + extension)
        shutil.copy2(self.fixtures / ("track." + extension), path)
        return path

    def writer(self):
        with patch("music_tags.ROOT", self.base):
            return TagWriter(self.settings)

    def test_automatic_matching_keeps_translation_only_and_timed_id3_frames(self):
        from mutagen.id3 import ID3, SYLT, USLT
        match = {"lyric": {"syncedLyrics": "[00:01.00]候选", "ready": True}}
        for frame in (USLT(encoding=3, lang="eng", desc="translation", text="existing"),
                      SYLT(encoding=3, lang="jpn", desc="timed", format=2, type=1, text=[("existing", 100)])):
            with self.subTest(frame=type(frame).__name__):
                audio = self.source("mp3")
                tags = ID3(audio)
                tags.add(frame)
                tags.save(audio)
                original = file_hash(audio)
                track = read_track(audio)
                self.assertTrue(track["has_lyrics"])
                self.assertFalse(track["lyrics"])
                writer = self.writer()
                pcm = writer.pipeline.pcm_hash(audio)
                writer.write(track, *proposed_changes(track, match))
                self.assertEqual(file_hash(audio), original)
                self.assertEqual(audio.with_suffix(".lrc").read_text("utf8").strip(), "[00:01.00]候选")
                writer.write(read_track(audio), {"album": "新增专辑"}, "[00:03.00]其他", "同步 LRC")
                current = ID3(audio)
                self.assertEqual(current[frame.HashKey].text, frame.text)
                self.assertNotIn("USLT::und", current)
                self.assertEqual(read_track(audio)["album"], "新增专辑")
                self.assertEqual(audio.with_suffix(".lrc").read_text("utf8").strip(), "[00:01.00]候选")
                writer.write(read_track(audio), {}, "[00:02.00]用户确认", "同步 LRC", replace_lyrics=True)
                self.assertEqual(read_track(audio)["lyrics"], "[00:02.00]用户确认")
                self.assertEqual(ID3(audio)[frame.HashKey].text, frame.text)
                self.assertEqual(writer.pipeline.pcm_hash(audio), pcm)

    def test_translation_described_frames_back_cover_and_pcm_survive_edit(self):
        from mutagen.id3 import APIC, COMM, USLT
        path = self.source("mp3")
        audio = mutagen.File(path)
        audio.tags.add(COMM(encoding=3, desc="iTunSMPB", lang="eng", text=["gapless"]))
        audio.tags.add(USLT(encoding=3, desc="", lang="jpn", text="原文"))
        audio.tags.add(USLT(encoding=3, desc="translation", lang="eng", text="translation"))
        audio.tags.add(APIC(encoding=3, mime="image/png", type=4, desc="Cover", data=self.cover))
        audio.save()
        before = path.read_bytes()
        writer = self.writer()
        record = writer.write(read_track(path), {"comment": "备注"}, "中文", "纯文本",
                              self.cover, replace_lyrics=True)
        tags = mutagen.File(path).tags
        self.assertEqual(tags["COMM:iTunSMPB:eng"].text, ["gapless"])
        self.assertEqual(tags["USLT::jpn"].text, "原文")
        self.assertEqual(tags["USLT:translation:eng"].text, "translation")
        self.assertEqual(tags["USLT::und"].text, "中文")
        self.assertEqual(sorted(int(f.type) for f in tags.getall("APIC")), [3, 4])
        self.assertEqual(tags["APIC:Cover"].type, 4)
        self.assertEqual(read_track(path)["lyrics"], "中文")
        writer.restore(path, Path(record["backup"]) / "manifest.json")
        self.assertEqual(before, path.read_bytes())
        set_tags(path, {"lyrics": "新主歌词"})
        set_tags(path, {"lyrics": ""})
        self.assertEqual(read_track(path)["lyrics"], "原文")
        self.assertEqual(mutagen.File(path).tags["USLT:translation:eng"].text, "translation")

    def test_secondary_flac_and_mp4_artwork_survives_front_replacement(self):
        from mutagen.flac import Picture
        from mutagen.mp4 import MP4Cover
        for ext in ("flac", "m4a"):
            path = self.source(ext)
            audio = mutagen.File(path)
            second = (self.fixtures / "large.jpg").read_bytes()
            if ext == "flac":
                pic = Picture()
                pic.type, pic.mime, pic.data = 4, "image/jpeg", second
                audio.add_picture(pic)
            else:
                audio["covr"] = [MP4Cover(second), MP4Cover(second)]
            audio.save()
            self.writer().write(read_track(path), {}, cover=self.cover)
            out = mutagen.File(path)
            self.assertEqual([p.data for p in out.pictures] if ext == "flac" else list(out["covr"]),
                             [self.cover, second])

    def test_unrelated_receipt_cannot_be_restored(self):
        path = self.source("flac")
        writer = self.writer()
        record = writer.write(read_track(path), {"title": "更改"})
        manifest = Path(record["backup"]) / "manifest.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        other = path.parent / "other.amdl.json"
        other.write_bytes(b"{}")
        data["originals"][str(other)] = {"sha256": None, "backup": None}
        data["after_sha256"][str(other)] = file_hash(other)
        manifest.write_text(json.dumps(data), encoding="utf-8")
        before = file_hash(path)
        with self.assertRaisesRegex(ValueError, "无关"):
            writer.restore(path, manifest)
        self.assertEqual(other.read_bytes(), b"{}")
        self.assertEqual(file_hash(path), before)

    def test_late_lyric_conflict_rolls_back_track_without_overwriting(self):
        import music_tags
        path = self.source("flac")
        sidecar = path.with_suffix(".lrc")
        before = file_hash(path)
        rename = music_tags.rename_new
        def publish(src, dst):
            if dst == sidecar:
                sidecar.write_bytes(b"external")
            rename(src, dst)
        with patch.object(music_tags, "rename_new", side_effect=publish), self.assertRaises(FileExistsError):
            self.writer().write(read_track(path), {"title": "新标题"}, "[00:00.00]歌词", "同步 LRC")
        self.assertEqual(sidecar.read_bytes(), b"external")
        self.assertEqual(file_hash(path), before)

    def test_actual_tag_cover_synced_lyrics_roundtrip_and_pcm(self):
        for extension in ("m4a", "flac", "mp3"):
            with self.subTest(extension=extension):
                path = self.source(extension)
                old = path.read_bytes()
                track = read_track(path)
                result = self.writer().write(track, {"title": "新歌名", "album": "测试专辑", "tracknumber": "2/9"},
                    "[00:00.00]集成测试歌词\n[00:01.00]第二行", "同步 LRC", self.cover)
                updated = read_track(path)
                self.assertEqual(updated["title"], "新歌名")
                self.assertEqual(updated["artist"], "测试艺人")
                self.assertTrue(updated["cover"])
                self.assertIn("集成测试歌词", updated["lyrics"])
                self.assertTrue(path.with_suffix(".lrc").is_file())
                self.assertEqual(result["status"], "完成")
                backups = [Path(x["backup"]) for x in result["originals"].values() if x.get("backup")]
                self.assertIn(old, [p.read_bytes() for p in backups])
                self.assertFalse(list(path.parent.glob(".tag-stage-*")))

    def test_all_studio_fields_and_covers_in_native_containers(self):
        fields = {"title": "曲", "artist": "艺人", "album": "作品", "album_artist": "合集艺人", "track": "2",
                  "track_total": "12", "disc": "1", "disc_total": "3", "year": "2025", "genre": "Rock",
                  "lyricist": "词作者", "composer": "曲作者", "comment": "内页", "lyrics": "[01:02.34]歌詞"}
        for ext in ("flac", "m4a", "mp4", "mp3", "opus", "wv"):
            with self.subTest(ext=ext):
                path = self.source(ext)
                writer = self.writer()
                pcm = writer.pipeline.pcm_hash(path)
                result = writer.write(read_track(path), fields, cover=self.cover)
                saved = read_track(path)
                self.assertEqual({key: saved[key] for key in fields}, fields)
                native = mutagen.File(path).tags
                if ext == "mp3":
                    embedded = native.getall("USLT")[0].text
                elif ext in ("m4a", "mp4"):
                    embedded = native["©lyr"][0]
                else:
                    embedded = native["LYRICS"][0]
                self.assertEqual(embedded, fields["lyrics"])
                self.assertEqual(saved["tracknumber"], "2/12")
                self.assertTrue(saved["has_cover"])
                self.assertEqual((saved["cover_width"], saved["cover_height"], saved["cover_mime"],
                                  saved["cover_size_bytes"]), (64, 64, "image/png", len(self.cover)))
                self.assertEqual(extract_cover_bytes(path), (self.cover, "image/png"))
                self.assertEqual(export_cover(path, path.parent).read_bytes(), self.cover)
                self.assertEqual(pcm, writer.pipeline.pcm_hash(path))
                self.assertTrue((Path(result["backup"]) / "manifest.json").is_file())
                clear = {"title", "track", "disc_total", "comment", "lyrics", "lyricist"}
                apply_batch_edits([path], {}, clear_fields=clear, writer=writer)
                updated = read_track(path)
                self.assertEqual(updated["tag_title"], "")
                self.assertTrue(all(updated[k] == "" for k in clear - {"title"}))
                self.assertEqual((updated["track_total"], updated["disc"]), ("12", "1"))

    def test_batch_preserves_individual_blank_values_and_restores(self):
        paths = [self.source("flac"), self.source("mp3")]
        for i, path in enumerate(paths, 1):
            set_tags(path, {"title": str(i), "tracknumber": f"{i}/7"})
        originals = [p.read_bytes() for p in paths]
        writer = self.writer()
        results = apply_batch_edits(paths, {"title": " ", "track": "", "album": "合集"}, writer=writer)
        for i, (path, result) in enumerate(zip(paths, results), 1):
            tags = read_track(path)
            self.assertEqual((tags["album"], tags["tag_title"], tags["tracknumber"]), ("合集", str(i), f"{i}/7"))
            writer.restore(path, Path(result["backup"]) / "manifest.json")
            self.assertEqual(path.read_bytes(), originals[i - 1])

    def test_cover_resize_export_and_no_upscale(self):
        path = self.source("m4a")
        writer = self.writer()
        before = writer.pipeline.pcm_hash(path)
        replace_cover([path], self.fixtures / "large.jpg", max_dim=1000, writer=writer)
        out = export_cover(path, path.parent)
        self.assertEqual(out.name, "cover.jpg")
        self.assertEqual(image_info(out.read_bytes()), ("image/jpeg", 1000, 750))
        replace_cover(path, self.cover, max_dim=1000, writer=writer)
        self.assertEqual(extract_cover_bytes(path)[0], self.cover)
        self.assertEqual(writer.pipeline.pcm_hash(path), before)

    def test_shift_multitag_precision_and_clamp(self):
        text = "[ar:艺人]\r\n[00:00.10][00:59.750]hi\nplain"
        self.assertEqual(shift_lrc_timestamps(text, 500), "[ar:艺人]\r\n[00:00.60][01:00.250]hi\nplain")
        self.assertEqual(shift_lrc_timestamps(text, -500), "[ar:艺人]\r\n[00:00.00][00:59.250]hi\nplain")
        self.assertEqual(shift_lrc_timestamps("[00:00.01]x", 1), "[00:00.011]x")
        self.assertEqual(shift_lrc_timestamps("[00:00.001]x", -10), "[00:00.00]x")

    def test_invalid_cover_preserves_audio_and_existing_art(self):
        path = self.source("opus")
        writer = self.writer()
        replace_cover(path, self.cover, writer=writer)
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            replace_cover(path, self.cover[:24], writer=writer)
        self.assertEqual(path.read_bytes(), before)

    def test_restore_recovers_receipt_and_removes_generated_sidecar(self):
        path = self.source()
        writer = self.writer()
        original = path.read_bytes()
        receipt = path.with_name(path.name + ".amdl.json")
        receipt.write_text(json.dumps({"sha256": file_hash(path)}), encoding="utf-8")
        receipt_before = receipt.read_bytes()
        result = writer.write(read_track(path), {"title": "修改"}, "[00:01.00]hello", "同步 LRC")
        self.assertNotEqual(receipt.read_bytes(), receipt_before)
        self.assertTrue(path.with_suffix(".lrc").exists())
        undo = writer.restore(path, Path(result["backup"]) / "manifest.json")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(receipt.read_bytes(), receipt_before)
        self.assertFalse(path.with_suffix(".lrc").exists())
        self.assertTrue((Path(undo["backup"]) / "manifest.json").is_file())

    def test_embed_lrc_formats_and_restore(self):
        from music_tags import lrc_skip_reason
        writer = self.writer()
        for ext in ("flac", "m4a", "mp4", "mp3", "opus", "wv"):
            with self.subTest(ext=ext):
                path = self.source(ext)
                set_tags(path, {"album": "测试专辑"}, cover=self.cover)
                before = file_hash(path)
                pcm = writer.pipeline.pcm_hash(path)
                lrc = path.with_suffix(".lrc")
                text = f"[00:00.01]{ext} 同步歌词\r\n[00:00.52]下一行\r\n"
                data = text.encode("utf-8-sig")
                lrc.write_bytes(data)
                snapshot = read_track(path)
                self.assertFalse(lrc_skip_reason(snapshot))
                result = embed_lrc_file(snapshot, writer=writer)
                updated = read_track(path)
                self.assertEqual(updated["lyrics"], text)
                self.assertEqual(lrc_skip_reason(updated), "已有内嵌歌词")
                self.assertEqual(updated["album"], "测试专辑")
                self.assertEqual(extract_cover_bytes(path)[0], self.cover)
                self.assertEqual(writer.pipeline.pcm_hash(path), pcm)
                writer.restore(path, Path(result["backup"]) / "manifest.json")
                self.assertEqual(file_hash(path), before)
                self.assertEqual(lrc.read_bytes(), data)

    def test_lrc_sync_and_online_lyrics_even_with_existing_tags(self):
        path = self.source("opus")
        text = "[ar:艺人]\r\n[00:01.00]行\r\n"
        lrc = path.with_suffix(".lrc")
        lrc.write_bytes(text.encode("utf-8-sig"))
        writer = self.writer()
        embed_lrc_file(path, writer=writer)
        self.assertEqual(read_track(path)["lyrics"], text)
        self.assertEqual(lrc.read_bytes(), text.encode("utf-8-sig"))
        lrc.unlink()
        self.assertEqual(export_embedded_lyrics(path).read_bytes(), text.encode("utf-8"))
        with patch("music_tags.Matcher") as matcher:
            matcher.return_value.lyrics.return_value = [{"plainLyrics": "candidate"}]
            self.assertEqual(search_lyrics(read_track(path))[0]["plainLyrics"], "candidate")

    def test_restore_rejects_external_edits_and_legacy_settings_load(self):
        path = self.source()
        writer = self.writer()
        first = writer.write(read_track(path), {"genre": "folk"})
        set_tags(path, {"album": "外部编辑"})
        with self.assertRaisesRegex(ValueError, "已修改"):
            writer.restore(path, Path(first["backup"]) / "manifest.json")
        with patch("music_core.CONFIG", self.base / "legacy.json") as config:
            config.write_text('{"musictag":"old/MusicTag.exe","storefront":"gb"}', encoding="utf-8")
            self.assertEqual(Settings.load().storefront, "gb")

    def test_fill_only_and_low_confidence_keep_existing(self):
        path = self.source()
        local = read_track(path)
        match = {"metadata": {"title": "另一首歌", "album": "新增专辑", "ready": True},
                 "lyric": {"ready": False, "syncedLyrics": "[00:00.00]不应写入"}}
        fields, text, kind = proposed_changes(local, match)
        self.assertNotIn("title", fields)
        self.assertEqual(fields["album"], "新增专辑")
        self.assertEqual(text, "")
        path.with_suffix(".lrc").write_text("[00:00.00]已有歌词", encoding="utf-8")
        local = read_track(path)
        match["lyric"]["ready"] = True
        _, text, kind = proposed_changes(local, match)
        self.assertIn("已有歌词", text)

    def test_plain_lyrics_are_not_mislabeled_lrc(self):
        path = self.source("flac")
        self.writer().write(read_track(path), {}, "这是纯文本歌词", "纯文本")
        self.assertTrue(path.with_suffix(".txt").is_file())
        self.assertFalse(path.with_suffix(".lrc").exists())

    def test_stale_preview_refuses_to_write(self):
        path = self.source()
        track = read_track(path)
        set_tags(path, {"title": "外部编辑"})
        updated_hash = file_hash(path)
        with self.assertRaisesRegex(ValueError, "预览后发生变化"):
            self.writer().write(track, {"title": "不应覆盖"})
        self.assertEqual(file_hash(path), updated_hash)

    def test_audio_verification_failure_preserves_original(self):
        path = self.source()
        track = read_track(path)
        writer = self.writer()
        with patch.object(writer.pipeline, "pcm_hash", side_effect=["original", "different"]):
            with self.assertRaisesRegex(ValueError, "改变了音频"):
                writer.write(track, {"title": "错误"})
        self.assertEqual(file_hash(path), track["identity"]["sha256"])
        self.assertFalse(path.with_name(path.name + ".tag-lock").exists())

    def test_receipts_follow_tag_only_changes_and_resume(self):
        source = self.source()
        pipe = Pipeline(self.settings)
        pipe.convert([source], source.parent, ("flac", "aac"))
        self.assertEqual([x.status for x in pipe.results], ["完成", "完成"])
        self.writer().write(read_track(source), {"album": "补全专辑"})
        for result in pipe.results:
            receipt = json.loads(Path(result.output + ".amdl.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["source"], source_identity(source))
        flac = Path(pipe.results[0].output)
        self.writer().write(read_track(flac), {"genre": "测试风格"})
        pipe.convert([source], source.parent, ("flac", "aac"))
        self.assertEqual([x.status for x in pipe.results[-2:]], ["已验证并跳过", "已验证并跳过"])

    def test_transaction_rolls_back_if_receipt_commit_fails(self):
        path = self.source("flac")
        track = read_track(path)
        receipt = path.with_name(path.name + ".amdl.json")
        receipt.write_text(json.dumps({"sha256": file_hash(path), "source": {}}), encoding="utf-8")
        receipt_original = receipt.read_bytes()
        import music_tags
        real_replace = music_tags.os.replace
        def fail_receipt(src, dst):
            if Path(dst) == receipt and Path(src).name.startswith(".tag-stage-"):
                raise OSError("injected receipt commit failure")
            return real_replace(src, dst)
        writer = self.writer()
        with patch("music_tags.os.replace", side_effect=fail_receipt):
            with self.assertRaisesRegex(OSError, "injected"):
                writer.write(track, {"title": "必须回滚"}, "[00:00.00]测试", "同步 LRC")
        manifest, = writer.backup_root.glob("*/manifest.json")
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["status"], "rolled_back")
        self.assertEqual(file_hash(path), track["identity"]["sha256"])
        self.assertEqual(receipt.read_bytes(), receipt_original)
        self.assertFalse(path.with_suffix(".lrc").exists())

    def test_wrong_version_and_ambiguous_results_require_review(self):
        local = {"title": "Song", "artist": "Artist", "album": "", "duration": 180}
        live = {"title": "Song", "artist": "Artist", "album": "Live", "duration": 250}
        self.assertFalse(candidate_score(local, live)[1])
        choices = ranked(local, [dict(live, duration=180, album="A"), dict(live, duration=180, album="B")])
        self.assertFalse(choices[0]["ready"])
        self.assertEqual(lyric_text({"instrumental": True})[1], "纯音乐")

    def test_apple_javascript_content_type_can_carry_json(self):
        class Response(io.BytesIO):
            headers = {"Content-Type": "text/javascript; charset=utf-8"}
        client = PublicClient()
        with patch("music_matching.urlopen", return_value=Response(b'{"results": []}')):
            self.assertEqual(client.get("https://itunes.apple.com", "/search", {"term": "test"}), {"results": []})


if __name__ == "__main__":
    unittest.main(verbosity=2)
