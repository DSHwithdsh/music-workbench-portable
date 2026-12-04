import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import credentials_store as store


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profile = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, MUSIC_WORKBENCH_CRED_DIR=profile))
        self.primary, self.profile = store.credential_paths(self.root)
        self.login = ("fixture@example.invalid", "fixture-秘密-123")

    def test_mask(self):
        for value, hint in (("", ""), ("a", "a***"), ("ab", "a***"), ("abc", "a***c"),
                            ("@x", "***"), (self.login[0], "f***e@example.invalid")):
            self.assertEqual(store.mask_apple_id(value), hint)

    @unittest.skipUnless(os.name == "nt", "requires Windows DPAPI")
    def test_round_trip_and_envelope(self):
        self.assertEqual(store.save_credentials(self.root, *self.login), self.primary)
        self.assertEqual(store.load_credentials(self.root), self.login)
        self.assertEqual(self.primary.read_bytes(), self.profile.read_bytes())
        envelope = json.loads(self.primary.read_text(encoding="utf-8"))
        self.assertEqual(envelope["protection"], "win32-dpapi-current-user")
        self.assertEqual(envelope["apple_id_hint"], "f***e@example.invalid")
        for secret in self.login:
            self.assertNotIn(secret, json.dumps(envelope, ensure_ascii=False))
        self.assertEqual(store.credential_status(self.root)["source"], "local")

    @unittest.skipUnless(os.name == "nt", "requires Windows DPAPI")
    def test_recover_missing_or_corrupt_primary(self):
        store.save_credentials(self.root, *self.login)
        for corruption in (None, b"{}", b"not json"):
            if corruption is None:
                self.primary.unlink()
            else:
                self.primary.write_bytes(corruption)
            self.assertEqual(store.credential_status(self.root)["source"], "profile")
            self.assertEqual(store.load_credentials(self.root), self.login)
            self.assertEqual(self.primary.read_bytes(), self.profile.read_bytes())

    @unittest.skipUnless(os.name == "nt", "requires Windows DPAPI")
    def test_clear_both_locations(self):
        store.save_credentials(self.root, *self.login)
        self.assertTrue(store.clear_credentials(self.root))
        self.assertFalse(self.primary.exists() or self.profile.exists())
        self.assertFalse(store.clear_credentials(self.root))
        self.assertIsNone(store.load_credentials(self.root))

    def test_empty_fields(self):
        for login in ((" ", "secret"), ("account", "")):
            with self.assertRaises(ValueError):
                store.save_credentials(self.root, *login)
        self.assertFalse(self.primary.exists() or self.profile.exists())
