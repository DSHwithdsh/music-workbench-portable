import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evidence import verify_frozen_offline as verifier


class FrozenEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.report = self.root / 'result.json'

    def run_fixture(self):
        return verifier.run_offline('fixture', self.root, self.root / 'state', self.report)

    def test_timeout_retains_partial_output_without_reporting_success(self):
        self.report.write_text('{"success": true}')
        error = subprocess.TimeoutExpired(['fixture'], 120, output=b'progress\xff', stderr=b'waiting')
        with patch.object(verifier.subprocess, 'run', side_effect=error):
            result = self.run_fixture()
        self.assertFalse(result['success'])
        self.assertIsNone(result['exit_code'])
        self.assertEqual(result['timeout_seconds'], 120)
        self.assertEqual(result['stdout'], 'progress\ufffd')
        self.assertEqual(result['stderr'], 'waiting')

    def test_strict_coverage_checks_count_and_explicit_skip_fields(self):
        for fields, count, accepted in (
                ({'skipped': [], 'expected_failures': []}, 95, True),
                ({'skipped': [], 'expected_failures': []}, 94, False),
                ({'skipped': [{'reason': 'fixture'}], 'expected_failures': []}, 95, False),
                ({'skipped': [], 'expected_failures': ['fixture']}, 95, False),
                ({}, 95, False)):
            with self.subTest(fields=fields, count=count):
                result = dict(success=True, tests=count, **fields)
                verifier.check_coverage(result, 95, True)
                self.assertIs(result['success'], accepted)
                self.assertEqual('coverage_errors' in result, not accepted)

    def test_nonzero_exit_preserves_original_test_details(self):
        self.report.write_text('{"offline":true,"success":false,"tests":1,"output":"failed assert"}')
        process = subprocess.CompletedProcess(['fixture'], 1, '', 'failure')
        with patch.object(verifier.subprocess, 'run', return_value=process):
            result = self.run_fixture()
        self.assertFalse(result['success'])
        self.assertEqual(result['exit_code'], 1)
        self.assertEqual(result['output'], 'failed assert')
        self.assertEqual(result['stderr'], 'failure')
