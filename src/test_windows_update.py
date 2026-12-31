import io
import json
import os
from pathlib import Path
import shutil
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
        self.old = self.stage("0.3.6", "工作台 & [旧]")
        self.new = self.stage("0.3.7", "stage")
        self.stop = threading.Event()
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
        other = self.name if installed else self.name.replace("Portable-Windows-x64.zip", "Setup-x64.exe")
        assets.extend([asset(other, b"x"), asset(other + ".sha256", b"checksum")])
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

    def stage(self, v, folder=None):
        path = self.base / (folder or v)
        path.mkdir()
        (path/u.INFO).write_text(json.dumps(dict(version=v, platform="Windows x64")))
        (path/u.EXE).write_bytes(v.encode())
        (path/u.MANIFEST).write_text("".join(
            f"{u.digest(path/n)}  {n}\n" for n in (u.INFO, u.EXE)))
        return path

    def archives(self):
        return sorted(self.old.glob(".mw-previous-*"))

    def test_legacy_backup_does_not_block_or_disappear_before_probe(self):
        u.apply(self.old, self.new, lambda *_: None)
        stale = self.old / ".mw-update-backup"
        self.archives()[0].rename(stale)
        stage = self.stage("0.3.8")
        def fail(*_):
            self.assertEqual(u.version(stale), "0.3.6")
            raise RuntimeError("probe")
        with self.assertRaisesRegex(RuntimeError, "probe"):
            u.apply(self.old, stage, fail)
        self.assertEqual(u.version(self.old), "0.3.7")
        self.assertEqual(u.version(stale), "0.3.6")
        self.assertEqual(self.archives(), [])
        u.apply(self.old, stage, lambda *_: self.assertTrue(stale.exists()))
        self.assertFalse(stale.exists())
        self.assertEqual([u.version(p) for p in self.archives()], ["0.3.7"])
        self.assertEqual(u.version(self.old), "0.3.8")

    def test_prune_multiple_generations_with_different_file_sets(self):
        def add(root, name, data):
            file = root / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(data)
            with (root/u.MANIFEST).open("a") as f:
                f.write(f"{u.digest(file)}  {name}\n")
        add(self.old, "source/legacy.py", b"removed")
        add(self.old, "source/shared.py", b"unchanged")
        add(self.new, "source/shared.py", b"unchanged")
        add(self.new, "source/added.py", b"new")
        u.apply(self.old, self.new, lambda *_: None)
        first = self.archives()[0]
        self.assertFalse((first/"source/shared.py").exists())
        self.assertTrue((first/"source/legacy.py").exists())
        # Simulate an older helper that retained every archive.
        saved = self.base / "saved"
        first.rename(saved)
        u.apply(self.old, self.stage("0.3.8"), lambda *_: None)
        saved.rename(first)
        self.assertEqual(len(self.archives()), 2)
        u.apply(self.old, self.stage("0.3.10"), lambda *_: None)
        self.assertEqual([u.version(p) for p in self.archives()], ["0.3.8"])
        self.assertEqual(u.version(self.old), "0.3.10")

    def test_unknown_or_incomplete_files_never_deleted(self):
        u.apply(self.old, self.new, lambda *_: None)
        previous = self.archives()[0]
        legacy = self.old / ".mw-update-backup"
        shutil.copytree(previous, legacy)
        (legacy/u.EXE).unlink()
        (previous/"my-music.flac").write_bytes(b"personal")
        manual = self.old / ".mw-previous-manual"
        shutil.copytree(previous, manual)
        (manual/"my-music.flac").unlink()
        broken = self.old / ".mw-previous-1700000000000000001"
        shutil.copytree(manual, broken)
        (broken/u.EXE).write_bytes(b"custom")
        partial = self.old / ".mw-previous-1700000000000000002"
        shutil.copytree(manual, partial)
        (partial/u.INFO).write_text("not json")
        u.apply(self.old, self.stage("0.3.8"), lambda *_: None)
        self.assertTrue((legacy/u.MANIFEST).is_file())
        self.assertEqual((previous/"my-music.flac").read_bytes(), b"personal")
        self.assertTrue((manual/u.EXE).is_file())
        self.assertEqual((broken/u.EXE).read_bytes(), b"custom")
        self.assertEqual((partial/u.INFO).read_text(), "not json")
        self.assertEqual(u.version(self.old), "0.3.8")

    @unittest.skipUnless(os.name == "nt", "Windows sharing violation")
    def test_obsolete_backup_locked_is_not_an_update_failure(self):
        path = self.old/"source/locked.py"
        path.parent.mkdir()
        path.write_bytes(b"in use")
        with (self.old/u.MANIFEST).open("a") as f:
            f.write(f"{u.digest(path)}  source/locked.py\n")
        u.apply(self.old, self.new, lambda *_: None)
        previous = self.archives()[0]
        with (previous/"source/locked.py").open("rb"):
            u.apply(self.old, self.stage("0.3.8"), lambda *_: None)
        self.assertEqual(u.version(self.old), "0.3.8")
        u.inventory(previous, True)
        u.apply(self.old, self.stage("0.3.9"), lambda *_: None)
        self.assertEqual([u.version(p) for p in self.archives()], ["0.3.8"])

    def test_only_one_transaction_can_write_to_the_same_root(self):
        later = self.stage("0.3.8")
        def racing(*_):
            with self.assertRaisesRegex(RuntimeError, "更新"):
                u.apply(self.old, later, lambda *_: None)
        u.apply(self.old, self.new, racing)
        self.assertEqual(u.version(self.old), "0.3.7")
        u.apply(self.old, later, lambda *_: None)
        self.assertEqual(u.version(self.old), "0.3.8")

    def test_unfinished_archive_or_link_is_not_owned(self):
        u.apply(self.old, self.new, lambda *_: None)
        previous = self.archives()[0]
        linked = self.old / ".mw-update-backup"
        shutil.copytree(previous, linked)
        (previous/".pending").touch()
        real_check = Path.is_junction
        with patch.object(Path, "is_junction", lambda p: p == linked or real_check(p)):
            u.apply(self.old, self.stage("0.3.8"), lambda *_: None)
        self.assertEqual(u.version(previous), "0.3.6")
        self.assertEqual(u.version(linked), "0.3.6")
        self.assertTrue((previous/".pending").exists())
        self.assertIn("保留备份", (self.old/".mw-update.log").read_text(encoding="utf-8"))

    def test_rollback_never_removes_an_unexpected_file(self):
        def fail(*_):
            (self.archives()[0]/"foreign.txt").write_bytes(b"personal")
            raise RuntimeError("probe")
        with self.assertRaisesRegex(RuntimeError, "probe"):
            u.apply(self.old, self.new, fail)
        self.assertEqual((self.archives()[0]/"foreign.txt").read_bytes(), b"personal")
        self.assertEqual(u.version(self.old), "0.3.6")
        u.inventory(self.old, True)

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
