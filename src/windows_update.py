"""Windows update transaction. Only shipped program files participate."""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener
import zipfile

import app_updater as feed

EXE = "MusicWorkbench.exe"
MARK = ".music-workbench-installer"
INFO = "BUILD-INFO.json"
MANIFEST = "MANIFEST.sha256"
CONFIG = "tools/amdl/gui-downloader/_internal/src/core/config.yaml"
PRODUCT = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{536C28F7-AC48-4543-A0DE-918B0E87D7CB}_is1"


def trusted(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc in {
        "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}


class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted(newurl):
            raise ValueError("拒绝非 GitHub 更新地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def urlopen(request, timeout):
    return build_opener(ReleaseRedirect()).open(request, timeout=timeout)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def version(root):
    info = json.loads((root / INFO).read_text(encoding="utf-8"))
    if info["platform"] != "Windows x64":
        raise ValueError("平台不匹配")
    return info["version"]


def installed(root):
    return (root / MARK).is_file()


def check_cancel(stop):
    if stop.is_set():
        raise InterruptedError("更新已取消")


def download(entry, root, folder, stop, progress):
    selected = feed._windows_release(entry)
    if (not selected or not selected[1].endswith(("+windows", "-windows"))
            or entry.get("draft") is not False or entry.get("prerelease") is not False
            or selected[0] <= feed.parse_version(version(root))):
        raise ValueError("未找到适合当前版本的更新")
    tag = selected[1]
    target = re.fullmatch(r"v(\d+\.\d+\.\d+)[+-]windows", tag)[1]
    suffix = "Setup-x64.exe" if installed(root) else "Portable-Windows-x64.zip"
    name = f"MusicWorkbench-{target}-{suffix}"

    def fetch(filename, limit):
        # _windows_release already checked uniqueness and exact GitHub URLs for all four files.
        asset = next(a for a in entry["assets"] if isinstance(a, dict) and a.get("name") == filename)
        url = asset["browser_download_url"]
        size = asset.get("size")
        if asset.get("state") != "uploaded" or type(size) is not int or not 0 < size <= limit:
            raise ValueError("更新文件状态或大小无效")
        dest = folder / filename
        check_cancel(stop)
        with urlopen(Request(url, headers={"User-Agent": "MusicWorkbench"}), timeout=20) as src, dest.open("xb") as out:
            if not trusted(src.geturl()):
                raise ValueError("更新连接不安全")
            while True:
                check_cancel(stop)
                data = src.read(min(512 * 1024, size + 1 - out.tell()))
                if not data:
                    break
                out.write(data)
                if out.tell() > size:
                    raise ValueError("下载超出预计大小")
                if filename == name:
                    progress("正在下载", out.tell(), size)
            if out.tell() != size:
                raise ValueError("下载不完整")
        if asset.get("digest") != "sha256:" + digest(dest):
            raise ValueError("GitHub SHA-256 不一致")
        return dest

    raw = fetch(name + ".sha256", 4096).read_bytes()
    checksum = raw.decode("utf-8-sig").split()
    package = fetch(name, 1024**3)
    verify_package(package, name, checksum)
    return package, target


def verify_package(package, name, checksum):
    """Additional release verification policies belong here, before any extraction."""
    if checksum != [digest(package), name]:
        raise ValueError("安装文件 SHA-256 不一致")


def safe_path(root, name):
    parts = name.split("/")
    if any(part in ("", ".", "..") or "\\" in part or ":" in part or
           part.endswith((" ", ".")) or os.path.isreserved(part) for part in parts):
        raise ValueError("非法更新路径")
    path = root
    for part in parts:
        path /= part
        if path.is_symlink() or path.is_junction():
            raise ValueError("更新路径包含链接")
    return path


def _manifest(root, raw, verify=False):
    entries = {}
    for line in raw.decode("utf-8-sig").splitlines():
        sha, name = line.split("  ", 1)
        path = safe_path(root, name)
        key = name.casefold()
        allowed = (key.split("/")[0] in {"_internal", "service", "service-tools", "tools", "licenses", "source"}
                   or name in {EXE, INFO, MARK, "app.ico", "更新日志.md", "使用说明.md",
                               "启动独立解密服务.cmd", "一键准备解密服务.cmd"})
        if not allowed or key in entries or not re.fullmatch("[0-9a-f]{64}", sha):
            raise ValueError(f"异常程序清单项 {name}")
        if verify and digest(path) != sha:
            raise ValueError(f"程序文件校验失败 {name}")
        if key != CONFIG and path.name.lower() != "account-cred.json":
            entries[key] = (name, sha)
    for name in (EXE, INFO):
        if name.lower() not in entries:
            raise ValueError("更新包不完整")
    entries[MANIFEST.lower()] = (MANIFEST, hashlib.sha256(raw).hexdigest())
    return entries


def inventory(root, verify=False):
    return _manifest(root, safe_path(root, MANIFEST).read_bytes(), verify)


def child_env():
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    env.pop("MUSIC_WORKBENCH_ROOT", None)
    return env


def prepare(entry, root, stop, progress):
    folder = Path(tempfile.mkdtemp(prefix="mw-upgrade-")).resolve()
    stage = folder / "MusicWorkbench"
    try:
        package, target = download(entry, root, folder, stop, progress)
        check_cancel(stop)
        progress("正在展开并核验程序文件", 0, 0)
        if installed(root):
            # Only expand to an empty directory. Never run InstallDelete on live data.
            subprocess.run([package, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                            "/PORTABLE=1", "/NOCLOSEAPPLICATIONS", "/DIR=" + str(stage)],
                           cwd=folder, env=child_env(), check=True, timeout=600)
        else:
            with zipfile.ZipFile(package) as archive:
                if sum(i.file_size for i in archive.infolist()) > 4 * 1024**3:
                    raise ValueError("展开大小超限")
                for item in archive.infolist():
                    check_cancel(stop)
                    if not item.filename.startswith("MusicWorkbench/"):
                        raise ValueError("不是工作台便携包")
                    path = safe_path(folder, item.filename.rstrip("/"))
                    if not item.is_dir():
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with archive.open(item) as src, path.open("xb") as dest:
                            shutil.copyfileobj(src, dest)
        if version(stage) != target or installed(stage) != installed(root):
            raise ValueError("版本或安装类型不匹配")
        inventory(stage, True)
        check_cancel(stop)
        package.unlink()
        return stage
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def registration(root, value):
    if not installed(root):
        return
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, PRODUCT, 0, winreg.KEY_QUERY_VALUE)
    except FileNotFoundError:
        return
    with key:
        if Path(winreg.QueryValueEx(key, "InstallLocation")[0]).resolve() != root:
            return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PRODUCT, 0,
                        winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as writable:
        if Path(winreg.QueryValueEx(writable, "InstallLocation")[0]).resolve() == root:
            winreg.SetValueEx(writable, "DisplayVersion", 0, winreg.REG_SZ, value)


def _backup_files(folder, snapshot, successor, *, rolled_back=False):
    """Backups contain the old manifest and *only* files changed by that upgrade."""
    expected = {name: sha for key, (name, sha) in snapshot.items()
                if key not in successor or successor[key][1] != sha}
    dirs = {p.as_posix() for name in expected for p in Path(name).parents if p != Path(".")}
    files, present_dirs = [], []
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        info = path.lstat()
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("备份包含链接")
        if stat.S_ISDIR(info.st_mode) and name in dirs:
            present_dirs.append(name)
            continue
        if not stat.S_ISREG(info.st_mode) or name not in expected or digest(path) != expected[name]:
            raise ValueError("备份含额外内容或文件已修改")
        files.append(name)
    # Only the active transaction, after the live tree is proven fully
    # restored, may discard a verified subset left by an interrupted snapshot.
    if not rolled_back and len(files) != len(expected):
        raise ValueError("备份不完整")
    return files, sorted(present_dirs, key=lambda d: d.count("/"), reverse=True)


def _backup_note(root, folder, exc):
    try:
        with safe_path(root, ".mw-update.log").open("a", encoding="utf-8") as stream:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "保留备份", folder.name, str(exc), file=stream)
    except (OSError, ValueError):
        pass


def _remove_backup(root, folder, files, dirs):
    # Reserve delete access for the whole set before unlinking the first file.
    # A busy DLL must leave an intact, verifiable backup for a later retry.
    with ExitStack() as handles:
        if os.name == "nt":
            import _winapi
            delete, share_read_delete = 0x10000, 0x5
            for name in files:
                path = safe_path(root, f"{folder.name}/{name}")
                if path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                    raise PermissionError("备份文件只读")
                handle = _winapi.CreateFile(str(path), delete, share_read_delete, 0,
                                            _winapi.OPEN_EXISTING, 0, 0)
                handles.callback(_winapi.CloseHandle, handle)
        # Only the exact files we validated. Never recursively remove unknown data.
        for name in sorted(files, key=lambda n: n in (INFO, MANIFEST)):
            safe_path(root, f"{folder.name}/{name}").unlink()
    for name in dirs:
        safe_path(root, f"{folder.name}/{name}").rmdir()
    folder.rmdir()


def _prune_backups(root, keep, previous, old, new):
    # A partial rollback or a foreign directory must never be treated as disposable.
    _backup_files(keep, old, new)
    boundary = feed.parse_version(previous)
    history = {boundary: old}
    candidates = []
    for path in root.iterdir():
        if path == keep or not re.fullmatch(r"\.mw-(?:previous-[0-9]{19}|update-backup)", path.name):
            continue
        try:
            safe_path(root, path.name)
            if not path.is_dir():
                continue
            snapshot = inventory(path)
            if digest(safe_path(path, INFO)) != snapshot[INFO.lower()][1]:
                raise ValueError("备份版本信息已修改")
            key = feed.parse_version(version(path))
            if key >= boundary or (MARK in snapshot) != (MARK in old):
                continue
            if key in history and history[key] != snapshot:
                raise ValueError("同版本存在不同清单")
            history[key] = snapshot
            candidates.append((key, path))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            _backup_note(root, path, exc)
    for key, path in candidates:
        try:
            successor = history[min(v for v in history if v > key)]
            safe_path(root, path.name)
            files, dirs = _backup_files(path, history[key], successor)
            _remove_backup(root, path, files, dirs)
        except (OSError, ValueError) as exc:
            _backup_note(root, path, exc)


class RecoveryRequired(RuntimeError):
    """No process may start the desktop UI until the old tree is verified."""


@contextmanager
def _locked(root):
    # O_TEMPORARY releases the exclusive lock even when the helper dies.
    lock = safe_path(root, ".mw-update.lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_TEMPORARY", 0))
    except FileExistsError as exc:
        raise RuntimeError("已有更新正在进行，请等待完成。") from exc
    try:
        yield
    finally:
        os.close(fd)
        if os.name != "nt":
            lock.unlink(missing_ok=True)


