"""Windows GUI ownership, activation and entry point regressions."""
import ast
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, call, patch
import uuid

import single_instance as si


SRC = Path(__file__).resolve().parent
GLOBAL = "Local\\MusicWorkbench-SingleInstance"


class ScopeTests(unittest.TestCase):
    def test_desktop_and_custom_roots(self):
        exe_dir = Path(sys.executable).resolve().parent
        with patch.dict(os.environ, MUSIC_WORKBENCH_ROOT=""):
            desktop = si.SingleInstance(SRC)
            self.assertEqual(desktop.mutex_name, GLOBAL)
            self.assertEqual(desktop.state_path, Path(tempfile.gettempdir()).resolve()
                             / "MusicWorkbench" / "instance-global.json")
            self.assertTrue(desktop._allow_title_fallback)
            os.environ["MUSIC_WORKBENCH_ROOT"] = str(exe_dir)
            with patch.object(sys, "frozen", False, create=True):
                custom = si.SingleInstance(exe_dir)
                digest = hashlib.sha256(str(exe_dir).casefold().encode()).hexdigest()[:16]
                self.assertEqual(custom.mutex_name, f"{GLOBAL}-{digest}")
                self.assertEqual(custom.state_path.name, f"instance-{digest}.json")
                self.assertFalse(custom._allow_title_fallback)
            with patch.object(sys, "frozen", True, create=True):
                self.assertEqual(si.SingleInstance(exe_dir).mutex_name, GLOBAL)
                os.environ["MUSIC_WORKBENCH_ROOT"] = str(exe_dir / "custom")
                self.assertNotEqual(si.SingleInstance().mutex_name, GLOBAL)
            explicit = si.SingleInstance(scope_name="test/工作台")
            digest = hashlib.sha256("test/工作台".encode()).hexdigest()[:16]
            self.assertEqual(explicit.mutex_name, f"{GLOBAL}-{digest}")
            self.assertFalse(explicit._allow_title_fallback)


