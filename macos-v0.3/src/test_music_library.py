from pathlib import Path
import queue
import subprocess
import tempfile
import tkinter as tk
import unittest
import wave
from unittest.mock import Mock, patch

from music_library import AudioPreviewPlayer, filter_tracks, group_by_album, quality_badge, scan_music_library
from test_music_tags import fixture_settings


class PollTests(unittest.TestCase):
    def test_failed_cover_does_not_interrupt_poll(self):
        from music_library_ui import LibraryBrowser
        browser = Mock(app=Mock(closing=False), events=queue.Queue(), generation=1,
                       cover_cache={}, native=None, now=True)
        browser.process_events.side_effect = lambda: LibraryBrowser.process_events(browser)
        browser.events.put(("cover", 1, ("bad", b"bad")))
        browser.events.put(("cover", 1, ("good", b"good")))
        with patch("music_library_ui.tk.PhotoImage", side_effect=[ValueError("bad cover"), "ok"]):
            LibraryBrowser.poll(browser)
        browser.note.set.assert_called_once_with("曲库事件处理失败：bad cover")
        browser.app.append_log.assert_called_once_with("曲库事件处理失败：bad cover")
        self.assertEqual(browser.cover_cache, {"good": "ok"})
        browser.draw_grid.assert_called_once()
        browser.player.status.assert_called_once()
        browser.after.assert_called_once_with(120, browser.poll)

    def test_poll_resumes_if_service_shutdown_fails(self):
        from music_library_ui import LibraryBrowser
        browser = Mock(app=Mock(closing=True))
        LibraryBrowser.poll(browser)
        browser.process_events.assert_not_called()
        browser.after.assert_called_once_with(120, browser.poll)
        browser.app.closing = False
        LibraryBrowser.poll(browser)
        browser.process_events.assert_called_once()

    def test_destroyed_browser_during_reschedule(self):
        from music_library_ui import LibraryBrowser
        browser = Mock(app=Mock(closing=False))
        browser.winfo_exists.side_effect = [False, tk.TclError(), True]
        browser.after.side_effect = tk.TclError()
        LibraryBrowser.poll(browser)
        LibraryBrowser.poll(browser)
        browser.after.assert_not_called()
        LibraryBrowser.poll(browser)
        browser.after.assert_called_once_with(120, browser.poll)