def _changes(old, new):
    # Put the startup guard in place first. Retire it last during rollback.
    keys = (old.keys() | new.keys())
    priority = {EXE.lower(): -1, INFO.lower(): 1, MANIFEST.lower(): 2}
    return sorted((k for k in keys if k not in old or k not in new or old[k][1] != new[k][1]),
                  key=lambda k: (priority.get(k, 0), k))


def _verify_live(root, expected, other):
    # Mutable config and credentials are deliberately excluded by _manifest.
    for name, sha in expected.values():
        if digest(safe_path(root, name)) != sha:
            raise ValueError(f"程序文件校验失败，检测到本地修改 {name}")
    for key in other.keys() - expected.keys():
        name = other[key][0]
        if safe_path(root, name).exists():
            raise FileExistsError(f"已有同名文件 {name}")


def _copy_verified(src, dest, sha):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as inp, dest.open("xb") as out:
        shutil.copyfileobj(inp, out)
        out.flush()
        os.fsync(out.fileno())
    if digest(dest) != sha:
        raise ValueError(f"写入校验失败 {src.name}")


def _replace(src, dest, sha, tmp, previous):
    # Copy on the same volume. Neither a short write nor an abrupt exit can
    # truncate the live file. A rollback never consumes its only good backup.
    if tmp.exists():
        raise FileExistsError(f"更新临时文件已存在 {tmp.name}")
    try:
        _copy_verified(src, tmp, sha)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if previous is None:
            tmp.rename(dest)  # Windows refuses to overwrite a new collision.
        else:
            if digest(dest) != previous:
                raise ValueError(f"更新期间文件已变化 {dest.name}")
            tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def _scratch(backup, checksum):
    # One private, reusable path per journal. Recompute it from the validated
    # record, never a path from disk or a wildcard over other people's files.
    return safe_path(backup, ".writing-" + checksum[:24])


