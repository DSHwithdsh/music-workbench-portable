"""Offline tests. No Windows service, network, credential changes or private media."""

import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("src", "extensions/navidrome")]
import extension_host as host
import nd_deploy
import nd_engine
import nd_release as rel
import nd_service as svc
import nd_sync
import nd_trees
from nd_api import Access


def response(raw, url=rel.API + "/latest"):
    data = io.BytesIO(raw)
    data.geturl = lambda: url
    return data


class Releases(unittest.TestCase):
    def setUp(self):
        self.entry = rel.details("0.66.0", "c" * 64, 2**22)
        a = dict(
            name=self.entry["name"],
            size=self.entry["size"],
            browser_download_url=self.entry["url"],
            digest="sha256:" + self.entry["sha"],
            state="uploaded",
        )
        self.doc = dict(prerelease=False, draft=False, tag_name="v0.66.0", assets=[a])

    def release(self, doc, url=rel.API + "/latest", version=None):
        with patch("windows_update.urlopen", return_value=response(json.dumps(doc).encode(), url)):
            return rel.release(version)

    def test_verified_stable_and_pinned_offline(self):
        self.assertEqual(self.release(self.doc), self.entry)
        self.assertEqual(self.release(self.doc, rel.API + "/tags/v0.66.0", "0.66.0"), self.entry)
        with patch("windows_update.urlopen", side_effect=AssertionError("unexpected network")):
            self.assertEqual(rel.release(rel.BASE)["sha"], svc.MSI_SHA)

    def test_rejects_altered_assets(self):
        asset = self.doc["assets"][0]
        for delta in (
            dict(state="open"),
            dict(size=True),
            dict(digest=""),
            dict(digest="sha256:" + "0" * 63),
            dict(browser_download_url=self.entry["url"] + "?other=1"),
            dict(browser_download_url=self.entry["url"].replace("github.com", "example.invalid")),
            dict(name=self.entry["name"].replace("amd64", "arm64")),
        ):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.release(dict(self.doc, assets=[dict(asset, **delta)]))

    def test_release_source_tag_and_uniqueness(self):
        for delta in (
            dict(draft=True),
            dict(prerelease=True),
            dict(tag_name="v0.66.0-rc1"),
            dict(assets=[]),
            dict(tag_name="v00.66.0"),
            dict(assets=self.doc["assets"] * 2),
        ):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                self.release(dict(self.doc, **delta))
        with self.assertRaises(ValueError):
            self.release(self.doc, "https://example.invalid/api")
        with self.assertRaises(ValueError):
            self.release(self.doc, rel.API + "/tags/v0.66.1", "0.66.1")

    def test_cancel_truncate_corrupt_and_retry(self):
        raw = b"a" * 2**20
        good = dict(self.entry, sha=hashlib.sha256(raw).hexdigest(), size=len(raw))
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / good["name"]
            for data, cancel in (
                (raw, True),
                (raw[:-1], False),
                (raw + b"a", False),
                (b"x" * len(raw), False),
            ):
                with patch("windows_update.urlopen", return_value=response(data, good["url"])):
                    with self.assertRaises((ValueError, InterruptedError)):
                        rel.fetch(good, tmp, lambda: cancel, lambda p: None)
                self.assertFalse(file.exists())
            progress = []
            with patch("windows_update.urlopen", return_value=response(raw, good["url"])):
                self.assertEqual(rel.fetch(good, tmp, lambda: False, progress.append), file)
            self.assertEqual(progress[-1], 100)
            with self.assertRaises(FileExistsError):
                rel.fetch(good, tmp, lambda: False, progress.append)
            self.assertEqual(file.read_bytes(), raw)


