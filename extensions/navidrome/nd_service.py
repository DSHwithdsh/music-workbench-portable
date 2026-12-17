"""One-shot Windows service operations for the pinned Navidrome MSI.

Release metadata is checked again after elevation. There is no general
shell interface. The service, product, firewall rule and paths are fixed.
"""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import winreg

import nd_release as releases
from nd_release import Access

VERSION = "0.65.0"
PRODUCT = "{F8EE219B-07AE-4142-9557-302E725BEA17}"
MSI = "navidrome_0.65.0_windows_amd64_installer.msi"
MSI_SIZE = 133390848
MSI_SHA = "06936edfd69ab0cf9f2d806678d1dffcdebc111fa75ba8716003f889bc8aa31a"
HASHES = {
    "Navidrome.exe": "144ccf386f4f705f1737282bd373ab53bd0be7643cd83fd876d0b63b050c10d1",
    "ffmpeg.exe": "d222dec42a031ea4eec7886598d496677553bfff5328612e069cc27d36aa668e",
    "ffprobe.exe": "79bbe775cfe70bffa9d3d430162488c74086ddaa85520f8252516bd20d26f605",
}
SERVICE = r"SYSTEM\CurrentControlSet\Services\Navidrome"
UNINSTALL = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" + "\\" + PRODUCT
RECEIPT = "MusicWorkbench-install.json"
LOCAL = "127.0.0.1"
LAN = "0.0.0.0"


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def known(num):
    path = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.shell32.SHGetFolderPathW(None, num, None, 0, path):
        raise Access("无法确定 Windows 系统目录")
    return Path(path.value)


def layout():
    return known(38) / "Navidrome", known(35) / "Navidrome", known(35) / "MusicWorkbench-Navidrome-Backups"


def system(name):
    return known(37) / name


def env():
    # The installer never inherits ND_* settings, alternate executables or Python search paths.
    win = str(known(36))
    return dict(
        SystemRoot=win,
        WINDIR=win,
        SYSTEMDRIVE=known(36).drive,
        ProgramData=str(known(35)),
        ProgramFiles=str(known(38)),
        USERPROFILE=str(known(40)),
        LOCALAPPDATA=str(known(28)),
        APPDATA=str(known(26)),
        TEMP=str(known(28) / "Temp"),
        TMP=str(known(28) / "Temp"),
        PATH=str(known(37)),
        COMSPEC=str(system("cmd.exe")),
    )


def run(name, *args, timeout=40, codes=(0,)):
    # The service started by an MSI can inherit stdio handles. Waiting for pipe
    # EOF instead of the installer exit code would block for the service lifetime.
    output = subprocess.DEVNULL if name == "msiexec.exe" else subprocess.PIPE
    p = subprocess.run(
        [str(system(name)), *map(str, args)],
        cwd=known(37),
        env=env(),
        stdin=subprocess.DEVNULL,
        stdout=output,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if p.returncode not in codes:
        raise Access(f"Windows 操作未完成（{name} · {p.returncode}）")
    return p.stdout or b""


def registry(path, value=None):
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            return True if value is None else winreg.QueryValueEx(key, value)[0]
    except FileNotFoundError:
        return None


def check_environment():
    path = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
        for i in range(winreg.QueryInfoKey(key)[1]):
            if winreg.EnumValue(key, i)[0].upper().startswith("ND_"):
                raise Access("已有系统级 Navidrome 配置，请先检查现有服务器。")


def valid_port(port):
    if not str(port).isascii() or not str(port).isdigit() or not 1024 <= int(port) <= 65535:
        raise ValueError("端口应为 1024 到 65535 之间的数字")
    return int(port)


def free_port(port):
    try:
        with socket.socket(socket.AF_INET) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("0.0.0.0", valid_port(port)))  # Never listen.
        return True
    except OSError:
        return False


def existing(path):
    return os.path.lexists(path)


def regular(path):
    return path.is_file() and not path.is_symlink() and not path.is_junction() and path.stat().st_nlink == 1


def safe_dir(path):
    if (
        path.is_junction()
        or path.is_symlink()
        or not path.is_dir()
        or path.resolve(strict=True) != path
        or path.stat().st_file_attributes & 0x400
    ):
        raise Access("目录含链接、重定向或不可用，请改选真实的本地目录")
    return path