def _begin(root, stage, backup, old, new):
    # Persist both manifests before even the first backup copy. Recovery must
    # also work when the helper dies while copying the old manifest itself.
    manifests = []
    for folder, entries in ((root, old), (stage, new)):
        raw = safe_path(folder, MANIFEST).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entries[MANIFEST.lower()][1]:
            raise ValueError("更新清单已变化")
        manifests.append(raw.decode("utf-8"))
    payload = json.dumps(["mw-update-v1", backup.name, *manifests],
                         ensure_ascii=False).encode("utf-8")
    checksum = hashlib.sha256(payload).hexdigest()
    scratch = _scratch(backup, checksum)
    if scratch.exists():
        raise FileExistsError("更新临时文件冲突")
    marker = backup / ".preparing"
    with marker.open("xb") as out:
        out.write(checksum.encode("ascii") + b"\n" + payload)
        out.flush()
        os.fsync(out.fileno())
    marker.rename(backup / ".pending")
    return scratch


def _pending(root):
    found = []
    legacy = False
    for folder in root.glob(".mw-previous-*"):
        if not re.fullmatch(r"\.mw-previous-[0-9]{19}", folder.name):
            continue
        marker = safe_path(root, folder.name + "/.pending")
        try:
            info = marker.stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        if info.st_size:
            found.append(folder)
        else:
            legacy = True
    if legacy and not found:
        # Empty legacy markers do not identify an old/new pair. Never adopt
        # or delete them, and do not run a visibly incomplete installation.
        _verify_live(root, inventory(root), {})
    if len(found) > 1:
        raise RecoveryRequired("存在多份未完成的更新记录，请保留备份并检查安装目录。")
    return found[0] if found else None


