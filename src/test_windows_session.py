"""Offline regressions for first login, persisted WSL sessions and pre-ready exits."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import service_manager as sm


class WindowsSessionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sm, "ROOT", self.root))
        self.enterContext(patch.object(sm, "setup", return_value=True))
        self.enterContext(patch.object(sm, "read_state", return_value={"name": "fixture"}))
        self.ports = self.enterContext(patch.object(sm, "ports_ready", return_value=[]))
        self.cache = self.enterContext(patch.object(sm, "has_account_session", return_value=True))
        self.prompt = self.enterContext(patch.object(sm, "embedded_credentials", return_value=None))
        self.saved = self.enterContext(patch.object(sm.credentials_store, "load_credentials", return_value=None))
        self.child = Mock()
        self.launch = self.enterContext(patch.object(sm.subprocess, "Popen", return_value=self.child))

    def test_existing_session_starts_without_credentials_only_after_both_ports(self):
        self.child.poll.return_value = None
        self.ports.side_effect = [[], [10020], [10020, 20020]]
        self.child.wait.side_effect = [subprocess.TimeoutExpired("fixture", .25), 0]
        sm.start(embedded=True)
        self.prompt.assert_not_called()
        self.saved.assert_not_called()
        args = self.launch.call_args.args[0]
        self.assertEqual(args[-1].splitlines()[-1], "exec chroot /root/rootfs /system/bin/main -H 127.0.0.1")
        self.assertIn("mkdir -p data/data/com.apple.android.music/files/mpl_db", args[-1])
        self.assertEqual(self.launch.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_expired_session_exits_before_regular_login_starts(self):
        self.child.poll.return_value = 1
        sm.start(embedded=True)
        self.launch.assert_called_once()
        self.prompt.assert_called_once()
        self.saved.assert_not_called()

    def test_explicit_account_change_skips_prior_session_until_confirmed(self):
        sm.request_account_change(self.root)
        sm.start(embedded=True)
        self.cache.assert_not_called()
        self.saved.assert_called_once()
        self.prompt.assert_called_once()
        self.assertTrue((self.root / "service-runtime/account-change").exists())

    def test_forced_relogin_skips_both_cache_and_saved_password(self):
        sm.start(embedded=True, relogin=True)
        self.cache.assert_not_called()
        self.saved.assert_not_called()
        self.prompt.assert_called_once()
