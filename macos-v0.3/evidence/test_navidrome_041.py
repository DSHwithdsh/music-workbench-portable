"""Offline tests. Mac deployment, release integrity and sync. No network or launchd changes."""

from contextlib import nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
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
import nd_sftp
import plistlib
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
        self.data = (self.entry["sha"] + "  " + self.entry["name"] + "\n").encode()
        manifest = "navidrome_checksums.txt"
        self.checks = dict(a, name=manifest, size=len(self.data),
                           browser_download_url=a["browser_download_url"].rsplit("/",1)[0]+"/"+manifest,
                           digest="sha256:" + hashlib.sha256(self.data).hexdigest())
        self.doc = dict(prerelease=False, draft=False, tag_name="v0.66.0", assets=[a, self.checks])

    def release(self, doc, url=rel.API + "/latest", version=None):
        with (patch("nd_release.urlopen", return_value=response(json.dumps(doc).encode(), url)),
              patch("mac_update.fetch", return_value=io.BytesIO(self.data))):
            return rel.release(version)

    def test_manifest_must_match_metadata_name_length_and_hash(self):
        for data in (self.data + b"x", b"0" * len(self.data), self.data[:-2]):
            with (patch("nd_release.urlopen", return_value=response(json.dumps(self.doc).encode())),
                  patch("mac_update.fetch", return_value=io.BytesIO(data)),
                  self.assertRaises(Access)):
                rel.release()
        for data in (self.data * 2, self.data.replace(b".tar.gz", b".tar.xz"), self.data.replace(b"c"*64,b"d"*64)):
            self.data = data
            self.checks.update(digest="sha256:" + hashlib.sha256(data).hexdigest(), size=len(data))
            with self.assertRaises(Access):
                self.release(self.doc)

    def test_verified_stable_and_pinned_offline(self):
        self.assertEqual(self.release(self.doc), self.entry)
        self.assertEqual(self.release(self.doc, rel.API + "/tags/v0.66.0", "0.66.0"), self.entry)
        with patch("nd_release.urlopen", side_effect=AssertionError("unexpected network")):
            self.assertEqual(rel.release(rel.BASE)["sha"], rel.PINS[rel.BASE][0])

    def test_rejects_altered_assets(self):
        asset = self.doc["assets"][0]
        for delta in (
            dict(state="open"),
            dict(size=True),
            dict(digest=""),
            dict(digest="sha256:" + "0" * 63),
            dict(browser_download_url=self.entry["url"] + "?other=1"),
            dict(browser_download_url=self.entry["url"].replace("github.com", "example.invalid")),
            dict(name=self.entry["name"].replace("arm64", "x86_64")),
        ):
            with self.subTest(delta=delta), self.assertRaises(Access):
                self.release(dict(self.doc, assets=[dict(asset, **delta), self.checks]))

    def test_release_source_tag_and_uniqueness(self):
        for delta in (
            dict(draft=True),
            dict(prerelease=True),
            dict(tag_name="v0.66.0-rc1"),
            dict(assets=[]),
            dict(tag_name="v00.66.0"),
            dict(assets=self.doc["assets"] * 2),
        ):
            with self.subTest(delta=delta), self.assertRaises(Access):
                self.release(dict(self.doc, **delta))
        with self.assertRaises(Access):
            self.release(self.doc, "https://example.invalid/api")
        with self.assertRaises(Access):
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
                with patch("mac_update.fetch", return_value=response(data, good["url"])):
                    with self.assertRaises((Access, InterruptedError)):
                        rel.fetch(good, tmp, lambda: cancel, lambda p: None)
                self.assertFalse(file.exists())
            progress = []
            with patch("mac_update.fetch", return_value=response(raw, good["url"])):
                self.assertEqual(rel.fetch(good, tmp, lambda: False, progress.append), file)
            self.assertEqual(progress[-1], 100)
            with self.assertRaises(FileExistsError):
                rel.fetch(good, tmp, lambda: False, progress.append)
            self.assertEqual(file.read_bytes(), raw)


