import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from evidence import verify_installed_candidate as check


class InstalledCandidateTests(unittest.TestCase):
    def test_receipt_requires_candidate_identity_and_destination(self):
        data = {'pkgid': check.RECEIPT, 'pkg-version': '0.3.5', 'volume': '/', 'install-location': 'Applications'}
        check.check_receipt(data)
        for key in data:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check.check_receipt({**data, key: 'other'})

    def test_receipt_must_be_from_current_install_window(self):
        for stamp in (100, 110, 120):
            self.assertEqual(check.check_install_time({'install-time': stamp}, 100, 120), stamp)
        for stamp in (99, 121, None, '110', 110.0, False):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                check.check_install_time({'install-time': stamp}, 100, 120)

    def test_wrong_digest_stops_before_receipt_query(self):
        with patch.object(check.subprocess, 'check_output') as call:
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                check.verify(Path(__file__), '0' * 64, 100)
            call.assert_not_called()

    def test_changed_payload_fails_before_signature_check(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(check, 'run') as run:
            ref, app = Path(tmp) / 'ref', Path(tmp) / 'app'
            ref.mkdir(); app.mkdir()
            (ref / 'file').write_bytes(b'original')
            (app / 'file').write_bytes(b'modified')
            with self.assertRaisesRegex(ValueError, 'differs'):
                check.compare_bundle(ref, app)
            run.assert_not_called()
