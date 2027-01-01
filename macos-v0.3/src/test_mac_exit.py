import json
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from apple_music_ui import AppleMusicApp
import mac_runtime
import mac_service
from music_core import Pipeline, Settings


class ExitWindowTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Settings, "load", return_value=Settings(output=str(self.folder))))
        self.root = tk.Tk()
        self.app = AppleMusicApp(self.root, interactive=False)
        self.root.update_idletasks()
        self.addCleanup(self.remove_window)

    def exists(self):
        return bool(self.root.tk.call("info", "commands", "."))

    def remove_window(self):
        if self.exists():
            for timer in self.root.tk.call("after", "info"):
                self.root.tk.call("after", "cancel", timer)
            self.root.destroy()

    def until(self, condition):
        deadline = time.monotonic() + 6
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.assertTrue(condition())

    def close_window(self):
        self.root.tk.call(self.root.protocol("WM_DELETE_WINDOW"))

    def own_session(self):
        path = self.folder / "launch-test"
        path.write_text(json.dumps(["owned-container", "owned-start"]), encoding="utf-8")
        self.app.service_session = path
        self.app.service_started_by_app = True
        return path

    def test_close_external_ready_service_and_stop_real_preview(self):
        self.app.show_service_ports({10020: True, 20020: True})
        command = ["/bin/sleep", "60"] if sys.platform == "darwin" else [sys.executable, "-c", "import time; time.sleep(60)"]
        with subprocess.Popen(command) as player:
            self.app.library.player.player = player
            try:
                with (patch("mac_service.stop_session") as stop, patch("mac_service.ports") as ports,
                      patch("music_app.service_status") as probe):
                    self.close_window()
                    self.assertFalse(self.exists())
                    self.assertIsNotNone(player.poll())
                    stop.assert_not_called()
                    ports.assert_not_called()
                    probe.assert_not_called()
            finally:
                if player.poll() is None:
                    player.kill()

    def test_owned_cleanup_waits_and_can_retry_with_the_same_receipt(self):
        session = self.own_session()
        gate = threading.Event()
        self.addCleanup(gate.set)
        def fail_cleanup(path):
            self.assertEqual(path, session)
            gate.wait(4)
            raise RuntimeError("测试关闭失败")
        with (patch("music_app.messagebox.showerror") as alert,
              patch("mac_service.stop_session", side_effect=fail_cleanup) as stop):
            self.close_window()
            self.close_window()
            self.assertTrue(self.app.closing)
            self.assertTrue(self.root.winfo_ismapped())
            gate.set()
            self.until(lambda: not self.app.closing)
            stop.assert_called_once_with(session)
            alert.assert_called_once()
        self.assertEqual(self.app.service_session, session)
        self.assertTrue(self.app.service_started_by_app)
        # A failed quit must leave a usable tag panel in the same window.
        done = Mock()
        self.app.tag_panel.background(lambda: 42, done)
        self.until(lambda: done.called)
        done.assert_called_once_with(42)
        self.assertFalse(self.app.tagging_busy)
        with patch("mac_service.stop_session", return_value=True) as stop:
            if self.root.tk.call("tk", "windowingsystem") == "aqua":
                self.root.tk.call("::tk::mac::Quit")
            else:
                self.close_window()
            self.until(lambda: not self.exists())
            stop.assert_called_once_with(session)

    def test_tag_completion_still_finishes_owned_service_cleanup(self):
        session = self.own_session()
        gate = threading.Event()
        self.addCleanup(gate.set)
        new_work = Mock()
        self.app.tag_panel.background(lambda: gate.wait(4), new_work)
        with patch("mac_service.stop_session", return_value=True) as stop:
            self.close_window()
            self.assertTrue(self.app.tag_panel.stop.is_set())
            self.assertTrue(self.exists())
            stop.assert_not_called()
            gate.set()
            self.until(lambda: not self.exists())
            stop.assert_called_once_with(session)
        new_work.assert_not_called()

    def test_close_during_catalog_preparation_never_launches_a_download(self):
        self.app.interactive = True
        entered, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        def resolve(*args, **kwargs):
            entered.set()
            gate.wait(4)
            return []
        pipe = Pipeline(self.app.settings)
        with (patch("apple_music_ui.Pipeline", return_value=pipe),
              patch.object(pipe, "prepare_downloads"),
              patch("apple_music_ui.resolve_download_items", side_effect=resolve),
              patch("apple_music_ui.service_status") as probe,
              patch.object(self.app, "open_service") as launch,
              patch.object(self.app, "start") as start):
            self.app.start_download(["https://music.apple.com/gb/album/test/123"])
            self.assertTrue(entered.wait(2))
            self.close_window()
            self.assertTrue(pipe.stop.is_set())
            self.assertTrue(pipe.kill.is_set())
            self.assertTrue(self.exists())
            gate.set()
            self.until(lambda: not self.exists())
            probe.assert_not_called()
            launch.assert_not_called()
            start.assert_not_called()
            pipe.prepare_downloads.assert_not_called()

    def test_close_drains_active_pipeline_before_destroying_window(self):
        entered, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        pipe = Mock(stop=threading.Event(), downloads=[], report_path=self.folder / "report")
        pipe.finish.return_value = {"stopped": True, "results": [], "downloads": []}
        def current_track(_):
            entered.set()
            gate.wait(4)
        with (patch.object(Settings, "save"),
              patch("music_app.messagebox.askyesno", side_effect=[False, True]) as confirm):
            self.app.start(self.app.settings, current_track, pipeline=pipe)
            self.assertTrue(entered.wait(2))
            self.close_window()
            self.assertFalse(self.app.closing)
            self.assertFalse(pipe.stop.is_set())
            self.close_window()
            self.assertTrue(pipe.stop.is_set())
            self.assertTrue(self.root.winfo_ismapped())
            pipe.finish.assert_not_called()
            gate.set()
            self.until(lambda: not self.exists())
            pipe.finish.assert_called_once()
            self.assertEqual(confirm.call_count, 2)

    def test_close_during_nested_setup_does_not_start_the_service(self):
        self.app.interactive = True
        with (patch("music_app.DownloadEnvironmentDialog") as dialog,
              patch("music_app.service_status", return_value={10020: False, 20020: False}) as probe,
              patch("mac_runtime.launch_service") as launch):
            def nested_close():
                self.close_window()
                self.assertTrue(self.exists())
                return True  # A ready notification raced with the user's quit.
            dialog.return_value.run.side_effect = nested_close
            self.assertFalse(self.app.open_service())
            dialog.return_value.cancel.assert_called_once()
            launch.assert_not_called()
            probe.assert_called_once()
            self.until(lambda: not self.exists())