def _read_snapshot(root, backup):
    try:
        marker = safe_path(root, backup.name + "/.pending")
        checksum, payload = marker.read_bytes().split(b"\n", 1)
        if checksum != hashlib.sha256(payload).hexdigest().encode("ascii"):
            raise ValueError("记录摘要不匹配")
        schema, folder, previous, target = json.loads(payload)
        if (schema != "mw-update-v1" or folder != backup.name or
                not isinstance(previous, str) or not isinstance(target, str)):
            raise ValueError("记录格式不匹配")
        old = _manifest(root, previous.encode("utf-8"))
        new = _manifest(root, target.encode("utf-8"))
        if (MARK in old) != (MARK in new) or old[INFO.lower()][1] == new[INFO.lower()][1]:
            raise ValueError("版本清单不匹配")
        if digest(safe_path(root, MANIFEST)) not in {old[MANIFEST.lower()][1], new[MANIFEST.lower()][1]}:
            raise ValueError("当前清单不属于该次更新")
        return old, new, _scratch(backup, checksum.decode("ascii"))
    except (OSError, ValueError, TypeError) as exc:
        raise RecoveryRequired(f"无法核验上次更新的恢复记录，请保留 {backup.name}。{exc}") from exc


def _rollback(root, backup, old, new, scratch):
    failures = []
    # An unexpected exit may have left a partial copy in our journal's single
    # scratch slot. Never touch lookalike names, directories or links.
    try:
        if scratch.exists():
            info = scratch.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (
                    getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("临时文件已变化")
            scratch.unlink()
    except (OSError, ValueError) as exc:
        raise RecoveryRequired(f"恢复临时文件失败，请保留 {backup.name}。{exc}") from exc
    for key in reversed(_changes(old, new)):
        if failures and key == EXE.lower():
            # Keep the guarded launcher when a dependency is still busy.
            continue
        name = (old.get(key) or new[key])[0]
        try:
            dest = safe_path(root, name)
            actual = digest(dest) if dest.exists() else None
            if actual == (old[key][1] if key in old else None):
                continue  # Untouched, or restored in an earlier attempt.
            if actual is not None and (key not in new or actual != new[key][1]):
                raise ValueError("更新期间文件已被其他程序修改")
            if key in old:
                saved = safe_path(root, backup.name + "/" + name)
                _replace(saved, dest, old[key][1], scratch, actual)
            else:
                dest.unlink()
        except (OSError, ValueError) as exc:
            failures.append(f"{name}  {exc}")
    try:
        if failures:
            raise RuntimeError("\n".join(failures[:3]))
        _verify_live(root, old, new)
        safe_path(root, backup.name + "/.pending").unlink()
    except (OSError, ValueError, RuntimeError) as exc:
        _backup_note(root, backup, exc)
        raise RecoveryRequired(f"回滚未完成，工作台未启动。请关闭占用文件的程序后重试，"
                               f"保留 {backup.name}。\n{exc}") from exc
    try:
        files, dirs = _backup_files(backup, old, new, rolled_back=True)
        _remove_backup(root, backup, files, dirs)
    except (OSError, ValueError) as exc:
        _backup_note(root, backup, exc)


def _recover_locked(root):
    backup = _pending(root)
    if backup is not None:
        _rollback(root, backup, *_read_snapshot(root, backup))
        return True
    return False


def apply(root, stage, probe):
    with _locked(root):
        # Interrupted writes may already report the target version. Always
        # recover under the same lock before evaluating the version gate.
        _recover_locked(root)
        _apply_locked(root, stage, probe)


def _apply_locked(root, stage, probe):
    previous, target = version(root), version(stage)
    if installed(root) != installed(stage) or not feed.is_newer_version(target, previous):
        raise ValueError("安装类型或版本已变化")
    old = inventory(root)
    new = inventory(stage, True)
    _verify_live(root, old, new)
    backup = root / (".mw-previous-" + str(time.time_ns()))
    backup.mkdir()
    scratch = _begin(root, stage, backup, old, new)
    changes = _changes(old, new)
    try:
        for key in changes:
            if key in old:
                name, sha = old[key]
                _replace(safe_path(root, name), safe_path(backup, name), sha, scratch, None)
        for key in changes:
            name = (new.get(key) or old[key])[0]
            dest = safe_path(root, name)
            if key in new:
                previous_hash = old[key][1] if key in old else None
                _replace(safe_path(stage, name), dest, new[key][1], scratch, previous_hash)
            else:
                if digest(dest) != old[key][1]:
                    raise ValueError(f"检测到本地修改，已停止更新 {name}")
                dest.unlink()
        _verify_live(root, new, old)
        probe(root, target)
        _verify_live(root, new, old)
        safe_path(root, backup.name + "/.pending").unlink()
    except Exception:
        _rollback(root, backup, old, new, scratch)
        raise
    try:
        _prune_backups(root, backup, previous, old, new)
    except Exception as exc:
        # The new version passed its startup probe. Cleanup is best effort only.
        _backup_note(root, backup, exc)


def launch(stage, root):
    if Path(sys.executable).resolve() != root / EXE or version(root) != feed.APP_VERSION:
        raise ValueError("请使用正式打包的工作台执行更新")
    subprocess.Popen([stage / EXE, "--apply-update", str(os.getpid()), root], cwd=stage, env=child_env())


def probe(root, target):
    subprocess.run([root / EXE, "--update-probe", target], cwd=root, env=child_env(), timeout=60, check=True)


def recover_on_startup(root):
    """Never enter the UI on a mixed build. Release our own Windows file
    handles by handing recovery to a private copy of this running runtime."""
    if Path(sys.executable).resolve() != root / EXE:
        return False
    from tkinter import messagebox
    try:
        backup = _pending(root)
        if backup is None:
            return False
        with _locked(root):
            old, new, _ = _read_snapshot(root, backup)
            if not messagebox.askokcancel("恢复未完成的更新", "上次更新未完成。现在恢复并检查旧版吗？"
                                         "\n恢复后可再次检查更新。取消将退出工作台并保留备份。"):
                return True
            folder = Path(tempfile.mkdtemp(prefix="mw-upgrade-")).resolve()
            stage = folder / "MusicWorkbench"
            try:
                # No paths or commands from the journal are executed. Only
                # copy the running launcher and its manifest-listed runtime.
                for key, (name, _) in (old | new).items():
                    if key != EXE.lower() and not key.startswith("_internal/"):
                        continue
                    src = safe_path(root, name)
                    if not src.exists() and (key not in old or key not in new):
                        continue
                    sha = digest(src)
                    if not any(key in m and m[key][1] == sha for m in (old, new)):
                        raise ValueError(f"运行环境已变化 {name}")
                    _copy_verified(src, safe_path(stage, name), sha)
                subprocess.Popen([stage / EXE, "--recover-update", str(os.getpid()), root],
                                 cwd=stage, env=child_env())
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise
    except (OSError, ValueError, RuntimeError) as exc:
        messagebox.showerror("暂时无法启动工作台", f"{exc}\n请保留 .mw- 开头的更新备份。")
    return True


def _stage_registry():
    # Keep this per-user, outside both the installation and rollback journals.
    return safe_path(Path(tempfile.gettempdir()).resolve(), "MusicWorkbench/updater-stages.json")


@contextmanager
def _stage_records():
    from music_core import atomic_json
    path = _stage_registry()
    path.parent.mkdir(exist_ok=True)
    with _locked(path.parent):
        records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        if not isinstance(records, list):
            raise ValueError("临时目录记录格式错误")
        yield records
        atomic_json(path, records)


def _stage_folder(folder):
    temp = Path(tempfile.gettempdir()).resolve()
    if folder.parent != temp or not re.fullmatch(r"mw-upgrade-[a-z0-9_]{8}", folder.name):
        raise ValueError("临时目录不匹配")
    return safe_path(temp, folder.name)


def _track_stage(stage, recovery):
    folder = _stage_folder(stage.parent)
    if stage != safe_path(folder, "MusicWorkbench") or not safe_path(stage, EXE).is_file():
        raise ValueError("临时程序不匹配")
    record = dict(path=str(folder), pid=os.getpid(), recovery=recovery, token=os.urandom(16).hex())
    with _stage_records() as records:
        # Bind the registration to this extraction, even if a name is later reused.
        with safe_path(folder, ".mw-stage.json").open("x", encoding="utf-8") as marker:
            json.dump(record, marker)
        records.append(record)


def _wait_for_exit(pid, timeout):
    import _winapi
    try:
        handle = _winapi.OpenProcess(0x100000, False, pid)
    except OSError as exc:
        if exc.winerror != 87:  # Only an invalid PID establishes exit.
            raise
        return True
    try:
        return _winapi.WaitForSingleObject(handle, timeout) == 0
    finally:
        _winapi.CloseHandle(handle)


def _remove_stage(folder, record):
    marker = safe_path(folder, ".mw-stage.json")
    stage = safe_path(folder, "MusicWorkbench")
    if (set(folder.iterdir()) != {marker, stage} or not stage.is_dir()
            or type(record["recovery"]) is not bool or not re.fullmatch("[a-f0-9]{32}", record["token"])
            or json.loads(marker.read_text(encoding="utf-8")) != record):
        return False
    # Recovery copies only the launcher and _internal. Full updates include
    # the shipped manifest (including stock config omitted by inventory()).
    allowed = {EXE}
    if not record["recovery"]:
        raw = safe_path(stage, MANIFEST).read_bytes()
        allowed = {name for name, _ in _manifest(stage, raw).values()}
        for line in raw.decode("utf-8-sig").splitlines():
            sha, name = line.split("  ", 1)
            if name not in allowed:  # Never remove user changes to mutable files.
                path = safe_path(stage, name)
                if path.exists() and digest(path) != sha:
                    return False
                allowed.add(name)
    files, dirs = [], []
    for path in stage.rglob("*"):
        info = path.lstat()
        if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or path.name.casefold().startswith(".mw-previous-")):
            return False
        name = path.relative_to(stage).as_posix()
        if stat.S_ISDIR(info.st_mode):
            dirs.append(path)
        elif name in allowed or (record["recovery"] and name.startswith("_internal/")):
            files.append(name)
        else:
            return False
    # Never recursively delete new arrivals. Keep the manifest for a retry.
    for name in sorted(files, key=lambda item: item == MANIFEST):
        safe_path(stage, name).unlink()
    for path in reversed(dirs):
        path.rmdir()
    stage.rmdir()
    marker.unlink()
    folder.rmdir()
    return True


