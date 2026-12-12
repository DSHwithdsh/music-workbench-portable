import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import hashlib

import windows_update as u
import update_dialog as ui


class UpdateTransaction(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.old = self.base / "工作台 & [旧]"
        self.new = self.base / "stage"
        self.stop = threading.Event()
        for root, v in ((self.old, "0.3.6"), (self.new, "0.3.7")):
            root.mkdir()
            (root / u.INFO).write_text(json.dumps(dict(version=v, platform="Windows x64")))
            (root / u.EXE).write_bytes(v.encode())
            (root / u.MANIFEST).write_text("".join(
                f"{u.digest(root / n)}  {n}\n" for n in (u.INFO, u.EXE)))
        self.name = "MusicWorkbench-0.3.7-Portable-Windows-x64.zip"

    def run_fetch(self, corrupt="", installed=False):
        tag = "v0.3.7+windows"
        if installed:
            (self.old / u.MARK).touch()
        name = self.name.replace("Portable-Windows-x64.zip", "Setup-x64.exe") if installed else self.name
        blobs = {name: b"download"}
        sha = hashlib.sha256(blobs[name]).hexdigest()
        blobs[name+".sha256"] = ((("0"*64 if corrupt == "sidecar" else sha) + "  " + name + "\n").encode())
        def asset(n, buf):
            return dict(name=n, size=len(buf), state="uploaded", digest="sha256:"+hashlib.sha256(buf).hexdigest(),
                        browser_download_url=u.feed.RELEASES+"/download/v0.3.7%2Bwindows/"+n)
        assets = [asset(k,v) for k,v in blobs.items()]
        assets.append(asset(self.name if installed else self.name.replace("Portable-Windows-x64.zip","Setup-x64.exe"), b"x"))
        if corrupt == "missing":
            assets.pop(1)
        if corrupt == "external":
            assets[1]["browser_download_url"] = "https://example.org/checksum"
        if corrupt == "digest":
            del assets[0]["digest"]
        if corrupt == "download":
            blobs[name] = b"altered!"
        if corrupt == "api":
            assets[0]["digest"] = "sha256:" + "0"*64
        entry = dict(tag_name=tag if corrupt != "mac" else "v0.3.7+macos", assets=assets,
                     draft=corrupt=="draft", prerelease=corrupt=="preview")
        def get(req, timeout):
            data = io.BytesIO(blobs[req.full_url.split("/")[-1]])
            data.geturl = lambda: req.full_url if corrupt != "redirect" else "https://example.org"
            return data
        with patch.object(u, "urlopen", get), tempfile.TemporaryDirectory(dir=self.base) as d:
            path, target = u.download(entry, self.old, Path(d), self.stop, lambda *_:None)
            self.assertEqual((path.name, target), (name, "0.3.7"))

    def test_source_digests_cancel_retry(self):
        with self.assertRaises(ValueError):
            u.ReleaseRedirect().redirect_request(None, None, 302, "", {}, "https://github.com.example.org")
        for problem in ("missing","sidecar","api","external","digest","download","mac","draft","preview","redirect"):
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                self.run_fetch(problem)
        self.stop.set()
        with self.assertRaises(InterruptedError):
            self.run_fetch()
        self.stop.clear()
        self.run_fetch()
        self.run_fetch(installed=True)

    def test_rollback_preserves_state_and_retries(self):
        items = ("settings.json","Music/local.wav","service-runtime/service.json","account-cred.json",u.CONFIG)
        for name in items:
            path = self.old/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b"keep")
        def fail(*_):
            raise RuntimeError("probe")
        with self.assertRaises(RuntimeError):
            u.apply(self.old,self.new,fail)
        self.assertEqual(u.version(self.old),"0.3.6")
        u.inventory(self.old,True)
        u.apply(self.old,self.new,lambda *_:None)
        self.assertEqual(u.version(self.old),"0.3.7")
        self.assertEqual(next(self.old.glob(".mw-previous-*/MusicWorkbench.exe")).read_bytes(),b"0.3.6")
        for name in items:
            self.assertEqual((self.old/name).read_bytes(),b"keep")

    def test_reject_changed_files_and_invalid_paths(self):
        (self.old/u.EXE).write_bytes(b"custom")
        with self.assertRaises(ValueError):
            u.apply(self.old,self.new,lambda *_:None)
        self.assertEqual((self.old/u.EXE).read_bytes(),b"custom")
        for name in ("../x", "C:/x", "a/b:stream", "x\\z", "aux", "Music/. /x"):
            with self.assertRaises(ValueError):
                u.safe_path(self.old,name)

    def test_preferences(self):
        from types import SimpleNamespace
        app = SimpleNamespace(activity_busy=lambda: True)
        self.assertTrue(ui.busy(app))
        app.activity_busy = lambda: False
        app.tag_panel = SimpleNamespace(busy=True)
        self.assertTrue(ui.busy(app))
        self.assertTrue(ui.automatic(self.old))
        ui.preference(self.old,"disable-check","1")
        self.assertFalse(ui.automatic(self.old))
        ui.preference(self.old,"skip","v0.3.7+windows")
        self.assertTrue(ui.skipped(self.old,"v0.3.7+windows"))
        self.assertFalse(ui.skipped(self.old,"v0.3.8+windows"))
        ui.preference(self.old,"disable-check","")
        self.assertTrue(ui.automatic(self.old))