class ExitSessionTests(unittest.TestCase):
    def test_command_finishes_with_the_helper_and_checks_pending_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "service-runtime").mkdir()
            name = "launch-" + "d" * 32
            with patch.object(mac_runtime, "ROOT", root), patch.object(mac_runtime.subprocess, "Popen"):
                mac_runtime.launch_service(name)
            shell = (root / "service-runtime" / (name + ".command")).read_text(encoding="utf-8")
            self.assertNotIn("read -r", shell)
            self.assertIn("|| exit 0", shell)
            self.assertIn("\nexec ", shell)

    @unittest.skipUnless(sys.platform == "darwin", "Uses native advisory file locks")
    def test_stop_waits_for_terminal_and_revoked_launch_stays_idle(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp) / "service-runtime"
            runtime.mkdir()
            session = runtime / ("launch-" + "c" * 32)
            session.write_text(json.dumps(["id", "start"]), encoding="utf-8")
            active, finished = threading.Event(), threading.Event()
            def attached(path):
                active.set()
                deadline = time.monotonic() + 4
                while path.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                time.sleep(.075)
                finished.set()
            with (patch.object(mac_service, "ROOT", Path(temp)), patch.object(mac_service, "ports") as probe,
                  patch.object(mac_service, "start_from_terminal", side_effect=attached) as start,
                  patch.object(mac_service, "stop", return_value=True) as stop):
                worker = threading.Thread(target=mac_service.main, args=(["--session", session.name],))
                worker.start()
                try:
                    self.assertTrue(active.wait(2))
                    self.assertTrue(mac_service.stop_session(session))
                    self.assertTrue(finished.is_set())
                    stop.assert_called_once_with(["id", "start"])
                    mac_service.main(["--session", session.name])
                    self.assertEqual(start.call_count, 1)
                    self.assertFalse(session.with_suffix(".terminal").exists())
                    probe.assert_not_called()
                finally:
                    worker.join(5)
