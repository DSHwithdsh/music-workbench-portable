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
    def test_rejects_malformed_and_unowned_inputs(self):
        with self.assertRaises(ValueError):
            service.send_verification_code(None, "12 456")
        with self.assertRaises(ValueError):
            service.send_verification_code(Path("/another/app/session"), "123456")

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
            fixture = 'stty -echo; printf "Verification code: "; IFS= read -r n; test "$n" = "123456"'
            def run():
                try:
                    service.attach_with_terminal(session, "test")
                except BaseException as error:
                    errors.append(error)
            with (patch.object(service, "ROOT", root), patch.object(service, "read_state", return_value={}),
                  patch.object(service, "owned_container", return_value=state),
                  patch.object(service, "docker_command", return_value=["/bin/sh", "-c", fixture]),
                  patch.object(service.sys, "stdin", user_in), patch.object(service.sys, "stdout", user_out)):
                with self.assertRaises(RuntimeError):
                    service.send_verification_code(session, "123456")
                worker = threading.Thread(target=run, daemon=True)
                worker.start()
                deadline = time.monotonic() + 6
                while not session.with_suffix(".otp").is_fifo() and worker.is_alive() and time.monotonic() < deadline:
                    time.sleep(.025)
                service.send_verification_code(session, "123456")
                worker.join(6)
                self.assertFalse(worker.is_alive())
                self.assertFalse(errors, errors)
                self.assertFalse(session.with_suffix(".otp").exists())
                self.assertNotIn(b"123456", user_out.buffer.getvalue())