def music_root(value):
    path = Path(value)
    if (
        not path.is_absolute()
        or len(path.drive) != 2
        or len(path.parts) < 2
        or not path.drive[0].isalpha()
        or any(x == ".." or os.path.isreserved(x) for x in path.parts[1:])
        or re.search(r"['\"\x00-\x1f\[\];#%]", str(path))
        or len(str(path)) > 190
        or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3
    ):
        raise ValueError("请选择独立的本地固定盘音乐目录，避免引号、方括号、分号、井号和百分号")
    paths = (*layout(), known(36), known(38), known(35))
    if any(path.is_relative_to(r) or r.is_relative_to(path) for r in paths):
        raise ValueError("曲库不能与系统、程序、数据库或备份目录重叠")
    for parent in reversed(path.parents):
        safe_dir(parent)
    return safe_dir(path)


def owned(*, inspect_private=True):
    app, data, backups = layout()
    if not regular(app / RECEIPT) or not registry(SERVICE):
        raise Access("仅可管理由本向导创建且版本匹配的服务器")
    safe_dir(app)
    # Normal users must not read protected server data or backups. Only the
    # privileged maintenance process verifies their private paths and config.
    if inspect_private:
        safe_dir(data)
        safe_dir(backups)
    receipt = json.loads((app / RECEIPT).read_text("utf-8"))
    command = str(registry(SERVICE, "ImagePath") or "")
    if (
        receipt.get("schema") != 1
        or not isinstance(receipt.get("lan"), bool)
        or not re.fullmatch(r"\{[A-Fa-f0-9-]{36}\}", receipt["product"])
        or product_status(receipt["product"]) != receipt["version"]
        or not re.fullmatch(r"MusicWorkbench-Navidrome-[a-f0-9]{24}", receipt["rule"])
        or not command.lower().startswith(('"' + str(app / "Navidrome.exe") + '" service execute ').lower())
        or (inspect_private and not regular(app / "navidrome.ini"))
        or not regular(app / "Navidrome.exe")
    ):
        raise Access("服务器所有权或服务路径已经变化，已停止操作")
    valid_port(receipt["port"])
    return receipt


def probe(port=4533, music=""):
    port = valid_port(port)
    app, data, backup = layout()
    state = dict(
        program=str(app),
        data=str(data),
        backups=str(backup),
        port=port,
        version=VERSION,
        owned=False,
        lan=False,
        music=music,
        url="http://127.0.0.1:" + str(port),
    )
    if registry(SERVICE) or registry(UNINSTALL):
        try:
            record = owned(inspect_private=False)
            state.update(
                owned=True,
                running=service_status()[0] == 4,
                version=record["version"],
                port=record["port"],
                lan=record["lan"],
                music=record["music"],
                url="http://127.0.0.1:" + str(record["port"]),
            )
        except (OSError, ValueError, Access, KeyError, TypeError):
            pass
        text = "已核对本机部署记录。" if state["owned"] else "已检测到服务器，请连接已有实例，向导不会覆盖。"
        return dict(state, mode="existing", detail=text)
    if (
        b"navidrome.exe"
        in run("tasklist.exe", "/FI", "IMAGENAME eq navidrome.exe", "/FO", "CSV", "/NH").lower()
    ):
        return dict(state, mode="existing", detail="已检测到 Navidrome 进程，请使用已有服务器。")
    if any(existing(path) for path in (app, data)) or registry(r"SOFTWARE\Deluan\Navidrome\Installer"):
        return dict(
            state, mode="blocked", detail="发现旧安装或数据目录，已阻止覆盖。请保留旧数据并检查已有服务。"
        )
    if existing(backup):
        return dict(state, mode="blocked", detail="发现旧备份。为保护原数据，已拒绝覆盖。")
    check_environment()
    if ctypes.sizeof(ctypes.c_void_p) != 8 or sys.platform != "win32":
        raise Access("仅支持 64 位 Windows")
    if not free_port(port):
        alternate = next((p for p in range(4534, 4565) if free_port(p)), None)
        return dict(state, mode="busy", alternate=alternate, detail="端口被占用，请选择其他端口。")
    for parent in (app.parent, data.parent, Path(tempfile.gettempdir())):
        if shutil.disk_usage(parent).free < 1024**3:
            raise Access("程序、缓存和数据所在磁盘均需至少 1 GiB 可用空间")
    if music:
        state["music"] = str(music_root(music))
    return dict(state, mode="new", detail="未发现已有实例，端口可用。首次部署只允许本机访问。")


