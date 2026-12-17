"""Windows update transaction. Only shipped program files participate."""
from contextlib import ExitStack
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
from urllib.parse import quote, urlsplit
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
        urls = [a for a in entry["assets"] if isinstance(a, dict) and a.get("name") == filename]
        if len(urls) != 1:
            raise ValueError("缺少唯一的更新文件或校验文件")
        asset = urls[0]
        url = asset["browser_download_url"]
        size = asset["size"]
        if (asset["state"] != "uploaded" or not isinstance(size, int) or not 0 < size <= limit
                or url not in (f"{feed.RELEASES}/download/{tag}/{filename}",
                               f"{feed.RELEASES}/download/{quote(tag, safe='')}/{filename}")):
            raise ValueError("更新地址或文件大小无效")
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


def inventory(root, verify=False):
    entries = {}
    for line in safe_path(root, MANIFEST).read_text(encoding="utf-8-sig").splitlines():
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
    entries[MANIFEST.lower()] = (MANIFEST, digest(root / MANIFEST))
    return entries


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


def _backup_files(folder, snapshot, successor):
    """Backups contain the old manifest and *only* files changed by that upgrade."""
    expected = {name: sha for key, (name, sha) in snapshot.items()
                if key not in successor or successor[key][1] != sha}
    dirs = {p.as_posix() for name in expected for p in Path(name).parents if p != Path(".")}
    files = []
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        info = path.lstat()
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("备份包含链接")
        if stat.S_ISDIR(info.st_mode) and name in dirs:
            continue
        if not stat.S_ISREG(info.st_mode) or name not in expected or digest(path) != expected[name]:
            raise ValueError("备份含额外内容或文件已修改")
        files.append(name)
    if len(files) != len(expected):
        raise ValueError("备份不完整")
    return files, sorted(dirs, key=lambda d: d.count("/"), reverse=True)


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


def apply(root, stage, probe):
    # Preserve mutual exclusion without reusing a backup name. Windows removes
    # this exclusive lock on handle close, even if the helper crashes.
    lock = safe_path(root, ".mw-update.lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_TEMPORARY", 0))
    except FileExistsError as exc:
        raise RuntimeError("已有更新正在进行，请等待完成。") from exc
    try:
        _apply_locked(root, stage, probe)
    finally:
        os.close(fd)
        if os.name != "nt":
            lock.unlink(missing_ok=True)


def _apply_locked(root, stage, probe):
    previous, target = version(root), version(stage)
    if installed(root) != installed(stage) or not feed.is_newer_version(target, previous):
        raise ValueError("安装类型或版本已变化")
    old = inventory(root)
    new = inventory(stage, True)
    backup = root / (".mw-previous-" + str(time.time_ns()))
    backup.mkdir()
    changed = []
    try:
        pending = backup / ".pending"
        pending.touch(exist_ok=False)
        for key in sorted(old.keys() | new.keys()):
            name = (new.get(key) or old[key])[0]
            dest = safe_path(root, name)
            if dest.exists():
                if key not in old:
                    raise FileExistsError(f"已有同名文件 {name}")
                actual = digest(dest)
                if key in new and new[key][1] == actual:
                    continue
                if actual != old[key][1]:
                    raise ValueError(f"检测到本地修改，已停止更新 {name}")
            saved = backup / name
            if dest.exists():
                saved.parent.mkdir(parents=True, exist_ok=True)
                dest.rename(saved)
            change = [dest, saved, False]
            changed.append(change)
            if key in new:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with (stage / name).open("rb") as src, dest.open("xb") as out:
                    change[2] = True
                    shutil.copyfileobj(src, out)
                if digest(dest) != new[key][1]:
                    raise ValueError(f"写入校验失败 {name}")
        probe(root, target)
    except Exception:
        for dest, saved, created in reversed(changed):
            if created:
                dest.unlink(missing_ok=True)
            if saved.exists():
                saved.rename(dest)
        # The restores above moved every owned file back. Only discard the
        # transaction marker and empty directories, never unexpected contents.
        try:
            pending.unlink(missing_ok=True)
            for directory, _, _ in backup.walk(top_down=False):
                directory.rmdir()
        except OSError as exc:
            _backup_note(root, backup, exc)
        raise
    try:
        pending.unlink()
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


def helper(parent, root):
    import _winapi
    stage = Path(sys.executable).resolve().parent
    if not stage.parent.name.startswith("mw-upgrade-") or stage.parent.parent != Path(tempfile.gettempdir()).resolve():
        raise ValueError("临时目录不匹配")
    try:
        handle = _winapi.OpenProcess(0x100000, False, parent)
    except OSError as exc:
        if exc.winerror != 87:
            raise
    else:
        try:
            if _winapi.WaitForSingleObject(handle, 90000):
                raise TimeoutError("请关闭旧工作台后重试")
        finally:
            _winapi.CloseHandle(handle)
    try:
        apply(root, stage, probe)
    except Exception as exc:
        from tkinter import messagebox
        messagebox.showerror("更新失败", str(exc) + "\n请保留工作台目录中的 .mw- 开头的备份。")
    subprocess.Popen([root / EXE], cwd=root, env=dict(child_env(), MW_CLEAN_STAGE=stage.parent.name))


def cleanup():
    name = os.environ.pop("MW_CLEAN_STAGE", "")
    if re.fullmatch(r"mw-upgrade-[a-z0-9_]{8}", name):
        folder = Path(tempfile.gettempdir()) / name
        if folder.is_junction() or folder.is_symlink():
            return
        for _ in range(20):
            time.sleep(1)
            try:
                shutil.rmtree(folder)
                break
            except FileNotFoundError:
                break
            except OSError:
                continue
