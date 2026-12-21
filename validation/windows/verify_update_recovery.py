"""Exercise packaged Windows update interruption and retry on fresh copies only.

Run in an interactive Windows desktop. Supply pristine 0.4.2 and candidate
0.4.3 build folders, never a live installation. The test terminates only its
own disposable helper, never a process looked up by name.
"""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from verify_update_handoff import close_restarted_test_app, isolated
from normal_launch import visible_windows
from extension_host import _job
import windows_update as u


def respond(proc, title, button, seconds=45):
    """Press OK or Cancel on an exact dialog belonging to our subprocess."""
    user = ctypes.windll.user32
    user.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    user.GetDlgItem.restype = wintypes.HWND
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        wins = visible_windows(proc.pid)
        assert not any("标签与歌词" in s for s in wins), wins
        assert proc.poll() is None, (proc.returncode, wins, title)
        if title in wins:
            hwnd = wins[title]
            time.sleep(0.3)
            assert visible_windows(proc.pid).get(title) == hwnd
            control = user.GetDlgItem(hwnd, button)
            if control:
                assert user.PostMessageW(control, 0x00F5, 0, 0)  # BM_CLICK
            else:
                # Tk can display a one-button notification without an IDOK.
                assert title == "更新失败" and button == 1
                assert user.PostMessageW(hwnd, 0x10, 0, 0)  # WM_CLOSE
            return
        time.sleep(0.08)
    raise TimeoutError(title)


@contextmanager
def process(work, exe, *args):
    assert exe.resolve().is_relative_to(work) and work.name.startswith("recovery-test-")
    with subprocess.Popen([str(exe), *map(str, args)], cwd=exe.parent, env=u.child_env()) as proc:
        try:
            release = _job(proc)
        except BaseException:
            if proc.poll() is None:
                proc.terminate()
            raise
        try:
            yield proc
        finally:
            release()


def open_replaced(proc, path, original):
    """Acquire the new file, not the old one or a transient Win32 rename handle."""
    end = time.monotonic() + 45
    retries = 0
    while proc.poll() is None and time.monotonic() < end:
        try:
            inode = path.stat().st_ino
            if inode and inode != original:
                stream = path.open("rb")
                try:
                    if os.fstat(stream.fileno()).st_ino == inode:
                        if retries:
                            print(f"{path.name}: {retries} transient file access retries before injection", flush=True)
                        return stream
                except BaseException:
                    stream.close()
                    raise
                stream.close()
        except (FileNotFoundError, PermissionError):
            # The new name can be visible before MoveFileEx releases its handle.
            retries += 1
        time.sleep(0.001)
    raise AssertionError((path.name, retries, proc.returncode, visible_windows(proc.pid)))


def guard(work, root, accept):
    with process(work, root / u.EXE) as proc:
        respond(proc, "恢复未完成的更新", 1 if accept else 2)
        assert proc.wait(90) == 0
        if not accept:
            assert u._pending(root) is not None
            return
        end = time.monotonic() + 90
        while time.monotonic() < end and u._pending(root):
            time.sleep(0.2)
        assert u._pending(root) is None, "Recovery did not finish"
        assert u.version(root) == "0.4.2"
        close_restarted_test_app(root / u.EXE, "0.4.2")


def exercise(work, kind, point, old, new):
    oldfiles, newfiles = u.inventory(old, True), u.inventory(new, True)
    root = work / "更新测试 [文件占用] & 恢复"
    stage = work / "mw-upgrade-fault123/MusicWorkbench"
    shutil.copytree(old, root)
    shutil.copytree(new, stage)
    flags = root / ".release-notices"
    flags.mkdir()
    for key in ("disabled", "disable-check"):
        (flags / key).touch()
    data = {
        "settings.json": b'{"auto_open_service_on_startup":false,"remember_service_credentials":false}',
        "data/extensions/navidrome/automatic.json": b"{}",
        "Music/sentinel.flac": b"fixture",
        "service-runtime/qa-session.txt": b"synthetic",
        "account-cred.json": b"{}",
    }
    for name, content in data.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(content)

    def verify(expected, other):
        assert u.inventory(root, True) == expected
        assert all(not (root / other[key][0]).exists() for key in other.keys() - expected.keys())
        assert all((root / k).read_bytes() == v for k, v in data.items())
        assert u._pending(root) is None and not (root / ".mw-update.lock").exists()

    def helper():
        # PID 0 models a parent that has already exited.
        return process(work, stage / u.EXE, "--apply-update", 0, root)

    out = {"type": kind, "fault": point}
    exe, metadata = root / u.EXE, root / u.INFO
    if point == "R6":
        # Refuse the version change, then also hold the NEW launcher during rollback.
        original = exe.stat().st_ino
        with metadata.open("rb"), helper() as proc:
            with open_replaced(proc, exe, original):
                assert u.digest(exe) == newfiles[u.EXE.lower()][1]
                respond(proc, "更新失败", 1)
                assert proc.wait(15) == 1
                assert u.version(root) == "0.4.2" and u._pending(root)
                assert u.digest(exe) == newfiles[u.EXE.lower()][1]
                out.update(locked_after_swap=True, blocked_restart=True, failed_exit=1)
        guard(work, root, False)
        guard(work, root, True)
        verify(oldfiles, newfiles)
        out.update(cancel_preserved=True, gui_recovered_verified_old=True)
    else:
        original = metadata.stat().st_ino
        with helper() as proc:
            with open_replaced(proc, metadata, original):
                proc.terminate()
            assert proc.wait(15) != 0
        assert u.version(root) == "0.4.3" and u._pending(root)
        assert not (root / ".mw-update.lock").exists()
        out.update(killed_after_info=True, lock_released=True)
    with helper() as proc:
        assert proc.wait(timeout=90) == 0
        close_restarted_test_app(root / u.EXE, "0.4.3")
    verify(newfiles, oldfiles)
    backup, = root.glob(".mw-previous-*")
    assert u.version(backup) == "0.4.2"
    u._backup_files(backup, oldfiles, newfiles)
    out.update(actual_helper_retry=True, verified_new="0.4.3", preserved=list(data))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for opt in ("old-portable", "old-installer", "new-portable", "new-installer", "output"):
        parser.add_argument("--" + opt, type=Path, required=True)
    args = parser.parse_args()
    if os.name != "nt" or not __debug__:
        parser.error("Use Windows with assertions enabled")
    dest = args.output.resolve()
    variants = {}
    for kind in ("portable", "installer"):
        old = getattr(args, "old_" + kind).resolve()
        new = getattr(args, "new_" + kind).resolve()
        for folder, version in ((old, "0.4.2"), (new, "0.4.3")):
            if (u.version(folder) != version or u.installed(folder) != (kind == "installer")
                    or dest.is_relative_to(folder)):
                parser.error("Unexpected package, version or output inside an input tree")
            for f in ("settings.json", "Music", "data", "logs", "diagnostics",
                      ".release-notices", "account-cred.json", "service-runtime"):
                if (folder / f).exists():
                    parser.error("Use only pristine build outputs")
        variants[kind] = old, new
    dest.mkdir(parents=True, exist_ok=False)
    results = []
    for kind, builds in variants.items():
        for point in ("R6", "R11"):
            with tempfile.TemporaryDirectory(prefix="recovery-test-", dir=dest) as tmp, isolated(Path(tmp)):
                results.append(exercise(Path(tmp), kind, point, *builds))
            print(results[-1], flush=True)
    (dest / "recovery.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
