import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from evidence.verify_desktop_report import PAGES, STRIP_PAGES, validate


class DesktopReportTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sha = 'a' * 64
        for name, text in (('zip-sha256.txt', self.sha), ('gui-smoke.exit-code.txt', '0'),
                           ('macos-version.txt', 'ProductName:\tmacOS\nProductVersion:\t26.1\nBuildVersion:\tfixture\n')):
            (self.root / name).write_text(text, encoding='utf-8')
        self.strip = {
            page: {'strip_width': 300, 'controls': {'stop': [0, 100], 'view': [100, 100], 'progress': [200, 100]}}
            for page in STRIP_PAGES
        }
        self.strip.update(window_points=[320, 480], determinate=dict(maximum=8, value=3, stop_disabled=True))
        self.native = dict(status='passed', material='NSGlassEffectView', service_operations=0,
                           compact_task_strip=self.strip,
                           task_tables={'downloads': {'progress_sort_delegate': True}})
        self.native['task_screenshots'] = {}
        for mode in ('light', 'dark'):
            name = f'queue-{mode}.png'
            data = b'\x89PNG\r\n\x1a\n' + mode.encode('ascii')
            (self.root / name).write_bytes(data)
            self.native['task_screenshots'][mode] = dict(file=name, sha256=hashlib.sha256(data).hexdigest())
        self.report = dict(callback_errors=[], pages=sorted(PAGES), download_environment_dialog='passed',
                           normal_quit=dict(route='WM_DELETE_WINDOW', window_destroyed=True), native_glass=self.native)

    def check(self, **options):
        (self.root / 'gui-smoke.json').write_text(json.dumps(self.report), encoding='utf-8')
        validate(self.root, self.sha, **options)

    def test_glass_and_fallback_require_matching_material(self):
        self.check()
        self.native.update(status='fallback', material=None)
        with self.assertRaisesRegex(ValueError, 'macOS 26.1 does not match'):
            self.check(fallback=True)
        (self.root / 'macos-version.txt').write_text('ProductVersion:\t15.7.2\n', encoding='utf-8')
        self.check(fallback=True)
        self.native.update(status='passed', material='NSGlassEffectView')
        with self.assertRaisesRegex(ValueError, 'Expected a fallback-material run'):
            self.check(fallback=True)

    def test_rejects_invalid_or_ambiguous_macos_version(self):
        for value in ('synthetic macOS', 'ProductVersion: 15.7\nProductVersion: 26.1\n'):
            with self.subTest(value=value):
                (self.root / 'macos-version.txt').write_text(value, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'Expected one macOS ProductVersion'):
                    self.check()

    def test_rejects_changed_screenshot(self):
        (self.root / 'queue-dark.png').write_bytes(b'\x89PNG\r\n\x1a\nchanged')
        with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
            self.check()

    def test_rejects_nonlocal_screenshot_name(self):
        self.native['task_screenshots']['light']['file'] = '../fixture.png'
        with self.assertRaisesRegex(ValueError, 'Invalid or duplicate'):
            self.check()

    def test_detects_clipped_control(self):
        self.strip['settings']['controls']['progress'] = [200, 101]
        with self.assertRaisesRegex(ValueError, 'settings/progress outside'):
            self.check()

    def test_rejects_nonzero_exit_even_with_complete_report(self):
        (self.root / 'gui-smoke.exit-code.txt').write_text('1')
        with self.assertRaisesRegex(ValueError, 'exit status'):
            self.check()

    def test_rejects_callback_error_even_with_complete_report(self):
        self.report['callback_errors'] = ['fixture error']
        with self.assertRaisesRegex(ValueError, 'callback errors'):
            self.check()