class Operations(unittest.TestCase):
    def setUp(self):
        self.worker = nd_deploy.Deployment(threading.Event())
        self.owned = dict(owned=True, port=4533, version=rel.BASE, mode="existing", deployment="d"*32)
        self.entry = rel.details("0.66.0", "c" * 64, 2**22)

    def test_never_check_or_modify_unmanaged_servers(self):
        with patch.object(rel, "release") as api, patch.object(svc, "apply") as elevate:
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
                            self.worker.run(action, music="/Music", deployment=self.owned["deployment"])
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
            patch.object(svc, "apply") as elevated,
        ):
            with self.assertRaises(ValueError):
                self.worker.run("upgrade", deployment=self.owned["deployment"], version=self.entry["version"])
            self.assertEqual(self.worker.run("check", deployment=self.owned["deployment"])["offer"], "0.66.0")
            with self.assertRaises(ValueError):
                self.worker.run("upgrade", deployment=self.owned["deployment"], version="99.0.0")
            with (
                patch.object(svc, "probe", return_value=dict(self.owned, version="0.65.1")),
                self.assertRaises(ValueError),
            ):
                self.worker.run("upgrade", deployment=self.owned["deployment"], version="0.66.0")
            with (
                patch("nd_deploy.time.monotonic", return_value=self.worker.offer[2] + 1),
                self.assertRaises(ValueError),
            ):
                self.worker.run("upgrade", deployment=self.owned["deployment"], version="0.66.0")
            with self.assertRaises(ValueError):
                self.worker.run("check", port=9999)
            self.assertNotIn("offer", self.worker.run("probe"))
            fetch.assert_not_called()
            elevated.assert_not_called()

    def test_reject_changed_deployment(self):
        with (patch.object(svc, "probe", return_value=self.owned),
              patch.object(rel, "release", return_value=self.entry),
              patch.object(svc, "apply") as modify):
            self.worker.run("check", deployment=self.owned["deployment"])
            self.owned["deployment"] = "c"*32
            for ident in ("c"*32, "d"*32):
                with self.assertRaises(ValueError):
                    self.worker.run("upgrade", deployment=ident, version=self.entry["version"])
            modify.assert_not_called()

    def test_private_address_and_port(self):
        for value in ("0.0.0.0", "127.0.0.1", "192.0.2.99", "10.0.0.1:80", "172.32.1.1", "::", "", None):
            with self.assertRaises(ValueError):
                svc.private_address(value)
        for value in ("10.0.0.1", "192.168.12.3", "172.31.255.1"):
            self.assertEqual(svc.private_address(value), value)
        for value in (True, 80, 0, -1, "1024.0", "65536", " 4533", None):
            with self.assertRaises(ValueError):
                svc.valid_port(value)

    def test_failed_loopback_change_does_not_restart_private_listener(self):
        record = dict(self.owned, address="192.168.1.1")
        with (patch.object(svc, "exclusive", return_value=nullcontext()),
              patch.object(svc, "owned", return_value=record),
              patch.object(svc, "job", side_effect=[75, None]),
              patch.object(svc, "stop") as stop,
              patch.object(svc, "start") as start,
              patch.object(svc, "network", side_effect=OSError("no space")),
              patch.object(Path, "is_file", return_value=True)):
            with self.assertRaises(OSError):
                svc.apply("local", record["port"])
            stop.assert_called_once_with(record)
            start.assert_not_called()

    def test_external_volume_has_no_automatic_scanner(self):
        for music, automatic in (("/Volumes/Media/Music", False), ("/Users/test/Music", True)):
            raw = svc.plist(dict(music=music, port=4533, address=svc.LOCAL))
            config = plistlib.loads(raw)
            self.assertEqual(config["RunAtLoad"], automatic)
            self.assertIn("--address=127.0.0.1", config["ProgramArguments"])
            if not automatic:
                self.assertFalse(config["KeepAlive"])

    def test_sftp_trust_is_checked_again_on_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            identity = root/"专用密钥"
            hosts = root/"known hosts"
            identity.write_bytes(b"fixture")
            identity.chmod(0o600)
            hosts.write_bytes(b"test")
            config = nd_sftp.settings("example.invalid", 22, "tester", "/music", str(identity), str(hosts))
            command = nd_sftp.command(config)
            self.assertIn("-oStrictHostKeyChecking=yes", command)
            self.assertIn("-oBatchMode=yes", command)
            self.assertEqual(command[-1], "sftp")
            hosts.write_bytes(b"changed")
            with self.assertRaises(Access):
                nd_sftp.command(config)
            identity.chmod(0o644)
            with self.assertRaises(Access):
                nd_sftp.settings("example.invalid", 22, "tester", "/music", str(identity), str(hosts))