@unittest.skipUnless(os.name == "nt", "Win32 mutex and window APIs")
class SingleInstanceTests(unittest.TestCase):
    def setUp(self):
        self.scope = "MusicWorkbench-test-" + uuid.uuid4().hex
        self.folder = Path(tempfile.gettempdir()) / self.scope
        self.folder.mkdir()
        self.addCleanup(self.folder.rmdir)
        self.guard = self.new_guard()
        self.path = self.guard.state_path
        self.addCleanup(self.path.unlink, missing_ok=True)

    def new_guard(self):
        guard = si.SingleInstance(scope_name=self.scope, state_dir=self.folder)
        self.addCleanup(guard.release)
        return guard

    def test_duplicate_activates_and_releases_its_extra_handle(self):
        self.assertTrue(self.guard.acquire())
        self.assertTrue(self.guard.acquire())
        duplicate = self.new_guard()
        with patch.object(duplicate, "activate_existing") as activate:
            self.assertFalse(duplicate.acquire())
            activate.assert_called_once_with()
        self.guard.release()
        self.guard.release()
        self.assertTrue(self.new_guard().acquire())

    def test_mutex_failure_policy(self):
        with (patch.object(si.kernel32, "CreateMutexW", return_value=None),
              patch.object(ctypes, "get_last_error", side_effect=[5, 8]),
              patch.object(self.guard, "activate_existing") as activate):
            self.assertFalse(self.guard.acquire())
            self.assertTrue(self.guard.acquire())
            activate.assert_called_once_with()

    def test_register_frame_and_remove_only_owned_state(self):
        self.assertTrue(self.guard.acquire())
        root = Mock()
        root.winfo_id.return_value = 123
        with patch.object(si.user32, "GetAncestor", return_value=456) as ancestor:
            self.guard.register_window(root)
        raw, flag = ancestor.call_args.args
        self.assertEqual((raw.value, flag), (123, si.GA_ROOT))
        self.assertEqual(json.loads(self.path.read_text()), {"pid": os.getpid(), "hwnd": 456})
        self.guard.release()
        self.assertFalse(self.path.exists())
        self.assertTrue(self.guard.acquire())
        other = {"pid": os.getpid() + 1, "hwnd": 456}
        self.path.write_text(json.dumps(other))
        self.guard.release()
        self.assertEqual(json.loads(self.path.read_text()), other)
        self.assertTrue(self.new_guard().acquire())

    def test_failed_replace_preserves_existing_state_and_cleans_temp(self):
        self.path.write_text("broken")
        with patch.object(os, "replace", side_effect=PermissionError):
            self.guard.register_window(123)
        self.guard.release()
        self.assertEqual(self.path.read_text(), "broken")
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_reparse_points_are_ignored(self):
        state = {"pid": os.getpid(), "hwnd": 456}
        self.path.write_text(json.dumps(state))
        original = Path.lstat
        for unsafe in (self.path, self.path.parent):
            def lstat(path):
                if path == unsafe:
                    return Mock(st_mode=0, st_file_attributes=si.stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return original(path)

            with self.subTest(unsafe=unsafe), patch.object(Path, "lstat", lstat):
                self.guard.register_window(123)
                self.assertEqual(self.guard._read_state(), {})
                self.guard.release()
                self.assertEqual(json.loads(self.path.read_text()), state)

    @patch.object(si, "user32")
    def test_activate_minimized_visible_and_hidden(self, user):
        pid = os.getpid() + 1
        self.path.write_text(json.dumps({"pid": pid, "hwnd": 456}))
        user.GetWindowThreadProcessId.side_effect = lambda hwnd, owner: setattr(owner._obj, "value", pid)
        user.GetLastActivePopup.return_value = None
        user.SetForegroundWindow.return_value = 1
        for iconic, visible, show in ((True, True, si.SW_RESTORE), (False, True, None),
                                      (False, False, si.SW_SHOW)):
            with self.subTest(iconic=iconic, visible=visible):
                user.reset_mock()
                user.IsIconic.return_value = iconic
                user.IsWindowVisible.return_value = visible
                self.assertTrue(self.guard.activate_existing(timeout=0))
                user.IsWindow.assert_called_once_with(456)
                user.GetLastActivePopup.assert_called_once_with(456)
                self.assertEqual(user.AllowSetForegroundWindow.call_args.args[0].value, pid)
                if show is None:
                    user.ShowWindow.assert_not_called()
                else:
                    user.ShowWindow.assert_called_once_with(456, show)
                user.BringWindowToTop.assert_called_once_with(456)
                user.SetForegroundWindow.assert_called_once_with(456)
                user.SetWindowPos.assert_not_called()

    @patch.object(si, "user32")
    def test_activate_restores_owner_and_focuses_popup(self, user):
        user.GetLastActivePopup.return_value = 789
        user.IsWindow.return_value = True
        user.IsWindowVisible.return_value = False
        user.SetForegroundWindow.return_value = 1
        for owner_show, popup_show in ((si.SW_RESTORE, si.SW_SHOW), (si.SW_SHOW, si.SW_RESTORE)):
            with self.subTest(owner_show=owner_show), patch.object(
                    self.guard, "_registered_window", return_value=(123, 456)):
                user.reset_mock()
                user.IsIconic.side_effect = [owner_show == si.SW_RESTORE, popup_show == si.SW_RESTORE]
                self.assertTrue(self.guard.activate_existing(timeout=0))
                user.GetLastActivePopup.assert_called_once_with(456)
                user.IsWindow.assert_called_once_with(789)
                self.assertEqual(user.ShowWindow.call_args_list, [call(456, owner_show), call(789, popup_show)])
                user.BringWindowToTop.assert_called_once_with(789)
                user.SetForegroundWindow.assert_called_once_with(789)
                user.SetWindowPos.assert_not_called()

    @patch.object(si, "user32")
    def test_foreground_denied_retries_after_temporary_topmost(self, user):
        user.GetLastActivePopup.return_value = 789
        user.IsWindow.return_value = True
        user.IsIconic.return_value = False
        user.IsWindowVisible.return_value = True
        user.SetForegroundWindow.side_effect = [0, 1]
        with patch.object(self.guard, "_registered_window", return_value=(123, 456)):
            self.assertTrue(self.guard.activate_existing(timeout=0))
        flags = si.SWP_NOMOVE | si.SWP_NOSIZE | si.SWP_SHOWWINDOW
        self.assertEqual(user.method_calls[-6:], [
            call.BringWindowToTop(789),
            call.SetForegroundWindow(789),
            call.SetWindowPos(789, si.HWND_TOPMOST, 0, 0, 0, 0, flags),
            call.SetWindowPos(789, si.HWND_NOTOPMOST, 0, 0, 0, 0, flags),
            call.BringWindowToTop(789),
            call.SetForegroundWindow(789),
        ])

    @patch.object(si, "user32")
    def test_topmost_error_still_clears_topmost(self, user):
        user.GetLastActivePopup.return_value = 456
        user.IsWindow.return_value = True
        user.IsIconic.return_value = False
        user.SetForegroundWindow.return_value = 0
        user.SetWindowPos.side_effect = [OSError("topmost failed"), 1]
        with (patch.object(self.guard, "_registered_window", return_value=(123, 456)),
              self.assertRaisesRegex(OSError, "topmost failed")):
            self.guard.activate_existing(timeout=0)
        flags = si.SWP_NOMOVE | si.SWP_NOSIZE | si.SWP_SHOWWINDOW
        self.assertEqual(user.SetWindowPos.call_args_list, [
            call(456, si.HWND_TOPMOST, 0, 0, 0, 0, flags),
            call(456, si.HWND_NOTOPMOST, 0, 0, 0, 0, flags),
        ])

    @patch.object(si, "user32")
    def test_waits_for_registration_during_startup(self, user):
        user.GetLastActivePopup.return_value = 789
        user.IsWindow.return_value = False
        user.SetForegroundWindow.return_value = 1
        with (patch.object(self.guard, "_registered_window", side_effect=[None, (os.getpid() + 1, 456)]),
              patch.object(time, "sleep") as sleep):
            self.assertTrue(self.guard.activate_existing())
            sleep.assert_called_once_with(0.05)
            user.GetLastActivePopup.assert_called_once_with(456)
            user.IsWindow.assert_called_once_with(789)
            user.SetForegroundWindow.assert_called_once_with(456)
            user.SetWindowPos.assert_not_called()

    @patch.object(si, "user32")
    def test_reject_stale_and_own_windows_without_title_fallback(self, user):
        pid = os.getpid()
        user.GetWindowThreadProcessId.side_effect = lambda hwnd, owner: setattr(owner._obj, "value", pid)
        for data in ([], {"pid": pid, "hwnd": 456}, {"pid": pid + 1, "hwnd": 456},
                     {"pid": pid + 1, "hwnd": "456"}):
            self.path.write_text(json.dumps(data))
            self.assertFalse(self.guard.activate_existing(timeout=0))
        user.EnumWindows.assert_not_called()
        user.GetLastActivePopup.assert_not_called()
        user.SetForegroundWindow.assert_not_called()
        user.SetWindowPos.assert_not_called()

    @patch.object(si, "user32")
    def test_global_title_fallback_skips_own_and_hidden_windows(self, user):
        with patch.dict(os.environ, MUSIC_WORKBENCH_ROOT=""):
            guard = si.SingleInstance(state_dir=self.folder)

        def enumerate_windows(visit, param):
            for hwnd in (1, 2, 3, 4):
                if not visit(hwnd, param):
                    break

        def get_title(hwnd, buffer, size):
            buffer.value = "Other" if hwnd == 3 else "Music 工作台 v1"
            return len(buffer.value)

        user.EnumWindows.side_effect = enumerate_windows
        user.IsWindowVisible.side_effect = lambda hwnd: hwnd != 2
        user.GetWindowThreadProcessId.side_effect = lambda hwnd, owner: setattr(
            owner._obj, "value", os.getpid() + hwnd - 1)
        user.GetWindowTextW.side_effect = get_title
        user.GetLastActivePopup.return_value = 4
        user.SetForegroundWindow.return_value = 1
        self.assertTrue(guard.activate_existing(timeout=0))
        user.GetLastActivePopup.assert_called_once_with(4)
        user.SetForegroundWindow.assert_called_once_with(4)
        user.SetWindowPos.assert_not_called()

    def test_process_exit_releases_mutex(self):
        child = """
import sys
from unittest.mock import patch
from single_instance import SingleInstance, user32

guard = SingleInstance(scope_name=sys.argv[1], state_dir=sys.argv[2])
if sys.argv[3] == "hold":
    import tkinter as tk
    if not guard.acquire():
        sys.exit(1)
    root = tk.Tk()
    root.withdraw()
    root.update_idletasks()
    guard.register_window(root)
    root.after(30000, root.destroy)
    root.mainloop()
elif sys.argv[3] == "duplicate":
    # Validate the real cross-process HWND without stealing focus during tests.
    with (patch.object(user32, "ShowWindow"), patch.object(user32, "BringWindowToTop"),
          patch.object(user32, "AllowSetForegroundWindow"), patch.object(user32, "SetForegroundWindow") as focus):
        if guard.acquire():
            sys.exit(2)
        focus.assert_called_once()
else:
    if not guard.acquire():
        sys.exit(3)
    guard.release()
"""
        command = [sys.executable, "-B", "-c", child, self.scope, str(self.folder)]
        with subprocess.Popen(command + ["hold"], cwd=SRC) as first:
            try:
                deadline = time.monotonic() + 10
                while not self.path.exists() and first.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(self.path.exists(), "Tk child did not register a window")
                self.assertEqual(json.loads(self.path.read_text())["pid"], first.pid)
                subprocess.run(command + ["duplicate"], cwd=SRC, check=True, timeout=10)
            finally:
                first.terminate()
                first.wait(timeout=10)
        subprocess.run(command + ["restart"], cwd=SRC, check=True, timeout=10)


def main_node(filename):
    tree = ast.parse((SRC / filename).read_text(encoding="utf-8"))
    return next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")


def load_main(filename, **namespace):
    # Exercise startup without loading the bundled tag and codec dependencies.
    module = ast.Module(body=[main_node(filename)], type_ignores=[])
    exec(compile(module, filename, "exec"), namespace)
    return namespace["main"]


class EntryTests(unittest.TestCase):
    def test_cli_modes_exit_before_guard(self):
        main = main_node("portable_entry.py")
        guard_import = next(node for node in main.body
                            if isinstance(node, ast.ImportFrom) and node.module == "single_instance")
        acquire = next(node for node in ast.walk(main)
                       if isinstance(node, ast.Attribute) and node.attr == "acquire")
        self.assertLess(guard_import.lineno, acquire.lineno)
        flags = set()
        for branch in main.body[:main.body.index(guard_import)]:
            if isinstance(branch, ast.If):
                end = branch.body[-1]
                if isinstance(end, ast.Try):
                    self.assertTrue(all(isinstance(h.body[-1], ast.Raise) for h in end.handlers))
                    end = end.body[-1]
                self.assertIsInstance(end, (ast.Return, ast.Raise))
                flags.update(node.value for node in ast.walk(branch.test)
                             if isinstance(node, ast.Constant) and str(node.value).startswith("--"))
        self.assertEqual(flags, {"--navidrome-setup", "--extension-worker", "--apply-update",
                                "--recover-update", "--update-probe", "--tag-self-test",
                                "--online-match-test", "--self-test", "--gui-smoke", "--doctor", "--service"})

    def test_portable_guard_precedes_recovery_and_is_passed_to_ui(self):
        main = load_main("portable_entry.py", ROOT=SRC, sys=Mock(argv=["MusicWorkbench.exe"]))
        update, ui = Mock(), Mock()
        with (patch.dict(sys.modules, windows_update=update, apple_music_ui=ui),
              patch("threading.Thread") as thread, patch.object(si, "SingleInstance") as factory):
            guard = factory.return_value
            guard.acquire.return_value = False
            main()
            update.recover_on_startup.assert_not_called()
            guard.release.assert_not_called()
            guard.acquire.return_value = True
            update.recover_on_startup.return_value = True
            main()
            guard.release.assert_called_once_with()
            thread.assert_not_called()
            ui.main.assert_not_called()
            update.recover_on_startup.return_value = False
            main()
            ui.main.assert_called_once_with(instance_guard=guard)
            self.assertEqual(guard.release.call_count, 2)

    def test_direct_and_borrowed_guard(self):
        tk = Mock()
        root = tk.Tk.return_value
        main = load_main("apple_music_ui.py", ROOT=SRC, tk=tk, AppleMusicApp=Mock(),
                         enable_windows_dpi_awareness=Mock())
        with patch.object(si, "SingleInstance") as factory:
            owned = factory.return_value
            owned.acquire.return_value = False
            main()
            tk.Tk.assert_not_called()
            owned.release.assert_not_called()
            owned.acquire.return_value = True
            main(instance_guard=None)
            self.assertEqual(owned.acquire.call_count, 2)
            owned.release.assert_called_once_with()
            root.update_idletasks.assert_called_once_with()
            delay, callback = root.after.call_args.args
            self.assertEqual(delay, 100)
            callback()
            root.state.assert_called_once_with("zoomed")
            self.assertEqual(owned.register_window.call_args_list, [call(root), call(root)])
            factory.reset_mock()
            borrowed = Mock()
            main(instance_guard=borrowed)
            factory.assert_not_called()
            borrowed.acquire.assert_not_called()
            borrowed.register_window.assert_called_once_with(root)
            borrowed.release.assert_not_called()


if __name__ == "__main__":
    unittest.main()