def helper(parent, root, *, recovery=False):
    stage = Path(sys.executable).absolute().parent
    _track_stage(stage, recovery)
    try:
        if not _wait_for_exit(parent, 90000):
            raise TimeoutError("请关闭旧工作台后重试")
        if recovery:
            with _locked(root):
                if not _recover_locked(root):
                    raise RecoveryRequired("没有可恢复的更新记录，请重新打开工作台。")
                probe(root, version(root))
        else:
            apply(root, stage, probe)
        subprocess.Popen([root / EXE], cwd=root, env=dict(child_env(), MW_CLEAN_STAGE=stage.parent.name))
    except Exception as exc:
        from tkinter import messagebox
        messagebox.showerror("更新失败", str(exc) + "\n请保留工作台目录中的 .mw- 开头的备份。")
        return False
    return True


def cleanup(*, handoff_only=False):
    handoff = os.environ.pop("MW_CLEAN_STAGE", "")
    try:
        # Do not hold the registry lock while waiting for an exiting helper.
        path = _stage_registry()
        if not path.is_file():
            return
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            return
        removed = []
        for record in records:
            try:
                folder = _stage_folder(Path(record["path"]))
                # The cache manager owns abandoned stages and their 24-hour grace period.
                # Retire stale registry entries once the corresponding directory is gone.
                if handoff_only and folder.name != handoff and folder.exists():
                    continue
                pid = record["pid"]
                if type(pid) is not int or not 0 < pid <= 0xffffffff:
                    continue
                if not _wait_for_exit(pid, 20000 if folder.name == handoff else 0):
                    continue
                if not folder.exists() or _remove_stage(folder, record):
                    removed.append(record)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        if removed:
            with _stage_records() as current:
                current[:] = [item for item in current if item not in removed]
    except (OSError, ValueError, RuntimeError):
        pass  # Busy or damaged registry. Never guess which temp folders to delete.