class KeychainTests(unittest.TestCase):
    def test_new_install_does_not_query_keychain(self):
        with tempfile.TemporaryDirectory() as folder:
            store = host.Store(folder)
            store.state.mkdir(parents=True)
            with patch.object(store.vault, "unlock_existing") as unlock:
                self.assertEqual(host.unlock_profiles(store, {}), "")
                unlock.assert_not_called()

    def test_locked_missing_and_denied_keep_old_data(self):
        from mac_vault import KeychainUnavailable
        with tempfile.TemporaryDirectory() as folder:
            store = host.Store(folder)
            store.state.mkdir(parents=True)
            directory = store.profile_dir("c"*32, create=True)
            path = directory/"connection.json"
            path.write_bytes(b"synthetic")
            for status, reason in ((-25308, "authorization"), (-128, "authorization"),
                                   (-25293, "authorization"), (-25300, "missing"), (1, "unavailable")):
                with patch.object(store.vault, "unlock_existing", side_effect=KeychainUnavailable(status)) as unlock:
                    self.assertEqual(host.unlock_profiles(store, {}), reason)
                    unlock.assert_called_once_with(interactive=False)
                self.assertEqual(path.read_bytes(), b"synthetic")
            with patch.object(store.vault, "unlock_existing") as unlock:
                self.assertEqual(host.unlock_profiles(store, {"args":{"authorize_keychain":True}}), "")
                unlock.assert_called_once_with(interactive=True)

    def test_background_archive_never_prompts_or_changes_a_blocked_destination(self):
        from mac_vault import KeychainUnavailable
        with tempfile.TemporaryDirectory() as folder:
            store = host.Store(folder)
            store.state.mkdir(parents=True)
            with patch.object(store, "active", return_value=True), \
                 patch.object(store.vault, "unlock_existing", side_effect=KeychainUnavailable(-25308)) as unlock, \
                 patch.object(store, "route") as route:
                self.assertIsNone(store.on_archive(folder))
                unlock.assert_not_called()
                store.auto.write_bytes(b"synthetic")
                with self.assertRaises(KeychainUnavailable):
                    store.on_archive(folder)
                unlock.assert_called_once_with(interactive=False)
                route.assert_not_called()
                self.assertEqual(store.auto.read_bytes(), b"synthetic")

    def test_read_existing_never_replaces_the_key_or_reprompts_on_write(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = host.Store(folder).vault
            with patch("mac_vault._key", return_value=os.urandom(32)) as lookup:
                vault.unlock_existing(interactive=True)
                vault.unlock_existing(interactive=False)
                data = vault.seal("c"*32, "test", {"ok":True})
                self.assertEqual(vault.open("c"*32, "test", data), {"ok":True})
                lookup.assert_called_once_with(vault.account, False)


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
                base = Path(temp).resolve()  # macOS exposes /private/var via /var.
                local, server = base / "local", base / "server"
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
