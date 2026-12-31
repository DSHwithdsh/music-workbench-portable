"""Offline tests. No Windows service, network, credential changes or private media."""

from contextlib import nullcontext
import hashlib
import sqlite3
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("src", "extensions/navidrome")]
import extension_host as host
import nd_deploy
import nd_engine
import nd_release as rel
import nd_remote
from music_core import TaskCanceled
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


class TransferSafety(unittest.TestCase):
    def setUp(self):
        self.engine = SimpleNamespace(stop=threading.Event(), cancel=threading.Event(), progress=Mock())
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.device = SimpleNamespace(db=self.db, key="qa", api=Mock(), profile={}, ffmpeg="unused")
        nd_sync.initialize(self.device)

    def test_source_edit_during_first_publish_requires_normal_compare(self):
        for updated in (b"second", b"other"):
            with self.subTest(updated=updated), tempfile.TemporaryDirectory() as temp:
                self.db.execute("DELETE FROM mw_baseline")
                sync = nd_sync.Synchronizer(self.engine)
                cfg = {"token": "qa"}
                local, server = Path(temp, "local"), Path(temp, "server")
                local.mkdir()
                server.mkdir()
                path = local / "song.lrc"
                path.write_bytes(b"first")
                stamp = path.stat().st_mtime_ns
                pair = [nd_trees.Local(folder, sync.stop) for folder in (local, server)]
                sync.trees = Mock(return_value=nullcontext(pair))
                sync.check_markers = Mock()
                item, = sync.compare(self.device, cfg)["rows"]
                move = pair[1].move

                def publish_then_edit(part, name):
                    move(part, name)
                    path.write_bytes(updated)
                    os.utime(path, ns=(stamp, stamp))

                with patch.object(pair[1], "move", side_effect=publish_then_edit):
                    sync.publish(self.device, cfg, pair, item, "push", set())
                self.assertEqual((server / path.name).read_bytes(), b"first")
                self.assertEqual(self.db.execute("SELECT lsize, ltime FROM mw_baseline").fetchone(), (None, None))
                row, = sync.compare(self.device, cfg)["rows"]
                self.assertEqual(row["kind"], "local_changed")
                self.assertEqual(row["hashes"][0], hashlib.sha256(updated).hexdigest())

    def test_upload_uses_cancellable_hash_and_checks_receipt(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(nd_sync, "get_setting", return_value={"id": "qa"}), \
                patch.object(nd_remote, "verify_audio") as verify, patch.object(nd_remote, "request") as send:
            source = Path(temp).resolve() / "合成.flac"
            source.write_bytes(b"synthetic bytes")
            sha = hashlib.sha256(source.read_bytes()).hexdigest()
            send.return_value = {"sha256": sha, "bytes": source.stat().st_size}
            remote = nd_remote.Assistant(self.engine)
            def upload():
                return remote.handle(self.device, "upload", file=str(source), relative="曲库/" + source.name)
            self.assertEqual(upload()["sha256"], sha)
            self.assertEqual(send.call_args.kwargs["upload"], (source, "曲库/" + source.name, sha))
            self.assertIs(verify.call_args.args[-1], send.call_args.kwargs["stop"])
            self.device.api.scan.assert_called_once()
            send.return_value = {"sha256": "0" * 64, "bytes": source.stat().st_size}
            with self.assertRaisesRegex(Access, "摘要"):
                upload()
            self.device.api.scan.assert_called_once()
            send.reset_mock()
            verify.side_effect = lambda *_: self.engine.cancel.set()
            with self.assertRaises((TaskCanceled, InterruptedError)):
                upload()
            send.assert_not_called()

    def prepare(self, size, missing, side=0, recognized=0):
        sync = nd_sync.Synchronizer(self.engine)
        base = {f"t{i}.flac": f"sha{i}" for i in range(size)}
        self.db.execute("DELETE FROM mw_baseline")
        sync.save(self.device, [(p, sha, 1, 2, 3, 4) for p, sha in base.items()])
        names = [set(base), set(base)]
        names[side].difference_update(f"t{i}.flac" for i in range(missing))
        rows = [dict(kind="new_local", path="incoming.flac")]
        for i in range(recognized):
            names[side].add(f"r{i}.flac")
            rows.append(dict(kind="rename_server" if side else "rename_local", path=f"t{i}.flac",
                             renamed=f"r{i}.flac", base=f"sha{i}"))
        pair = (Mock(), Mock())
        for tree, files in zip(pair, names):
            tree.files.return_value = [(name, 1, 2) for name in files]
        sync.validated = Mock(return_value=dict(blocked=False, rows=rows,
                              equal=[("fresh.flac", "sha", 1, 2, 3, 4)], absent=["t0.flac"]))
        sync.trees = Mock(return_value=nullcontext(pair))
        sync.publish, sync.scan, sync.recycle, sync.check_markers = Mock(), Mock(), Mock(), Mock()
        return sync, pair

    def blocked(self, sync, action, error=Access):
        before = self.db.total_changes
        with self.assertRaises(error):
            sync.commit(self.device, {}, "qa", action, [0])
        self.assertEqual(before, self.db.total_changes)
        for mock in (sync.publish, sync.scan, sync.recycle):
            mock.assert_not_called()

    def test_all_actions_check_both_trees_before_baseline_or_publish(self):
        for side in (0, 1):
            for action in ("safe", "push", "pull", "fill_local", "fill_server", "trash", "rename"):
                for size, missing in ((500, 21), (100, 11)):
                    with self.subTest(side=side, action=action, size=size):
                        sync, _ = self.prepare(size, missing, side)
                        self.blocked(sync, action)
        for size, missing in ((200, 20), (100, 10)):
            sync, _ = self.prepare(size, missing)
            sync.commit(self.device, {}, "qa", "safe", [])
            sync.publish.assert_called_once()

    def test_only_previously_recognized_unchanged_renames_are_exempt(self):
        for side in (0, 1):
            sync, pair = self.prepare(200, 21, side, 21)
            sync.commit(self.device, {}, "qa", "safe", [])
            self.assertEqual(pair[side].expect.call_count, 21)
            sync.publish.assert_called_once()
            sync, pair = self.prepare(200, 21, side, 21)
            pair[side].expect.side_effect = nd_sync.Conflict("changed")
            self.blocked(sync, "safe", nd_sync.Conflict)
            sync, pair = self.prepare(200, 21, side)
            pair[side].files.return_value.extend((f"r{i}.flac", 1, 2) for i in range(21))
            self.blocked(sync, "safe")

    def test_lost_marker_and_cancellation_do_not_advance_baseline(self):
        for size in (0, 200):
            sync, _ = self.prepare(size, 0)
            sync.check_markers.side_effect = Access("marker")
            self.blocked(sync, "safe")
        sync, _ = self.prepare(200, 0)
        self.engine.cancel.set()
        self.blocked(sync, "safe", InterruptedError)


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