class DeleteTests(unittest.TestCase):
    def test_confirm_all_paths_and_skip_replacement(self):
        import music_library_ui as ui
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        a, b, c = [root / f"{name} 歌曲.flac" for name in "ABC"]
        for path in (a, b, c):
            path.write_bytes(path.name.encode())
        replacement = c.read_bytes()
        browser = Mock(now={"path": str(a)})
        browser.app.closing = False
        browser.app.activity_busy.return_value = False
        browser.selected_paths.return_value = [str(a), str(b)]

        def confirm(title, message, **kwargs):
            self.assertIn(str(a), message)
            self.assertIn(str(b), message)
            c.replace(b)
            return True

        with patch.object(ui.messagebox, "askyesno", side_effect=confirm), \
             patch.object(ui.messagebox, "showerror") as report, patch.object(ui, "_move_to_trash") as trash:
            ui.LibraryBrowser.delete_selected(browser)
        browser.stop.assert_called_once()
        trash.assert_called_once_with(ui._file_identity(a))
        self.assertTrue(a.exists())
        self.assertEqual(b.read_bytes(), replacement)
        self.assertIn(str(b), report.call_args.args[1])

    def test_trash_failure_never_unlinks(self):
        import music_library_ui as ui
        path = Path(self.enterContext(tempfile.TemporaryDirectory()), "a.flac").resolve()
        path.touch()
        browser = Mock(now=None)
        browser.app.closing = False
        browser.app.activity_busy.return_value = False
        browser.selected_paths.return_value = [str(path)]
        with patch.object(ui.messagebox, "askyesno", return_value=True), \
             patch.object(ui.messagebox, "showerror") as report, \
             patch.object(ui, "_move_to_trash", side_effect=OSError("trash failed")):
            ui.LibraryBrowser.delete_selected(browser)
        self.assertTrue(path.exists())
        self.assertIn("trash failed", report.call_args.args[1])

    def test_trash_uses_exact_path_and_checks_failure(self):
        import music_library_ui as ui
        path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "中文 ' song.flac"
        path.touch()
        with patch("ctypes.CDLL") as load:
            move = load.return_value.mw_library_trash
            move.return_value = -1
            with self.assertRaisesRegex(OSError, "移入废纸篓失败"):
                ui._move_to_trash(ui._file_identity(path))
            self.assertEqual(move.call_args.args[0], str(path).encode())
        self.assertTrue(path.exists())

    def test_refuse_links_including_linked_library_and_skip_invalid_entries(self):
        import music_library_ui as ui
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        folder = root / "music"
        folder.mkdir()
        (root / "alias").symlink_to(folder, target_is_directory=True)
        source = folder / "track.flac"
        source.touch()
        link = folder / "linked.flac"
        link.symlink_to(source)
        browser = Mock(now=None)
        browser.app.closing = False
        browser.app.activity_busy.return_value = False
        browser.selected_paths.return_value = [str(link), str(root / "alias" / source.name), str(source)]
        with patch.object(ui, "_confirm_delete", return_value=True) as confirm, \
             patch.object(ui.messagebox, "showerror") as report, patch.object(ui, "_move_to_trash") as move:
            ui.LibraryBrowser.delete_selected(browser)
        confirm.assert_called_once_with(browser.app.root, [source])
        move.assert_called_once_with(ui._file_identity(source))
        self.assertIn(str(link), report.call_args.args[1])

    def test_trash_cancel_or_new_task_during_confirmation_keeps_music(self):
        import music_library_ui as ui
        path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "Song.wav"
        path.touch()
        for accepted in (False, True):
            browser = Mock(now=None)
            browser.app.closing = False
            browser.app.activity_busy.side_effect = [False, True]
            browser.selected_paths.return_value = [str(path)]
            with patch.object(ui, "_confirm_delete", return_value=accepted), patch.object(ui, "_move_to_trash") as move:
                ui.LibraryBrowser.delete_selected(browser)
            move.assert_not_called()
            self.assertTrue(path.exists())


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.root = Path(cls.tmp)
        cls.ffmpeg = fixture_settings(cls.tmp).ffmpeg
        for name, codec, rate in (("hi.flac", "flac", 96000), ("alac.m4a", "alac", 44100),
                                  ("aac.m4a", "aac", 44100), ("test.mp3", "libmp3lame", 44100),
                                  ("test.opus", "libopus", 48000), ("test.wv", "wavpack", 44100),
                                  ("test.wav", "pcm_s16le", 44100)):
            subprocess.run([str(cls.ffmpeg), "-v", "error", "-f", "lavfi", "-i", f"sine=duration=0.25:sample_rate={rate}",
                            "-ac", "2", "-metadata", "artist=演奏者", "-metadata", "album=Album", "-metadata",
                            "album_artist=Ensemble", "-metadata", "title=" + name, "-metadata", "track=3",
                            "-c:a", codec, str(cls.root / name)], check=True, capture_output=True)

    def test_index_and_quality(self):
        (self.root / "corrupt.flac").write_bytes(b"invalid")
        rows = {Path(t["path"]).name: t for t in scan_music_library(self.root)}
        self.assertEqual(len(rows), 7)
        self.assertEqual({name: t["quality"] for name, t in rows.items()},
                         {"hi.flac": "Hi-Res Lossless", "alac.m4a": "Lossless", "aac.m4a": "AAC",
                          "test.mp3": "MP3", "test.opus": "Opus", "test.wv": "Lossless", "test.wav": "WAV"})
        hi = rows["hi.flac"]
        self.assertEqual((hi["title"], hi["album_artist"], hi["track"], hi["channels"], hi["sample_rate"]),
                         ("hi.flac", "Ensemble", "3", 2, 96000))
        self.assertGreater(hi["duration"], 0)
        self.assertEqual(quality_badge("ALAC", 44100, 24), "Hi-Res Lossless")
        self.assertEqual(quality_badge("AAC", 96000, 24), "AAC")

    def test_album_filter_search_and_track_order(self):
        rows = scan_music_library(self.root)
        album = group_by_album(rows)["Ensemble", "Album"]
        self.assertGreaterEqual(len(album), 5)
        self.assertEqual([t["format"] for t in filter_tracks(rows, "ALBUM HI", "演奏者", "FLAC")], ["FLAC"])
        self.assertEqual(filter_tracks(rows, artist="Elsewhere"), [])
        self.assertEqual(scan_music_library(self.root / "absent"), [])

    def test_hidden_staging_is_never_indexed(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp, ".staging", "task", "001")
            stage.mkdir(parents=True)
            (stage / "music.flac").write_bytes((self.root / "hi.flac").read_bytes())
            self.assertEqual(scan_music_library(tmp), [])

    def test_native_play_switch_pause_and_cleanup(self):
        direct = Mock()
        direct.poll.return_value = None
        wav = Mock()
        wav.poll.return_value = None
        popen = subprocess.Popen
        afplay = Mock(side_effect=[direct, wav])
        def start(command, **kwargs):
            if command[0] == "/usr/bin/afplay":
                return afplay(command, **kwargs)
            return popen(command, **kwargs)
        player = AudioPreviewPlayer(self.ffmpeg)
        self.addCleanup(player.stop)
        with patch("music_library.subprocess.Popen", side_effect=start), \
             patch("music_library.signal.SIGSTOP", 19, create=True), patch("music_library.signal.SIGCONT", 18, create=True):
            player.play(self.root / "alac.m4a")
            self.assertEqual(afplay.call_args.args[0], ["/usr/bin/afplay", str((self.root / "alac.m4a").resolve())])
            self.assertIsNone(player.decoder)
            self.assertEqual(player.status(), "playing")
            player.pause()
            direct.send_signal.assert_called_with(19)
            self.assertEqual(player.status(), "paused")
            player.resume()
            direct.send_signal.assert_called_with(18)
            self.assertEqual(player.status(), "playing")
            player.play(self.root / "test.opus", background=True)
            direct.kill.assert_called_once()
            player.decoder.wait(timeout=10)
            wave_path = player.wave
            with wave.open(str(wave_path)) as stream:
                self.assertEqual((stream.getnchannels(), stream.getsampwidth(), stream.getframerate()), (2, 2, 44100))
                self.assertGreater(stream.getnframes(), 0)
            self.assertEqual(player.status(), "playing")
            self.assertEqual(afplay.call_args.args[0], ["/usr/bin/afplay", str(wave_path)])
            wav.poll.return_value = 0
            self.assertEqual(player.status(), "stopped")
            self.assertFalse(wave_path.parent.exists())

    def test_failed_native_play_falls_back_and_cleanup_on_cancel(self):
        failed = Mock()
        failed.poll.return_value = 1
        popen = subprocess.Popen
        def start(command, **kwargs):
            return failed if command[0] == "/usr/bin/afplay" else popen(command, **kwargs)
        player = AudioPreviewPlayer(self.ffmpeg)
        self.addCleanup(player.stop)
        with patch("music_library.subprocess.Popen", side_effect=start):
            player.play(self.root / "hi.flac")
            self.assertEqual(player.status(), "loading")
            decoder, stage = player.decoder, player.wave.parent
            player.stop()
            self.assertIsNotNone(decoder.poll())
            self.assertFalse(stage.exists())

    def test_decoder_error_and_missing_source(self):
        player = AudioPreviewPlayer(self.ffmpeg)
        self.addCleanup(player.stop)
        damaged = self.root / "bad.wv"
        damaged.write_bytes(b"unreadable audio")
        player.play(damaged, background=True)
        player.decoder.wait(timeout=10)
        with self.assertRaisesRegex(ValueError, "FFmpeg"):
            player.status()
        self.assertFalse(player.wave.parent.exists())
        with self.assertRaises(FileNotFoundError):
            player.play(self.root / "missing.wav")