class Operations(unittest.TestCase):
    def setUp(self):
        self.worker = nd_deploy.Deployment(threading.Event())
        self.owned = dict(owned=True, port=4533, version=rel.BASE, mode="existing")
        self.entry = rel.details("0.66.0", "c" * 64, 2**22)

    def test_never_check_or_modify_unmanaged_servers(self):
        with patch.object(rel, "release") as api, patch.object(nd_deploy, "elevate") as elevate:
            for mode in ("existing", "blocked", "busy"):
                with patch.object(svc, "probe", return_value=dict(self.owned, mode=mode, owned=False)):
                    for action in (
                        "check",
                        "install",
                        "upgrade",
                        "remove",
                        "restart",
                        "start",
                        "stop",
                        "lan",
                        "local",
                        "backup",
                    ):
                        with self.subTest(mode=mode, action=action), self.assertRaises(ValueError):
                            self.worker.run(action, music="C:/Music")
            api.assert_not_called()
            elevate.assert_not_called()

    def test_connection_startup_never_touches_service(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(svc, "probe") as probe,
            patch.object(rel, "release") as api,
        ):
            store = host.Store(Path(tmp))
            store.state.mkdir(parents=True)
            runner = nd_engine.Engine(store, None, threading.Event())
            try:
                runner.status()
                runner.step()
                probe.assert_not_called()
                api.assert_not_called()
            finally:
                runner.close()

    def test_offer_is_bound_and_has_expiry(self):
        with (
            patch.object(svc, "probe", return_value=self.owned),
            patch.object(rel, "release", return_value=self.entry),
            patch.object(rel, "fetch") as fetch,
            patch.object(nd_deploy, "elevate") as elevated,
        ):
            with self.assertRaises(ValueError):
                self.worker.run("upgrade", version=self.entry["version"])
            self.assertEqual(self.worker.run("check")["offer"], "0.66.0")
            with self.assertRaises(ValueError):
                self.worker.run("upgrade", version="99.0.0")
            with (
                patch.object(svc, "probe", return_value=dict(self.owned, version="0.65.1")),
                self.assertRaises(ValueError),
            ):
                self.worker.run("upgrade", version="0.66.0")
            with (
                patch("nd_deploy.time.monotonic", return_value=self.worker.offer[2] + 1),
                self.assertRaises(ValueError),
            ):
                self.worker.run("upgrade", version="0.66.0")
            with self.assertRaises(ValueError):
                self.worker.run("check", port=9999)
            self.assertNotIn("offer", self.worker.run("probe"))
            fetch.assert_not_called()
            elevated.assert_not_called()

    def test_denies_downgrade_and_incorrect_uac_commands(self):
        old = rel.release(rel.OLDER)
        with (
            patch.object(svc, "probe", return_value=self.owned),
            patch.object(rel, "release", return_value=old),
        ):
            self.assertNotIn("offer", self.worker.run("check"))
        with patch.object(svc, "apply") as apply:
            self.assertEqual(svc.elevated(["install", "4533", "x", "y", rel.OLDER]), 30)
            self.assertEqual(svc.elevated(["install", "4533"]), 30)
            self.assertEqual(svc.elevated(["powershell", "4533", "", "", rel.BASE]), 30)
            apply.assert_not_called()
        self.assertFalse(svc.local_installer(Path(r"\\example.invalid\share\a.msi")))
        self.assertFalse(svc.local_installer(Path("relative.msi")))

    def test_explicit_upgrade_verifies_before_authorization(self):
        after = dict(self.owned, version="0.66.0")
        with (
            patch.object(svc, "probe", side_effect=[self.owned, self.owned, after]),
            patch.object(rel, "release", return_value=self.entry),
            patch.object(rel, "fetch", return_value="verified-package"),
            patch.object(rel, "inspect_msi") as msi,
            patch.object(nd_deploy, "elevate") as elevate,
        ):
            self.worker.run("check")
            self.assertEqual(self.worker.run("upgrade", version="0.66.0")["version"], "0.66.0")
            msi.assert_called_once_with("verified-package", "0.66.0")
            elevate.assert_called_once_with("upgrade", 4533, "", "verified-package", "0.66.0")
            self.assertIsNone(self.worker.offer)


class FileSafety(unittest.TestCase):
    def test_only_allow_library_relative_paths(self):
        for item in (
            "",
            ".",
            "..",
            "x/../y",
            "a//b",
            "/x",
            "x:ads",
            "x/.mw-trash/a",
            "x\\y",
            "NUL.flac",
            "x. ",
        ):
            with self.subTest(item=item), self.assertRaises((ValueError, Access)):
                nd_trees.valid(item)
        self.assertEqual(
            nd_trees.valid("歌手 & 组合/原声/曲名 (Live).flac"), "歌手 & 组合/原声/曲名 (Live).flac"
        )

    def test_decision_rules(self):
        cases = (
            (None, None, None, "gone"),
            ("a", "a", "b", "equal"),
            ("a", "b", None, "conflict"),
            ("a", "b", "c", "conflict"),
            ("b", "a", "a", "local_changed"),
            ("a", "b", "a", "server_changed"),
            ("a", None, None, "new_local"),
            (None, "b", None, "new_server"),
            (None, "c", "c", "missing_local"),
            ("c", None, "c", "missing_server"),
            ("b", None, "c", "delete_conflict"),
        )
        for a, b, old, kind in cases:
            self.assertEqual(nd_sync.changes(a, b, old), kind)

    def test_hardlink_equal_names_and_stale_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            song = root / "test.flac"
            song.write_bytes(b"unmodified")
            link = root / "copy.flac"
            os.link(song, link)
            tree = nd_trees.Local(root, threading.Event())
            with self.assertRaises(Access):
                tree.digest("copy.flac")
            link.unlink()
            with self.assertRaises(ValueError):
                tree.expect("test.flac", "0" * 64)
            with self.assertRaises(ValueError):
                tree.move("test.flac", "test.flac")
            self.assertEqual(song.read_bytes(), b"unmodified")
            self.assertEqual(nd_trees.key("FÉ.flac"), nd_trees.key("fe\u0301.FLAC"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