def protect(path, tree=False):
    rights = "(OI)(CI)F" if tree else "F"
    run("icacls.exe", path, "/inheritance:r", "/grant:r", "*S-1-5-18:" + rights, "*S-1-5-32-544:" + rights)


def dump(path, text, private=False):
    draft = path.with_name(".mw-" + secrets.token_hex(12) + ".tmp")
    with draft.open("x", encoding="utf-8", newline="\n") as f:
        if private:
            # Empty file until its access list is restricted.
            f.close()
            protect(draft)
            with draft.open("w", encoding="utf-8", newline="\n") as ready:
                ready.write(text)
        else:
            f.write(text)
    draft.replace(path)


def configuration(port, music, app, data, backups):
    return "\n".join(
        [
            "[default]",
            "Address = 127.0.0.1",
            f"Port = {port}",
            f"MusicFolder = '{music}'",
            f"DataFolder = '{data}'",
            f"CacheFolder = '{data / 'cache'}'",
            f"FFmpegPath = '{app / 'ffmpeg.exe'}'",
            "PasswordEncryptionKey = " + secrets.token_hex(32),
            "Subsonic.DefaultReportRealPath = true",
            "EnableInsightsCollector = false",
            f"Backup.Path = '{backups}'",
            "Backup.Schedule = '0 3 * * *'",
            "Backup.Count = 7",
            "",
        ]
    )


