"""Windows service UI interactions with synthetic prompts and an in-memory helper."""
import io
import json
import unittest
from unittest.mock import Mock, patch

from apple_music_ui import AppleMusicApp


class WindowsLoginUiTests(unittest.TestCase):
    def setUp(self):
        app = self.app = AppleMusicApp.__new__(AppleMusicApp)
        app.interactive = app.service_started_by_app = True
        app.busy = app.tagging_busy = False
        app.startup_open_pending = False
        app.download_request = app.service_action = None
        app.login_stage = "starting"
        app.last_otp_id = 0
        app.pending_otp = app.otp_dialog = None
        app.root = Mock()
        self.idles = []
        app.root.after_idle.side_effect = lambda fn, *args: self.idles.append((fn, args))
        for name in ("phase", "service", "service_button", "service_dot", "code_button", "show_page",
                     "service_log", "toggle_service_log", "append_service_log", "refresh_service"):
            setattr(app, name, Mock())
        app.service_log.frame.winfo_manager.return_value = ""
        self.proc = app.service_process = Mock()
        self.proc.poll.return_value = None
        self.proc.stdin = io.StringIO()
        self.ports = self.enterContext(patch("music_app.service_status", return_value={10020: False, 20020: False}))
        self.ask = self.enterContext(patch("music_app.simpledialog.askstring", return_value="000001"))

    def drain(self):
        while self.idles:
            fn, args = self.idles.pop(0)
            fn(*args)

    def request(self, ident, kind="2fa"):
        self.app.service_prompt(self.proc, {"kind": kind, "request_id": ident})

    def responses(self):
        return [json.loads(line) for line in self.proc.stdin.getvalue().splitlines()]

    def test_manual_code_before_credentials_cannot_consume_the_login_reply(self):
        self.app.quick_code()
        self.app.service_prompt(self.proc, {"kind": "2fa"})
        self.request(True)
        self.request(-1)
        self.drain()
        self.ask.assert_not_called()
        self.assertEqual(self.responses(), [])
        self.ask.side_effect = ("test@example.invalid", "fixture-only")
        self.app.service_prompt(self.proc, {"kind": "credentials"})
        self.assertEqual(self.responses(), [{"apple_id": "test@example.invalid", "password": "fixture-only"}])

    def test_dismiss_and_invalid_code_keep_the_same_challenge(self):
        self.ask.side_effect = (None, "not-a-code", "000002")
        self.request(2)
        self.drain()
        self.assertEqual(self.responses(), [])
        self.app.quick_code()
        self.assertEqual(self.app.pending_otp, 2)
        self.app.code_button.configure.assert_called_with(state="normal")
        self.app.quick_code()
        self.app.quick_code()
        self.request(2)
        self.drain()
        self.assertEqual(self.responses(), [{"code": "000002", "request_id": 2}])
        self.assertEqual(self.app.login_stage, "submitted")
        self.app.code_button.configure.assert_called_with(state="disabled")
        self.proc.terminate.assert_not_called()

    def test_challenge_replaced_while_dialog_open(self):
        def replace(*_args, **_kwargs):
            self.request(4)
            self.ask.side_effect = None
            self.ask.return_value = "000004"
            return "000003"
        self.ask.side_effect = replace
        self.request(3)
        self.drain()
        self.assertEqual(self.responses(), [{"code": "000004", "request_id": 4}])
        self.assertEqual(self.ask.call_count, 2)

    def test_withdrawal_and_exit_ignore_late_responses(self):
        self.ask.side_effect = lambda *_args, **_kwargs: (self.request(5, "2fa_closed"), "000005")[1]
        self.request(5)
        self.drain()
        self.assertEqual(self.responses(), [])
        self.request(5)
        self.assertEqual(self.idles, [])
        self.ask.side_effect = lambda *_args, **_kwargs: (setattr(self.proc.poll, "return_value", 1), "000006")[1]
        self.request(6)
        self.drain()
        self.assertEqual(self.responses(), [])

    def test_open_with_live_helper_shows_its_login_and_never_launches_another(self):
        with patch("music_app.subprocess.Popen") as launch:
            for _ in range(2):
                self.app.service_action = "open"
                self.app.service_checked({"status": "distro_ready"})
            launch.assert_not_called()
        self.app.show_page.assert_called_with("queue")
        self.app.toggle_service_log.assert_called()
        self.app.service_button.configure.assert_called_with(text="查看登录进度")

    def test_exit_before_ready_stays_visible_after_refresh(self):
        self.app.service_exited(Mock(), 123)
        self.app.append_service_log.assert_not_called()
        self.proc.poll.return_value = 0
        self.app.service_exited(self.proc, 0)
        self.app.service_checked({"status": "distro_ready"})
        self.assertEqual(self.app.login_stage, "failed")
        self.app.service_button.configure.assert_called_with(text="重试登录")
        self.app.service_dot.configure.assert_called_with(fg="#d70015")
        self.app.phase.set.assert_called_once()
        self.app.login_stage = "ready"
        self.app.service_exited(self.proc, 0)
        self.assertEqual(self.app.login_stage, "stopped")


if __name__ == "__main__":
    unittest.main()
