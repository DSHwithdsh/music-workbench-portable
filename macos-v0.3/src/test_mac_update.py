import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import app_updater
import mac_update as update


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.body = b"fixture" * 50000
        self.sha = hashlib.sha256(self.body).hexdigest()
        self.name = "MusicWorkbench-0.4.1-arm64.dmg"
        self.side = (self.sha + "  " + self.name + "\n").encode()
        def asset(name, data):
            return dict(name=name, state="uploaded", size=len(data),
                        digest="sha256:" + hashlib.sha256(data).hexdigest(),
                        browser_download_url=app_updater.RELEASES + "/download/v0.4.1%2Bmacos/" + name)
        self.entry = dict(tag_name="v0.4.1+macos", assets=[asset(self.name, self.body),
                                                        asset(self.name + ".sha256", self.side)])
        self.pkg = update.package(self.entry, "0.4.0")

    def test_success(self):
        calls = []
        with patch.object(update, "fetch", side_effect=[BytesIO(self.side), BytesIO(self.body)]):
            path = update.download(self.pkg, self.root, Event(), lambda n, size: calls.append((n, size)))
        self.assertEqual(self.pkg.version, "0.4.1")
        self.assertEqual(path.read_bytes(), self.body)
        self.assertEqual(calls[-1], (len(self.body), len(self.body)))

    def test_missing_or_wrong_metadata(self):
        for mod in [dict(digest=None), dict(digest="sha256:abcd"), dict(size=0),
                    dict(browser_download_url="https://example.org/a"), dict(state="new")]:
            assets = [dict(self.entry["assets"][0], **mod), self.entry["assets"][1]]
            with self.assertRaises(ValueError):
                update.package(dict(self.entry, assets=assets), "0.4.0")
        for version in ("0.4.1", "0.4.2"):
            with self.assertRaises(ValueError):
                update.package(self.entry, version)

    def test_bad_sidecar_or_body(self):
        for i, (side, data) in enumerate([(self.side.replace(b"dmg", b"zip"), self.body),
                                         (b"0" * 64 + self.side[64:], self.body),
                                         (self.side, self.body[:-1]), (self.side, self.body + b"!"),
                                         (self.side, b"?" + self.body[1:])]):
            folder = self.root / str(i)
            folder.mkdir()
            with patch.object(update, "fetch", side_effect=[BytesIO(side), BytesIO(data)]), self.assertRaises(ValueError):
                update.download(self.pkg, folder, Event(), lambda *_: None)

    def test_cancel(self):
        stop = Event()
        with patch.object(update, "fetch", side_effect=[BytesIO(self.side), BytesIO(self.body)]), self.assertRaises(update.Cancelled):
            update.download(self.pkg, self.root, stop, lambda *_: stop.set())

    def test_redirects(self):
        for url in ("http://github.com/x", "https://github.com.evil.invalid/x", "https://github.com@evil.invalid/y"):
            with self.assertRaises(ValueError):
                update.AssetRedirect().redirect_request(None, None, 302, "", {}, url)

    def test_snooze_and_skip(self):
        from mac_update_ui import reminder
        tag = self.entry["tag_name"]
        with patch("mac_update_ui.time.time", return_value=100):
            self.assertTrue(reminder(self.root, tag))
            self.assertFalse(reminder(self.root, tag, 86400))
        with patch("mac_update_ui.time.time", return_value=86501):
            self.assertTrue(reminder(self.root, tag))
            self.assertFalse(reminder(self.root, tag, 0))
            self.assertTrue(reminder(self.root, "v0.4.2+macos"))
