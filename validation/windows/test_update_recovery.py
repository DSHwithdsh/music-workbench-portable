"""Offline Windows updater fault injection. Use only disposable synthetic trees.

Run with python -B validation/windows/test_update_recovery.py -v on Windows.
The child exits only after its parent-owned fixture and active lock are verified.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import windows_update as u

BUSY = "source/busy.py"
EXTRA = "source/extra.py"
ADDED = "source/new.py"
REMOVED = "source/old.py"
DLL = "_internal/runtime.dll"
PRIVATE = ("settings.json", "Music/测试.flac", "account-cred.json", u.CONFIG,
           "service-runtime/service.json", "data/extensions/navidrome/automatic.json",
           "tools/amdl/account-cred.json")
POINTS = ("backup-start", "backup-manifest", "journal", u.EXE, DLL, "during-info", u.INFO, u.MANIFEST, "probe",
          "rollback", "retry-rollback", "before-commit")


def payload(root, version, installed):
    root.mkdir(parents=True)
    files = {u.INFO: json.dumps(dict(version=version, platform="Windows x64")).encode(),
             u.EXE: version.encode(), "source/common.py": b"unchanged",
             u.CONFIG: b"stock", "tools/amdl/account-cred.json": b"not a credential"}
    for n in (DLL, BUSY, EXTRA, REMOVED if version == "0.4.2" else ADDED):
        files[n] = (version + n).encode()
    if installed:
        files[u.MARK] = version.encode()
    for name, data in files.items():
        f = root / name
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_bytes(data)
    (root / u.MANIFEST).write_bytes("".join(
        f"{u.digest(root / n)}  {n}\r\n" for n in files).encode("utf-8-sig"))
    return u.inventory(root, True)


def interrupt(case, point):
    assert case.resolve() == Path.cwd().resolve() and case.name.startswith("mw-recovery-")
    assert (case / "fixture").read_bytes() == b"synthetic"
    root, stage = case / "工作台 & [旧]", case / "mw-upgrade-12345678/MusicWorkbench"
    assert point in POINTS and not root.is_junction() and not root.is_symlink()

    def stop():
        assert (root / ".mw-update.lock").exists()
        assert u._pending(root) is not None
        os._exit(73)

    replace, copy, unlink = Path.replace, u.shutil.copyfileobj, Path.unlink
    rollback = False

    def swap(file, dest):
        data = replace(file, dest)
        if dest == root / point or (rollback and dest == root / EXTRA):
            stop()
        return data

    def during(src, dest, *args, **kwargs):
        if ((point == "during-info" and Path(src.name) == stage / u.INFO)
                or (point == "backup-start" and Path(src.name) == root / u.EXE)
                or (point == "backup-manifest" and Path(src.name) == root / u.MANIFEST)):
            dest.write(src.read(6))
            dest.flush()
            stop()
        if point == "journal" and Path(src.name) == stage / u.EXE:
            stop()
        copy(src, dest, *args, **kwargs)

    def remove(file, *args, **kwargs):
        if point == "before-commit" and file.name == ".pending":
            stop()
        return unlink(file, *args, **kwargs)

    def fail(*_):
        nonlocal rollback
        if point == "probe":
            stop()
        if point == "before-commit":
            assert u.version(root) == "0.4.3"
            return
        if point == "rollback":
            rollback = True
            raise RuntimeError("probe failed")
        raise AssertionError("missed injection point " + point)

    with patch.object(Path, "replace", swap), patch.object(u.shutil, "copyfileobj", during), \
            patch.object(Path, "unlink", remove):
        if point == "retry-rollback":
            assert u._pending(root)
            rollback = True
        u.apply(root, stage, fail)
    raise AssertionError("child returned normally")


@unittest.skipUnless(os.name == "nt", "Requires Windows sharing and O_TEMPORARY")
class Recovery(unittest.TestCase):
    def fixture(self, installed=False):
        case = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="mw-recovery-"))).resolve()
        self.case = case
        (case / "fixture").write_bytes(b"synthetic")
        self.root, self.stage = case / "工作台 & [旧]", case / "mw-upgrade-12345678/MusicWorkbench"
        self.old = payload(self.root, "0.4.2", installed)
        self.new = payload(self.stage, "0.4.3", installed)
        for n in PRIVATE:
            f = self.root / n
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(("keep:" + n).encode())
        self.probes = []

    def check(self, old):
        expected, other = (self.old, self.new) if old else (self.new, self.old)
        self.assertEqual(u.inventory(self.root), expected)
        for n, sha in expected.values():
            self.assertEqual(u.digest(self.root / n), sha, n)
        for k in other.keys() - expected.keys():
            self.assertFalse((self.root / other[k][0]).exists(), k)
        self.preserved()

    def preserved(self):
        for n in PRIVATE:
            self.assertEqual((self.root / n).read_bytes(), ("keep:" + n).encode(), n)

    def probe(self, root, version):
        self.assertEqual((root, version), (self.root, "0.4.3"))
        self.check(False)
        self.probes.append(version)

    def retry(self):
        u.apply(self.root, self.stage, self.probe)
        self.check(False)
        self.assertEqual(self.probes, ["0.4.3"])
        self.assertIsNone(u._pending(self.root))
        self.assertFalse((self.root / ".mw-update.lock").exists())
        saved = list(self.root.glob(".mw-previous-*"))
        self.assertEqual([u.version(p) for p in saved], ["0.4.2"])
        self.assertFalse(list(self.root.glob(".mw-previous-*/.writing-*")))
        with self.assertRaisesRegex(ValueError, "版本"):
            u.apply(self.root, self.stage, self.probe)

    def crash(self, point):
        child = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                                "--interrupt", str(self.case), point], cwd=self.case,
                               capture_output=True, timeout=30)
        self.assertEqual(child.returncode, 73, child.stderr.decode("utf8", "replace"))
        self.assertFalse((self.root / ".mw-update.lock").exists())
        self.assertIsNotNone(u._pending(self.root))
        self.preserved()

    def test_process_exit_then_same_version_retry(self):
        for installed in (False, True):
            for point in POINTS:
                with self.subTest(installed=installed, point=point):
                    self.fixture(installed)
                    if point == "retry-rollback":
                        self.crash("probe")
                    self.crash(point)
                    if point in ("probe", u.MANIFEST, u.INFO, "before-commit"):
                        self.assertEqual(u.version(self.root), "0.4.3")
                    if point in ("backup-start", "backup-manifest", "journal"):
                        self.check(True)
                    if point == "during-info":
                        self.assertEqual(u.version(self.root), "0.4.2")
                    self.retry()

    def test_sharing_violation_before_write_and_failed_probe(self):
        self.fixture()
        with (self.root / BUSY).open("rb"), self.assertRaises(OSError) as caught:
            u.apply(self.root, self.stage, self.probe)
        self.assertIn(BUSY.split("/")[-1], str(caught.exception))
        self.check(True)
        with self.assertRaisesRegex(RuntimeError, "probe failed"):
            u.apply(self.root, self.stage, lambda *_: self.fail_probe())
        self.assertIsNone(u._pending(self.root))
        self.check(True)
        self.retry()

    @staticmethod
    def fail_probe():
        raise RuntimeError("probe failed")

    def test_actual_locked_rollback_no_restart_then_retry(self):
        import _winapi
        for installed in (False, True):
            with self.subTest(installed=installed), ExitStack() as held:
                self.fixture(installed)

                def locked(*_):
                    self.check(False)
                    held.enter_context((self.root / BUSY).open("rb"))
                    self.fail_probe()

                with patch.object(u.sys, "executable", str(self.stage / u.EXE)), \
                        patch.object(u.tempfile, "gettempdir", return_value=str(self.case)), \
                        patch.object(_winapi, "OpenProcess", return_value=1), \
                        patch.object(_winapi, "WaitForSingleObject", return_value=0), \
                        patch.object(_winapi, "CloseHandle"), patch.object(u, "probe", locked), \
                        patch.object(u.subprocess, "Popen") as start, \
                        patch("tkinter.messagebox.showerror") as error:
                    self.assertFalse(u.helper(0, self.root))
                    start.assert_not_called()
                    self.assertIn(BUSY, error.call_args.args[1])
                archive = u._pending(self.root)
                self.assertEqual(u.digest(archive / BUSY), self.old[BUSY][1])
                self.assertEqual(u.digest(self.root / BUSY), self.new[BUSY][1])
                for n in (DLL, EXTRA, REMOVED, u.INFO, u.MANIFEST):
                    self.assertEqual(u.digest(self.root / n), self.old[n.lower()][1])
                self.assertFalse((self.root / ADDED).exists())
                with self.assertRaisesRegex(u.RecoveryRequired, BUSY):
                    u.apply(self.root, self.stage, self.probe)
                self.assertEqual(u._pending(self.root), archive)
                self.assertEqual(self.probes, [])
                held.close()
                self.retry()

    def test_failed_helper_stage_reclaimed_only_after_exit(self):
        self.fixture()
        backup = self.root / ".mw-previous-1500000000000000000"
        backup.mkdir()
        (backup / "keep").write_bytes(b"rollback")
        self.enterContext(patch.object(u.tempfile, "gettempdir", return_value=str(self.case)))
        with subprocess.Popen([sys.executable, "-I", "-c", "pass"]) as child:
            child.wait(timeout=10)
        with patch.object(u.sys, "executable", str(self.stage / u.EXE)), \
                patch.object(u.os, "getpid", return_value=child.pid), \
                patch.object(u, "apply", side_effect=RuntimeError("failed")) as apply, \
                patch("tkinter.messagebox.showerror"), patch.object(u.subprocess, "Popen") as start:
            self.assertFalse(u.helper(child.pid, self.root))
            apply.assert_called_once()
            start.assert_not_called()
        registry = u._stage_registry()
        failed, = json.loads(registry.read_text(encoding="utf-8"))
        self.assertEqual((failed["path"], failed["pid"]), (str(self.stage.parent), child.pid))
        live = self.case / "mw-upgrade-abcdefgh/MusicWorkbench"
        payload(live, "0.4.3", False)
        u._track_stage(live, False)
        u.cleanup()
        self.assertFalse(self.stage.parent.exists())
        self.assertTrue((live / u.EXE).is_file())
        remaining, = json.loads(registry.read_text(encoding="utf-8"))
        self.assertEqual((remaining["path"], remaining["pid"]), (str(live.parent), os.getpid()))
        self.assertEqual((backup / "keep").read_bytes(), b"rollback")
        self.preserved()

    def test_recovery_helper_timeout_before_handoff_is_reclaimable(self):
        self.fixture()
        self.enterContext(patch.object(u.tempfile, "gettempdir", return_value=str(self.case)))
        stage = self.case / "mw-upgrade-recover1/MusicWorkbench"
        (stage / "_internal").mkdir(parents=True)
        (stage / u.EXE).write_bytes(b"helper")
        (stage / DLL).write_bytes(b"runtime")
        with patch.object(u.sys, "executable", str(stage / u.EXE)), \
                patch.object(u, "_wait_for_exit", side_effect=[False, True]), \
                patch("tkinter.messagebox.showerror"), patch.object(u.subprocess, "Popen") as start:
            self.assertFalse(u.helper(1234, self.root, recovery=True))
            start.assert_not_called()
            u.cleanup()
        self.assertFalse(stage.parent.exists())
        self.assertEqual(json.loads(u._stage_registry().read_text(encoding="utf-8")), [])
        self.assertTrue(self.stage.exists())

    def test_cleanup_rejects_foreign_paths_links_and_unlisted_data(self):
        import _winapi
        self.fixture()
        self.enterContext(patch.object(u.tempfile, "gettempdir", return_value=str(self.case)))
        self.enterContext(patch.object(u, "_wait_for_exit", return_value=True))
        u._track_stage(self.stage, False)
        backup = self.case / ".mw-previous-1500000000000000000"
        backup.mkdir()
        foreign = self.case / "mw-upgrade-abcdefgh"
        foreign.mkdir()
        link = self.case / "mw-upgrade-deadbeef"
        _winapi.CreateJunction(str(self.stage.parent), str(link))
        with u._stage_records() as records:
            records.extend(dict(records[0], path=str(path)) for path in (backup, foreign, link, self.root))
        config = self.stage / u.CONFIG
        config.write_bytes(b"private config")
        u.cleanup()
        self.assertEqual(config.read_bytes(), b"private config")
        config.write_bytes(b"stock")
        extra = self.stage / "Music"
        extra.mkdir()
        (extra / "song.wav").write_bytes(b"private")
        u.cleanup()
        self.assertEqual((extra / "song.wav").read_bytes(), b"private")
        self.assertTrue(backup.is_dir() and foreign.is_dir() and link.is_junction())
        self.preserved()
        (extra / "song.wav").unlink()
        extra.rmdir()
        _winapi.CreateJunction(str(self.root), str(extra))
        u.cleanup()
        self.assertTrue(extra.is_junction())
        self.preserved()

    def test_reopen_recovery_after_staging_folder_has_gone(self):
        self.fixture()
        self.crash("probe")
        self.stage.rename(self.case / "offline")
        with patch.object(u.sys, "executable", str(self.root / u.EXE)), \
                patch.object(u.tempfile, "tempdir", str(self.case)), \
                patch("tkinter.messagebox.askokcancel", side_effect=[False, True]), \
                patch("tkinter.messagebox.showerror") as error, patch.object(u.subprocess, "Popen") as start:
            self.assertTrue(u.recover_on_startup(self.root))
            start.assert_not_called()
            self.assertTrue(u.recover_on_startup(self.root))
            error.assert_not_called()
            exe, flag, pid, root = start.call_args.args[0]
            self.assertEqual((flag, pid, root), ("--recover-update", str(os.getpid()), self.root))
            self.assertEqual(u.digest(exe), self.new[u.EXE.lower()][1])
            self.assertEqual(u.digest(exe.parent / DLL), self.new[DLL][1])
            self.assertFalse((exe.parent / "tools").exists())
        with u._locked(self.root):
            self.assertTrue(u._recover_locked(self.root))
            self.assertFalse(u._recover_locked(self.root))
        self.check(True)

    def assert_startup_blocked(self):
        with patch.object(u.sys, "executable", str(self.root / u.EXE)), \
                patch("tkinter.messagebox.askokcancel") as confirm, \
                patch("tkinter.messagebox.showerror") as error, patch.object(u.subprocess, "Popen") as start:
            self.assertTrue(u.recover_on_startup(self.root))
            error.assert_called_once()
            confirm.assert_not_called()
            start.assert_not_called()

    def test_active_lock_prevents_recovery_or_second_writer(self):
        self.fixture()
        self.crash(u.INFO)
        marker = u._pending(self.root) / ".pending"
        original = marker.read_bytes()
        with u._locked(self.root):
            self.assert_startup_blocked()
            with self.assertRaisesRegex(RuntimeError, "已有更新"):
                u.apply(self.root, self.stage, self.probe)
            self.assertEqual(marker.read_bytes(), original)
            self.assertTrue((self.root / ".mw-update.lock").exists())
        self.retry()

    def test_ambiguous_or_truncated_history_never_runs_a_mixed_tree(self):
        self.fixture()
        self.crash(u.INFO)  # New version stamp, old manifest.
        archive = u._pending(self.root)
        marker = archive / ".pending"
        original = marker.read_bytes()
        other = self.root / ".mw-previous-1500000000000000000"
        other.mkdir()
        extra = other / ".pending"
        extra.write_bytes(original)
        self.assert_startup_blocked()
        with self.assertRaisesRegex(u.RecoveryRequired, "多份"):
            u.apply(self.root, self.stage, self.probe)
        self.assertEqual(extra.read_bytes(), original)
        extra.unlink()
        other.rmdir()
        marker.write_bytes(b"")
        self.assert_startup_blocked()
        with self.assertRaises(ValueError):
            u.apply(self.root, self.stage, self.probe)
        self.assertEqual(marker.read_bytes(), b"")
        self.assertEqual(u.version(self.root), "0.4.3")
        self.preserved()
        marker.write_bytes(original)
        self.retry()

    def test_partial_copy_cleanup_is_bound_to_the_validated_journal(self):
        self.fixture()
        self.crash("during-info")
        archive = u._pending(self.root)
        scratch, = archive.glob(".writing-*")
        self.assertEqual(scratch.read_bytes(), (self.stage / u.INFO).read_bytes()[:6])
        foreign = archive / ".writing-0123456789abcdef01234567"
        foreign.write_bytes(b"unrelated")
        with u._locked(self.root):
            self.assertTrue(u._recover_locked(self.root))
        self.check(True)
        self.assertFalse(scratch.exists())
        self.assertEqual(foreign.read_bytes(), b"unrelated")
        self.assertIsNone(u._pending(self.root))

    def test_successful_probe_cannot_hide_late_local_modification(self):
        self.fixture()

        def tamper(*_):
            (self.root / BUSY).write_bytes(b"local change during probe")

        with self.assertRaisesRegex(u.RecoveryRequired, BUSY):
            u.apply(self.root, self.stage, tamper)
        self.assertEqual((self.root / BUSY).read_bytes(), b"local change during probe")
        self.assertIsNotNone(u._pending(self.root))
        self.preserved()

    def test_modified_file_damaged_backup_or_journal_blocks_retry(self):
        for which in ("backup", "live", "record"):
            with self.subTest(which=which):
                self.fixture()
                self.crash("probe")
                backup = u._pending(self.root)
                file = {"backup": backup / BUSY, "live": self.root / BUSY, "record": backup / ".pending"}[which]
                original = file.read_bytes()
                file.write_bytes(b"foreign data")
                with self.assertRaises(u.RecoveryRequired):
                    u.apply(self.root, self.stage, self.probe)
                self.assertEqual(self.probes, [])
                self.assertEqual(u._pending(self.root), backup)
                self.assertEqual(file.read_bytes(), b"foreign data")
                self.preserved()
                file.write_bytes(original)
                self.retry()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--interrupt":
        interrupt(Path(sys.argv[2]), sys.argv[3])
    else:
        unittest.main()
