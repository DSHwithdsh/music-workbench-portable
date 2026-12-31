from pathlib import Path
import ctypes
import subprocess
import tempfile
import unittest
import wave
from unittest.mock import Mock, patch

from music_app import _explorer_select_command, _win32_open_and_select, containing_folders, reveal_in_explorer
from music_library import AudioPreviewPlayer, filter_tracks, group_by_album, quality_badge, scan_music_library
from test_music_tags import fixture_settings


class DeleteTests(unittest.TestCase):
    def test_confirm_all_paths_and_skip_replacement(self):
        import music_library_ui as ui
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        a, b, c = [root / f"{name} 歌曲.flac" for name in "ABC"]
        for path in (a, b, c):
            path.write_bytes(path.name.encode())
        replacement = c.read_bytes()
        browser = Mock(now={"path": str(a)})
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
        trash.assert_called_once_with(a)
        self.assertTrue(a.exists())
        self.assertEqual(b.read_bytes(), replacement)
        self.assertIn(str(b), report.call_args.args[1])

    def test_trash_failure_never_unlinks(self):
        import music_library_ui as ui
        path = Path(self.enterContext(tempfile.TemporaryDirectory()), "a.flac")
        path.touch()
        browser = Mock(now=None)
        browser.app.activity_busy.return_value = False
        browser.selected_paths.return_value = [str(path)]
        with patch.object(ui.messagebox, "askyesno", return_value=True), \
             patch.object(ui.messagebox, "showerror") as report, \
             patch.object(ui, "_move_to_trash", side_effect=OSError("trash failed")):
            ui.LibraryBrowser.delete_selected(browser)
        self.assertTrue(path.exists())
        self.assertIn("trash failed", report.call_args.args[1])

    @unittest.skipUnless(hasattr(ctypes, "WinDLL"), "Windows Shell ABI")
    def test_recycle_bin_flags_and_aborted_result(self):
        import music_library_ui as ui
        path = Path(r"C:\音乐\song.flac")

        def abort(pointer):
            op = pointer._obj
            self.assertEqual(ctypes.sizeof(op), 56)
            self.assertEqual((op.wFunc, op.fFlags), (3, 0x454))
            address = ctypes.c_void_p.from_address(ctypes.addressof(op) + type(op).pFrom.offset)
            self.assertEqual(ctypes.wstring_at(address, len(str(path)) + 2), str(path) + "\0\0")
            op.fAnyOperationsAborted = 1
            return 0

        with patch("ctypes.WinDLL") as dll:
            dll.return_value.SHFileOperationW.side_effect = abort
            with self.assertRaises(OSError):
                ui._move_to_trash(path)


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

    def test_reveal_existing_file_directory_and_missing_target(self):
        with tempfile.TemporaryDirectory() as tmp, patch("music_app.sys.platform", "win32"), \
             patch("music_app.subprocess.Popen") as launch, patch("music_app.open_folder") as folder, \
             patch("music_app._win32_open_and_select", return_value=False) as select:
            base = Path(tmp)
            path = base / "01 中文, song.flac"
            path.touch()
            expected = f'explorer.exe /select,"{path.resolve()}"'
            self.assertEqual(_explorer_select_command(base / "album" / ".." / path.name), expected)
            reveal_in_explorer(path)
            launch.assert_called_once_with(expected)
            select.return_value = True
            reveal_in_explorer(path)
            select.assert_called_with(path)
            launch.assert_called_once()
            folder.assert_not_called()
            for item in (base, base / "missing.flac"):
                folder.reset_mock()
                reveal_in_explorer(item)
                folder.assert_called_once_with(base)
            with self.assertRaises(FileNotFoundError):
                reveal_in_explorer(base / "missing" / "song.mp3")

    def test_explorer_command_and_folder_list(self):
        path = Path(r"D:\System\Music\Music Zone\AMDL\Music\艺人\专辑\01 - 歌名.flac")
        self.assertEqual(_explorer_select_command(path), f'explorer.exe /select,"{path.resolve()}"')
        self.assertEqual(containing_folders([self.root, self.root / "test.wav", path, self.root]),
                         [str(self.root), str(path.parent)])

    def test_shell_signatures_and_resource_ownership(self):
        ptr, uint = ctypes.c_void_p, ctypes.c_uint
        target = self.root / "hi.flac"
        for hr, pidl, opened, expected in (
                (0, 0x1abcdef00, 0, True), (1, 17, -1, False), (-2147417850, 19, 0, True),
                (0x80010106, 23, OSError(), False), (1, None, 0, False), (-1, None, 0, False)):
            with self.subTest(hr=hr, pidl=pidl), patch("music_app.ctypes.windll", create=True) as dll:
                ole, shell = dll.ole32, dll.shell32
                ole.CoInitializeEx.return_value = hr
                shell.ILCreateFromPathW.return_value = pidl
                if isinstance(opened, Exception):
                    shell.SHOpenFolderAndSelectItems.side_effect = opened
                else:
                    shell.SHOpenFolderAndSelectItems.return_value = opened
                self.assertIs(_win32_open_and_select(target), expected)
                for fun, args, restype in (
                        (ole.CoInitializeEx, [ptr, uint], ctypes.c_long), (ole.CoUninitialize, [], None),
                        (shell.ILCreateFromPathW, [ctypes.c_wchar_p], ptr), (shell.ILFree, [ptr], None),
                        (shell.SHOpenFolderAndSelectItems, [ptr, uint, ptr, uint], ctypes.c_long)):
                    self.assertEqual((fun.argtypes, fun.restype), (args, restype))
                ole.CoInitializeEx.assert_called_once_with(None, 2)
                self.assertEqual(ole.CoUninitialize.call_count, int(hr in (0, 1)))
                if pidl:
                    shell.ILCreateFromPathW.assert_called_once_with(str(target))
                    shell.SHOpenFolderAndSelectItems.assert_called_once_with(pidl, 0, None, 0)
                    shell.ILFree.assert_called_once_with(pidl)
                else:
                    shell.SHOpenFolderAndSelectItems.assert_not_called()
                    shell.ILFree.assert_not_called()

    def test_player_decodes_switches_and_releases_device(self):
        device = Mock()
        modes = {"open": "stopped", "play": "playing", "pause": "paused", "close": "stopped"}
        mode = "stopped"
        def send(command, buffer, size, hwnd):
            nonlocal mode
            verb = command.split()[0]
            if verb == "status":
                buffer.value = mode
            else:
                mode = modes[verb]
            return 0
        device.mciSendStringW.side_effect = send
        player = AudioPreviewPlayer(self.ffmpeg, winmm=device)
        self.addCleanup(player.stop)
        self.assertEqual(player.status(), "stopped")
        device.mciSendStringW.assert_not_called()
        player.play(self.root / "test.opus", background=True)
        player.decoder.wait(timeout=10)
        wave_path = player.wave
        with wave.open(str(wave_path)) as stream:
            self.assertEqual((stream.getnchannels(), stream.getsampwidth(), stream.getframerate()), (2, 2, 44100))
            self.assertGreater(stream.getnframes(), 0)
        self.assertEqual(player.status(), "playing")
        player.pause()
        self.assertEqual(player.status(), "paused")
        player.resume()
        self.assertEqual(player.status(), "playing")
        player.play(self.root / "hi.flac")
        self.assertFalse(wave_path.parent.exists())
        self.assertEqual(player.status(), "playing")
        mode = "stopped"
        wave_path = player.wave
        self.assertEqual(player.status(), "stopped")
        self.assertFalse(wave_path.parent.exists())
        self.assertEqual(sum(c.args[0].startswith("close ") for c in device.mciSendStringW.call_args_list), 2)

    def test_close_error_releases_preview_and_reopens_with_fresh_alias(self):
        device = Mock()
        def send(command, buffer, size, hwnd):
            if command.startswith("status "):
                buffer.value = "playing"
            return 1 if command.startswith("close ") else 0

        device.mciSendStringW.side_effect = send
        player = AudioPreviewPlayer(self.ffmpeg, winmm=device)
        self.addCleanup(player.stop)
        player.play(self.root / "hi.flac")
        player.pause()
        alias, folder = player.alias, player.wave.parent
        with patch.object(player.temp, "cleanup", wraps=player.temp.cleanup) as cleanup:
            player.stop()
            cleanup.assert_called_once_with()
        self.assertFalse(player.opened)
        self.assertFalse(player.paused)
        self.assertIsNone(player.alias)
        self.assertIsNone(player.wave)
        self.assertFalse(folder.exists())
        player.play(self.root / "test.opus")
        self.assertNotEqual(player.alias, alias)
        self.assertEqual(player.status(), "playing")

    def test_decoder_error_and_cancel_clean_up(self):
        player = AudioPreviewPlayer(self.ffmpeg, winmm=Mock())
        player.play(self.root / "missing.wav", background=True)
        player.decoder.wait(timeout=10)
        wave_path = player.wave
        with self.assertRaises(ValueError):
            player.status()
        self.assertFalse(wave_path.parent.exists())
        player.play(self.root / "hi.flac", background=True)
        wave_path = player.wave
        player.stop()
        self.assertFalse(wave_path.parent.exists())
        player.winmm.mciSendStringW.assert_not_called()
