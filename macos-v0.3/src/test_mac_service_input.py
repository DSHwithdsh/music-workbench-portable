import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import mac_service as service


class VerificationInputTests(unittest.TestCase):
    def test_non_auth_codes(self):
        for kind in ("postal", "zip", "area", "promo", "discount", "coupon", "country", "error",
                     "status", "exit", "return", "http", "source", "currency", "language", "invite", "referral"):
            for line in (f"{kind} code", f"Please enter your {kind} code: "):
                with self.subTest(line=line):
                    self.assertFalse(service.is_otp_prompt(line))
        for count in (3, 11):
            self.assertFalse(service.is_otp_prompt(f"Please enter the {count}-digit code:"))

    def test_only_interactive_otp_requests_match(self):
        for text in ("Enter the verification code", "Enter the verification code:",
                     "Please enter your verification code:", "Please enter your access code:",
                     *(f"Enter the {count}-digit code:" for count in range(4, 11)),
                     "Enter 2FA code: ", "Verification code: ", "请输入 Apple 验证码：", "Enter your OTP",
                     "Security code：", "Please enter the code sent to your phone", "\x1b[1m验证码：\x1b[0m "):
            with self.subTest(text=text):
                self.assertTrue(service.is_otp_prompt(text))
        for text in ("OTP verified", "2FA enabled", "Verification code: accepted", "已发送验证码", "无需输入验证码",
                     "正在启动服务。验证码可在工作台中输入。", "[MediaPlatform] Enter 2FA code:",
                     "URLRequest: Enter your OTP", "[+] Verification code:",
                     "https://auth.example.invalid/otp/1.5/verify: Enter 2FA code:"):
            with self.subTest(text=text):
                self.assertFalse(service.is_otp_prompt(text))

    def test_service_cli_reports_expected_failures_without_traceback(self):
        with patch.object(service, "start", side_effect=service.ServiceTerminalError("下载服务已退出")):
            with self.assertRaises(SystemExit) as result:
                service.main([])
        self.assertEqual(result.exception.code, "下载服务已退出")

    def test_rejects_malformed_and_unowned_inputs(self):
        with self.assertRaises(ValueError):
            service.send_verification_code(None, "12 456")
        with self.assertRaises(ValueError):
            service.send_verification_code(Path("/another/app/session"), "123456")

    @unittest.skipUnless(sys.platform == "darwin", "Requires a macOS terminal")
    def test_mount_denial_drains_final_output_and_keeps_input_out_of_diagnostics(self):
        import pty
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory) / "launch-diagnostic"
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            user_in = Mock()
            user_in.fileno.return_value = slave
            terminal = Mock(buffer=io.BytesIO())
            for output, expected in (("private@example.invalid\\nmount /dev/uran", "/dev/urandom"),
                                     ("private@example.invalid", "退出码 7")):
                suffix = "dom failed: Operation not permitted" if expected == "/dev/urandom" else ""
                fixture = f"printf '{output}'; sleep 0.04; printf '{suffix}'; exit 7"
                with (self.subTest(expected=expected), patch.object(service.sys, "stdin", user_in),
                      patch.object(service.sys, "stdout", terminal), patch.object(service, "ports") as ports,
                      patch.object(service, "docker_command", return_value=["/bin/sh", "-c", fixture])):
                    with self.assertRaises(service.ServiceTerminalError) as caught:
                        service.attach_with_terminal(session, "test")
                    self.assertIn(expected, str(caught.exception))
                    self.assertNotIn("private@", str(caught.exception))
                    ports.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])

    @unittest.skipUnless(sys.platform == "darwin", "Requires a macOS terminal")
    def test_transient_output_and_authenticated_service_never_open_input(self):
        import pty
        with tempfile.TemporaryDirectory() as directory:
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            user_in = Mock()
            user_in.fileno.return_value = slave
            terminal = Mock(buffer=io.BytesIO())
            script = ("printf 'Verification code: '; sleep 0.10; printf 'accepted\\n'; "
                      "printf '[MediaPlatform] Verification code: '; sleep 0.45; printf '\\n'; "
                      "printf 'Enter 2FA code: '; sleep 0.6")
            with (patch.object(service.sys, "stdin", user_in), patch.object(service.sys, "stdout", terminal),
                  patch.object(service.os, "mkfifo", side_effect=AssertionError("Unexpected GUI prompt")),
                  patch.object(service, "ports", return_value=[10020, 20020]) as ports,
                  patch.object(service, "docker_command", return_value=["/bin/sh", "-c", script])):
                service.attach_with_terminal(Path(directory) / "launch-test", "test")
            ports.assert_called_once()

    @unittest.skipUnless(sys.platform == "darwin", "Requires a macOS terminal and FIFO")
    def test_only_current_prompt_accepts_one_code_without_echo(self):
        import pty
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "service-runtime"
            folder.mkdir()
            session = folder / ("launch-" + "a" * 32)
            session.write_text(json.dumps(["test", "started"]))
            state = {"Id": "test", "State": {"StartedAt": "started", "Running": True}}
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            user_in = Mock()
            user_in.fileno.return_value = slave
            user_out = Mock(buffer=io.BytesIO())
            errors = []
            fixture = ('stty -echo; printf "Verification code: "; sleep 0.7; printf "  "; '
                       'IFS= read -r n; test "$n" = "123456"')
            def run():
                try:
                    service.attach_with_terminal(session, "test")
                except BaseException as error:
                    errors.append(error)
            with (patch.object(service, "ROOT", root), patch.object(service, "read_state", return_value={}),
                  patch.object(service, "owned_container", return_value=state),
                  patch.object(service, "ports", return_value=[]),
                  patch.object(service, "docker_command", return_value=["/bin/sh", "-c", fixture]),
                  patch.object(service.sys, "stdin", user_in), patch.object(service.sys, "stdout", user_out)):
                with self.assertRaises(RuntimeError):
                    service.send_verification_code(session, "123456")
                worker = threading.Thread(target=run, daemon=True)
                worker.start()
                deadline = time.monotonic() + 6
                while not session.with_suffix(".otp").is_fifo() and worker.is_alive() and time.monotonic() < deadline:
                    time.sleep(.025)
                identity = service.pending_verification_prompt(session)
                self.assertIsNotNone(identity)
                time.sleep(.8)  # Trailing prompt formatting must not issue a second prompt.
                self.assertEqual(service.pending_verification_prompt(session), identity)
                with self.assertRaises(service.VerificationPromptError):
                    service.send_verification_code(session, "123456", expected_prompt=(0, 0, 0))
                service.send_verification_code(session, "123456")
                worker.join(6)
                self.assertFalse(worker.is_alive())
                self.assertFalse(errors, errors)
                self.assertFalse(session.with_suffix(".otp").exists())
                self.assertNotIn(b"123456", user_out.buffer.getvalue())