def service_status():
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.OpenSCManagerW.restype = api.OpenServiceW.restype = wt.HANDLE
    api.OpenServiceW.argtypes = (wt.HANDLE, wt.LPCWSTR, wt.DWORD)
    api.CloseServiceHandle.argtypes = (wt.HANDLE,)
    api.QueryServiceStatusEx.argtypes = (wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p)
    scm = api.OpenSCManagerW(None, None, 1)
    if not scm:
        raise ctypes.WinError(ctypes.get_last_error())
    handle = api.OpenServiceW(scm, "Navidrome", 4)
    try:
        status = (wt.DWORD * 9)()
        needed = wt.DWORD()
        if not handle or not api.QueryServiceStatusEx(
            handle, 0, status, ctypes.sizeof(status), ctypes.byref(needed)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return status[1], status[7]
    finally:
        if handle:
            api.CloseServiceHandle(handle)
        api.CloseServiceHandle(scm)


def service(action):
    if action not in ("stop", "start"):
        raise Access("不支持的服务操作")
    run("sc.exe", action, "Navidrome", codes=(0, 1062) if action == "stop" else (0, 1056))
    until = time.monotonic() + 50
    while time.monotonic() < until:
        if service_status()[0] == (1 if action == "stop" else 4):
            return
        time.sleep(0.25)
    raise Access("等待服务状态超时")


def listeners(port):
    """Read only the managed PID's listeners. Do not depend on WMI, locale or shell modules."""
    status, pid = service_status()
    if status != 4 or not pid:
        return []
    api = ctypes.WinDLL(str(system("iphlpapi.dll")))
    addresses = []
    for family, width, offset, length, port_offset in (
        (socket.AF_INET, 24, 4, 4, 8),
        (socket.AF_INET6, 56, 0, 16, 20),
    ):
        size = wt.DWORD(16384)
        for _ in range(5):
            data = ctypes.create_string_buffer(size.value)
            rc = api.GetExtendedTcpTable(data, ctypes.byref(size), False, int(family), 3, 0)
            if rc != 122:  # ERROR_INSUFFICIENT_BUFFER
                break
        if rc:
            raise ctypes.WinError(rc)
        count = int.from_bytes(data[:4], "little")
        if 4 + count * width > len(data):
            raise Access("无法确认监听地址")
        for pos in range(4, 4 + count * width, width):
            if int.from_bytes(data[pos + width - 4 : pos + width], "little") == pid:
                address = socket.inet_ntop(family, data[pos + offset : pos + offset + length])
                port_number = int.from_bytes(data[pos + port_offset : pos + port_offset + 2], "big")
                addresses.append([address, str(port_number)])
    return addresses


def health(port, lan):
    import http.client

    for _ in range(60):
        try:
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
            client.request("GET", "/ping")
            with client.getresponse() as response:
                if response.status == 200:
                    break
        except (OSError, http.client.HTTPException):
            pass
        finally:
            client.close()
        time.sleep(0.4)
    else:
        raise Access("服务器未在指定端口就绪")
    expected = {LAN, "::"} if lan else {LOCAL}
    addresses = listeners(port)
    if not addresses or any(a not in expected or p != str(port) for a, p in addresses):
        raise Access("服务实际监听地址与预期不符，已阻止继续")


def owned_exe(app, record):
    for filename in HASHES:
        sha = record["binaries"][filename]
        if not regular(app / filename) or digest(app / filename) != sha:
            raise Access("服务端或音频工具与官方版本不符，请检查现有安装")


def cli(app, *args):
    result = subprocess.run(
        [str(app / "Navidrome.exe"), "-n", "-c", str(app / "navidrome.ini"), "-l", "error", *map(str, args)],
        cwd=app,
        env=env(),
        timeout=300,
        creationflags=subprocess.CREATE_NO_WINDOW,
        capture_output=True,
    )
    if result.returncode:
        raise Access("服务器维护操作失败，请检查服务日志及磁盘空间")
    return result.stdout


def save(record):
    app = layout()[0]
    dump(app / RECEIPT, json.dumps(record, ensure_ascii=False, indent=2))


def install(msi, port, music, version=VERSION):
    if version not in releases.PINS:
        raise Access("新装必须使用经过验证的初始版本")
    entry = releases.release(version)
    if probe(port, music)["mode"] != "new":
        raise Access("预检结果已改变，已拒绝覆盖")
    msi = Path(msi)
    if (
        not local_installer(msi)
        or msi.name != entry["name"]
        or not regular(msi)
        or msi.resolve(strict=True) != msi
        or msi.stat().st_size != entry["size"]
    ):
        raise Access("请使用已验证的本地官方 MSI 文件")
    port = valid_port(port)
    app, data, backups = layout()
    music = music_root(music)
    if existing(backups):
        raise Access("此机已有备份，请先保留并核对原安装，已停止部署")
    record = dict(
        schema=1,
        version=version,
        asset=entry,
        port=port,
        lan=False,
        rule="MusicWorkbench-Navidrome-" + secrets.token_hex(12),
        music=str(music),
    )
    config = app / "navidrome.ini"
    created = []
    installed = False
    try:
        # Fresh, private NTFS staging. Verify again *after* crossing the UAC boundary.
        for directory in (app, backups, data):
            directory.mkdir()
            created.append(directory)
            safe_dir(directory)
            if directory != app:
                protect(directory, tree=True)
        private = backups / entry["name"]
        record["product"] = stash(msi, private, entry)
        # The pinned MSI uses WriteIniValues/AddTag and starts at the end of setup.
        # Provide the local-only address BEFORE it can start for the first time.
        dump(config, configuration(port, music, app, data, backups), True)
        checked_install(private, port, music, data, app)
        installed = True
        record["binaries"] = binaries(app)
        if version == VERSION and record["binaries"] != HASHES:
            raise Access("服务端或音频工具校验失败")
        if not regular(config):
            raise Access("配置文件不可用")
        health(port, False)
        save(record)
        owned()
    except BaseException:
        if installed and product_status(record["product"]) == version:
            service("stop")
            run("msiexec.exe", "/x", record["product"], "/qn", "/norestart", timeout=500)
        if not registry(SERVICE) and not registry(UNINSTALL):
            for path in (config, backups / entry["name"], app / RECEIPT):
                if path.parent in created and regular(path):
                    path.unlink()
            for directory in reversed(created):
                try:
                    directory.rmdir()  # Never recurse into music or non-empty storage.
                except OSError:
                    pass
        raise


def firewall(record, allow):
    exe = str(layout()[0] / "Navidrome.exe")
    rule = [
        "name=" + record["rule"],
        "dir=in",
        "program=" + exe,
        "protocol=TCP",
        "localport=" + str(record["port"]),
        "remoteip=LocalSubnet",
        "profile=private",
    ]
    args = ["advfirewall", "firewall"]
    if allow:
        # Only create an explicit private-network rule when firewall enforcement is on.
        script = (
            "$ErrorActionPreference='Stop';"
            "$p=New-Object -ComObject HNetCfg.FwPolicy2;"
            "foreach($i in @(1,2,4)){if(!$p.FirewallEnabled($i)){exit 2}}"
        )
        try:
            run(r"WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script)
        except Access as exc:
            raise NetworkBlocked("需要启用 Windows 防火墙才能允许局域网访问") from exc
        run("netsh.exe", *args, "add", "rule", *rule, "action=allow", "enable=yes", "edge=no")
    else:
        run("netsh.exe", *args, "delete", "rule", "name=" + record["rule"], "program=" + exe, "dir=in")


def set_network(record, enabled):
    if record["lan"] == enabled:
        return
    app = layout()[0]
    ini = app / "navidrome.ini"
    text = ini.read_text("utf-8-sig")
    desired = LAN if enabled else LOCAL
    before = LOCAL if enabled else LAN
    pattern = r"(?im)^\s*Address\s*=\s*" + re.escape(before) + r"[ \t]*$"
    changed, n = re.subn(pattern, "Address = " + desired, text)
    if n != 1:
        raise Access("配置已被外部修改，请手动检查")
    # Prove that the initial administrator exists, even for a direct UAC invocation.
    if enabled:
        users = json.loads(cli(app, "user", "list", "--format", "json"))
        if not isinstance(users, list) or not any(u.get("admin") is True for u in users):
            raise NetworkBlocked("请先在本机创建首个管理员")
    service("stop")
    rule_changed = False
    try:
        if enabled:
            firewall(record, True)
            rule_changed = True
        dump(ini, changed, True)
        service("start")
        health(record["port"], enabled)
        if not enabled:
            firewall(record, False)
        save(dict(record, lan=enabled))
    except BaseException:
        service("stop")
        # Never reopen a listener when switching back to local-only fails.
        if rule_changed:
            firewall(record, False)
        dump(ini, text if enabled else changed, True)
        service("start")
        raise


def check_database(file):
    # Verify the cold snapshot (never open a live Navidrome database).
    import sqlite3

    db = sqlite3.connect(file.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise Access("备份数据库完整性未通过")
    finally:
        db.close()


def backup(record):
    app, _, backups = layout()
    dest = backups / ("snapshot-" + time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(4))
    dest.mkdir()
    shutil.copyfile(app / "navidrome.ini", dest / "navidrome.ini")
    shutil.copyfile(app / RECEIPT, dest / RECEIPT)
    cli(app, "backup", "create", "-d", dest)
    (db,) = dest.glob("*.db")
    if not regular(db) or db.stat().st_size < 4096:
        raise Access("备份未完成，已保留原服务")
    check_database(db)
    dump(dest / "SHA256.txt", "".join(digest(p) + "  " + p.name + "\n" for p in (db, dest / "navidrome.ini")))
    return dest


def apply(action, port, music="", msi="", version=VERSION):
    if not ctypes.windll.shell32.IsUserAnAdmin():
        raise Access("Windows 未授权本次系统服务操作")
    if action == "install":
        return install(msi, port, music, version)
    if action not in ("local", "lan", "remove", "backup", "restart", "upgrade", "start", "stop"):
        raise Access("不支持的服务器操作")
    record = owned()
    if record["port"] != valid_port(port):
        raise Access("服务端口已经变化")
    app = layout()[0]
    owned_exe(app, record)
    if action in ("stop", "start"):
        service(action)
        if action == "start":
            health(port=record["port"], lan=record["lan"])
        return
    status, _ = service_status()
    if status not in (1, 4):
        raise MaintenanceBusy()
    started = status == 4
    if action in ("upgrade", "lan", "local"):
        try:
            if action == "upgrade":
                return upgrade(record, msi, version)
            return set_network(record, action == "lan")
        finally:
            if not started and registry(SERVICE) and service_status()[0] == 4:
                service("stop")
    service("stop")
    try:
        if action != "restart":
            backup(record)
        if action == "remove":
            if record["lan"]:
                firewall(record, False)
            run("msiexec.exe", "/x", record["product"], "/qn", "/norestart", timeout=600)
            if registry(SERVICE) or registry(UNINSTALL):
                raise Access("服务端卸载未完成")
    finally:
        if (started or action == "restart") and registry(SERVICE):
            service("start")
    if action != "remove" and (started or action == "restart"):
        health(record["port"], record["lan"])


class MaintenanceBusy(Exception):
    pass


class NetworkBlocked(ValueError):
    pass


@contextmanager
def exclusive():
    # Across Windows sessions and separate portable copies. Never kill or wait
    # for another maintenance task. Process teardown releases a stale handle.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wt.BOOL, wt.LPCWSTR)
    kernel.CreateMutexW.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    ctypes.set_last_error(0)
    lock = kernel.CreateMutexW(None, False, r"Global\MusicWorkbench.Navidrome.Maintenance.v1")
    exists = ctypes.get_last_error() == 183
    if not lock:
        raise MaintenanceBusy()
    try:
        if exists:
            raise MaintenanceBusy()
        yield
    finally:
        kernel.CloseHandle(lock)


def elevated(args):
    """No files or commands are accepted except the fixed action and fresh-install fields."""
    if len(args) != 5 or args[0] not in (
        "install",
        "local",
        "lan",
        "remove",
        "restart",
        "backup",
        "upgrade",
        "start",
        "stop",
    ):
        return 30
    try:
        if args[0] == "install" and args[4] != VERSION:
            return 30
        with exclusive():
            apply(*args)
        return 0
    except MaintenanceBusy:
        return 36
    except NetworkBlocked:
        return 37
    except Restored:
        return 34
    except RestoreFailed:
        return 35
    except PermissionError:
        return 31
    except (ValueError, Access):
        return 32
    except Exception:
        return 33


def binaries(app):
    return {name: digest(app / name) for name in HASHES}


def checked_install(path, port, music, data, app):
    # MSI expects NAME="value with spaces". A generic argv quoting routine
    # instead produces "NAME=value with spaces", which can trigger interactive
    # Windows Installer usage UI even for /qn. Use the native Unicode API.
    props = dict(
        MSI_INSTALLATIONDIRECTORY=str(app),
        ND_MUSICFOLDER=str(music),
        ND_DATAFOLDER=str(data),
        ND_PORT=str(valid_port(port)),
        REBOOT="ReallySuppress",
    )
    if any(re.search(r'["\r\n\x00]', value) for value in props.values()):
        raise Access("不支持的 MSI 目录")
    api = ctypes.WinDLL(str(system("msi.dll")))
    api.MsiSetInternalUI.argtypes = (wt.UINT, ctypes.c_void_p)
    api.MsiInstallProductW.argtypes = (wt.LPCWSTR, wt.LPCWSTR)
    previous = api.MsiSetInternalUI(2, None)
    try:
        result = api.MsiInstallProductW(str(path), " ".join(f'{k}="{v}"' for k, v in props.items()))
    finally:
        api.MsiSetInternalUI(previous, None)
    if result:
        raise Access(f"Windows Installer 未完成安装（{result}）")


def product_status(product):
    return registry(r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" + "\\" + product, "DisplayVersion")


def user_ids(app):
    users = json.loads(cli(app, "user", "list", "--format", "json"))
    if users is None:
        return set()
    if not isinstance(users, list):
        raise Access("无法核对服务端账号")
    return {(u["id"], bool(u.get("admin"))) for u in users}


def verify_new(app, record, original_users):
    health(record["port"], record["lan"])
    if user_ids(app) != original_users:
        raise Access("升级后账号核对失败")


def local_installer(path):
    return (
        path.is_absolute()
        and len(path.drive) == 2
        and ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 3
        and all(not os.path.isreserved(part) and part != ".." for part in path.parts[1:])
    )


def stash(source, target, entry):
    if (
        not local_installer(source)
        or source.name != entry["name"]
        or not regular(source)
        or source.resolve(strict=True) != source
        or source.stat().st_size != entry["size"]
    ):
        raise Access("需要已验证的 Windows x64 MSI")
    # A cancelled / corrupt copy must not leave a named MSI that blocks retries.
    stage = target.with_name(".mw-" + secrets.token_hex(12) + ".msi")
    try:
        with source.open("rb") as src, stage.open("xb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
        releases.verify(stage, entry)
        product = releases.inspect_msi(stage, entry["version"])
        stage.rename(target)
        return product
    finally:
        stage.unlink(missing_ok=True)


def upgrade(record, source, version):
    app, data, backups = layout()
    if releases.number(version) <= releases.number(record["version"]):
        raise Access("不允许相同版本或降级安装")
    # Do not accept a digest from a less privileged client.
    entry = releases.release(version)
    old_file = backups / releases.name(record["version"])
    releases.verify(old_file, record["asset"])
    if releases.inspect_msi(old_file, record["version"]) != record["product"]:
        raise Access("旧版安装器与本机记录不匹配")
    new_file = backups / entry["name"]
    if existing(new_file):
        if not regular(new_file):
            raise Access("安装器存储位置异常")
        releases.verify(new_file, entry)
        product = releases.inspect_msi(new_file, version)
    else:
        product = stash(Path(source), new_file, entry)
    if product == record["product"] or product_status(product):
        raise Access("发现重复的 Windows Installer 标识")
    db = data / "navidrome.db"
    if not regular(db) or shutil.disk_usage(backups).free < db.stat().st_size * 3 + 1024**3:
        raise Access("请检查数据库和可用于备份、回滚的磁盘空间")
    original_users = user_ids(app)
    ini = app / "navidrome.ini"
    before = ini.read_text("utf-8-sig")
    service("stop")
    try:
        snapshot = backup(record)
    except BaseException:
        service("start")
        raise
    try:
        checked_install(new_file, record["port"], record["music"], data, app)
        if product_status(product) != version or not regular(ini):
            raise Access("升级后服务登记异常")
        if ini.read_text("utf-8-sig") != before:
            service("stop")
            dump(ini, before, True)
            service("start")
        hashes = binaries(app)
        if version == VERSION and hashes != HASHES:
            raise Access("安装器展开后的文件不符合固定摘要")
        verify_new(app, record, original_users)
        save(dict(record, version=version, product=product, asset=entry, binaries=hashes))
        owned()
    except BaseException:
        try:
            if registry(SERVICE):
                service("stop")
            if product_status(product) == version:
                run("msiexec.exe", "/x", product, "/qn", "/norestart", timeout=600)
            # Preserve the failed database separately. Never open its migrated
            # schema with the old binary, even for the first automatic start.
            for suffix in ("", "-wal", "-shm", "-journal"):
                part = db.with_name(db.name + suffix)
                if existing(part):
                    if not regular(part):
                        raise Access("数据库位置不可信")
                    part.rename(snapshot / ("failed-" + part.name))
            (saved,) = [p for p in snapshot.glob("*.db") if not p.name.startswith("failed-")]
            if digest(saved) not in (snapshot / "SHA256.txt").read_text("utf-8").split():
                raise Access("备份校验失败")
            with saved.open("rb") as src, db.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            app.mkdir(exist_ok=True)
            safe_dir(app)
            dump(ini, before, True)
            if not product_status(record["product"]):
                checked_install(old_file, record["port"], record["music"], data, app)
            service("stop")
            dump(ini, before, True)
            owned_exe(app, record)
            check_database(saved)
            extra = ["-i"] if b"--integrity-check" in cli(app, "backup", "restore", "--help") else []
            cli(app, "backup", "restore", "-b", saved, "-f", *extra)
            service("start")
            health(record["port"], record["lan"])
            if user_ids(app) != original_users:
                raise Access("账号校验失败")
            save(record)
            owned()
        except BaseException as err:
            # If verification of the old service failed, avoid serving an
            # uncertain database. Keep both snapshots for manual recovery.
            try:
                if registry(SERVICE):
                    service("stop")
            except Exception:
                pass
            raise RestoreFailed(
                "服务器升级未完成，自动还原也未通过。已保留升级前备份，请勿继续覆盖。"
            ) from err
        raise Restored("新版本验证失败，已恢复旧服务、配置和数据库。") from None


class Restored(Exception):
    pass


class RestoreFailed(Exception):
    pass
