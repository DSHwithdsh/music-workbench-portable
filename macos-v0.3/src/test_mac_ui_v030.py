"""Regression checks for the native v0.3 GUI and its explicit download actions."""
from pathlib import Path
import queue
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from apple_music_ui import AppleMusicApp
from music_core import AUTOMATION_OPTIONS, Settings
from music_tags_ui import TagPanel


class TagFolderTests(unittest.TestCase):
    def test_skip_hidden_folder_entries_but_respect_user_selected_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            song, sidecar = folder / "歌曲.flac", folder / "._歌曲.flac"
            song.touch()
            sidecar.touch()
            trash = folder / ".Trashes"
            trash.mkdir()
            (trash / "旧歌.flac").touch()
            panel = Mock(events=queue.Queue())
            panel.stop.is_set.return_value = False
            with patch("music_tags_ui.read_track", side_effect=lambda p: p) as read:
                TagPanel.load_paths(panel, [], folder=folder)
                kind, (paths, errors, _) = panel.events.get(timeout=10)
                self.assertEqual((kind, paths, errors), ("loaded", [song], []))
                read.assert_called_once_with(song)
                TagPanel.load_paths(panel, [sidecar])
                kind, (paths, errors, _) = panel.events.get(timeout=10)
                self.assertEqual((kind, paths, errors), ("loaded", [sidecar], []))


class MacWindowTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = Settings(output=str(self.folder), auto_open_service_on_startup=True)
        self.enterContext(patch.object(Settings, "load", return_value=self.settings))
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.close_window)

    def close_window(self):
        for after_id in self.root.tk.call("after", "info"):
            self.root.tk.call("after", "cancel", after_id)
        self.root.destroy()

    def test_startup_page_navigation_and_timers_never_probe_or_launch_service(self):
        guards = [self.enterContext(patch(name)) for name in
                  ("music_app.service_status", "apple_music_ui.service_status", "mac_docker_setup.prepare_docker",
                   "mac_runtime.launch_service", "mac_service.prepare")]
        update = self.enterContext(patch.object(AppleMusicApp, "check_updates"))
        self.enterContext(patch.object(AppleMusicApp, "load_recent"))
        self.enterContext(patch("music_library_ui.LibraryBrowser.refresh"))
        app = AppleMusicApp(self.root)
        self.assertTrue(app.settings.auto_open_service_on_startup)
        for key in app.pages:
            app.show_page(key)
            self.root.update()
        done = tk.BooleanVar(self.root)
        self.root.after(1400, lambda: done.set(True))
        self.root.wait_variable(done)
        update.assert_called_once()
        for guard in guards:
            guard.assert_not_called()
        self.assertEqual(app.service.get(), "等待检查")
        self.assertEqual(set(app.automation_vars), set(AUTOMATION_OPTIONS))
        self.assertEqual(len(app.service_checkboxes), 2)
        guards[0].return_value = {10020: True, 20020: True}
        app.refresh_service()
        guards[0].assert_called_once()
        self.assertIn("已就绪", app.service.get())
        self.assertIn("已就绪", app.service_log.get("1.0", "end"))

    def test_queue_context_retry_and_finder_reveal(self):
        app = AppleMusicApp(self.root, interactive=False)
        app.show_page("queue")
        item = "https://music.apple.com/gb/album/example/100?i=101"
        output = self.folder / "歌曲 Sample.m4a"
        output.touch()
        app.update_queue_row({"url": item, "status": "完成", "output": str(output)})
        app.queue_tree.selection_set(item)
        app.queue_tree.focus(item)
        with patch("music_app.subprocess.Popen") as opened:
            app.queue_menu.invoke("打开所在文件夹（定位文件）")
        opened.assert_called_once_with(["/usr/bin/open", "-R", str(output.resolve())])
        app.update_queue_row({"url": item, "status": "失败"})
        with patch.object(app, "start_download") as start:
            app.queue_menu.invoke("仅重试此失败项")
            start.assert_called_once_with([item], retry=True)

    def test_prepared_download_checks_only_pending_work_and_keeps_cancelled_rows(self):
        app = AppleMusicApp(self.root, interactive=False)
        url = "https://music.apple.com/gb/album/example/100?i=101"
        item = {"url": url, "title": "Track", "status": "等待中"}
        pipe = Mock(settings=self.settings)
        with patch("apple_music_ui.service_status") as ports, patch.object(app, "start"):
            app.prepared_download((pipe, (), [item], [], [url]))
            ports.assert_not_called()
        missing = {10020: False, 20020: False}
        with patch("apple_music_ui.service_status", return_value=missing), patch.object(app, "open_service", return_value=False) as opened:
            app.prepared_download((pipe, (), [item], [item], [url]))
            opened.assert_called_once_with(require_confirmation=True)
        self.assertFalse(app.preparing_download)
        self.assertIsNone(app.download_request)
        self.assertEqual(app.queue_rows[url]["status"], "已取消")
        with patch("apple_music_ui.service_status", return_value=dict.fromkeys(missing, True)), \
                patch.object(app, "open_service") as opened, patch.object(app, "start") as start:
            app.prepared_download((pipe, (), [item], [item], [url]))
            opened.assert_not_called()
            work = start.call_args.args[1]
            work(pipe)
            pipe.download.assert_called_once_with([item], (), prepared=True)

    def test_code_submission_targets_own_session_and_keeps_code_out_of_log(self):
        app = AppleMusicApp(self.root, interactive=False)
        with patch("apple_music_ui.simpledialog.askstring") as ask, patch("apple_music_ui.messagebox.showinfo"):
            app.quick_code()
            ask.assert_not_called()
        receipt = self.folder / "session"
        receipt.touch()
        app.service_started_by_app = True
        app.service_session = receipt
        with patch("apple_music_ui.simpledialog.askstring", side_effect=["１２３４５６", "123456"]), \
                patch("apple_music_ui.messagebox.showerror") as error, patch("mac_service.send_verification_code") as send:
            app.quick_code()
            error.assert_called_once()
            send.assert_not_called()
            app.quick_code()
            send.assert_called_once_with(receipt, "123456")
        self.assertNotIn("123456", app.service_log.get("1.0", "end"))


if __name__ == "__main__":
    unittest.main()
