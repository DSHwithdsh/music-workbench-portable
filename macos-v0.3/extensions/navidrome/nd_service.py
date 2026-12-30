"""An explicitly installed, per-user Navidrome LaunchAgent, independent of the app.

Only a deployment with an intact receipt, configuration, job and binary is
maintained. Imports and remote profiles never reach these functions. No sudo,
login credentials, external service control or automatic firewall changes.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import time
import tomllib

LABEL = "io.github.dshwithdsh.musicworkbench.navidrome"
HOME = Path.home()
ROOT = HOME / "Library/Application Support/MusicWorkbench Navidrome"
AGENT = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
DOMAIN = "gui/" + str(os.getuid())
SERVICE = DOMAIN + "/" + LABEL
APP = ROOT / "current"
PROGRAM = APP / "navidrome"
DATA = APP / "data"
CONFIG = APP / "navidrome.toml"
RECEIPT = APP / "install.json"
BACKUPS = ROOT / "backups"
LOG = ROOT / "navidrome.log"
LOCAL = "127.0.0.1"
PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin"
ENV = {"HOME": str(HOME), "PATH": PATH, "LANG": "en_US.UTF-8"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def valid_port(port):
    if not re.fullmatch("[0-9]{1,5}", str(port)) or not 1024 <= int(port) <= 65535:
        raise ValueError("端口应为 1024 到 65535 之间的整数")
    return int(port)


def private_address(value):
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError:
        raise ValueError("请输入这台 Mac 当前使用的局域网 IPv4 地址") from None
    if str(ip) != value or not any(ip in ipaddress.ip_network(net) for net in
                                   ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("仅支持手动指定的私网 IPv4 地址，不允许通配地址或公网地址")
    return value


def free_port(port, address=LOCAL):
    try:
        with socket.socket(socket.AF_INET) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((address, valid_port(port)))  # local identity/availability only, never listen
        return True
    except OSError:
        return False


def check_environment():
    if sys.platform != "darwin" or os.geteuid() == 0 or os.uname().machine != "arm64":
        raise ValueError("仅支持普通用户在 Apple Silicon Mac 上操作")
    if HOME.resolve() != HOME or HOME.stat().st_uid != os.getuid():
        raise ValueError("无法核对当前用户的主目录")


def checked(path, *, directory=False, private=True):
    st = path.lstat()
    if (path.resolve(strict=True) != path or st.st_uid != os.getuid()
            or (not stat.S_ISDIR(st.st_mode) if directory else not stat.S_ISREG(st.st_mode) or st.st_nlink != 1)
            or (private and st.st_mode & 0o077)):
        raise ValueError("服务文件、权限或所有者已改变，未执行操作")
    return path


def check_music(value):
    root = Path(value)
    if (not root.is_absolute() or root.anchor != "/" or not root.is_dir() or not os.access(root, os.R_OK | os.X_OK)
            or root.resolve(strict=True) != root or root.is_mount() or any(ord(c) < 32 for c in str(root))):
        raise ValueError("请指定已挂载且可读的独立音乐文件夹，不能使用整盘或链接")
    if root.is_relative_to("/Volumes") and not Path(*root.parts[:3]).is_mount():
        raise ValueError("曲库所在磁盘未挂载")
    if root in HOME.parents or root == HOME or any(root.is_relative_to(folder) for folder in
            (HOME/"Library", Path("/System"), Path("/Library"), Path("/Applications"), Path("/usr"),
             Path("/bin"), Path("/sbin"), Path("/etc"), Path("/private/etc"), Path("/private/var/db"))):
        raise ValueError("请选择个人音乐目录，不能选择主目录、应用或系统目录")
    return root


def write(path, data, *, new=False, mode=0o600):
    temp = path.with_name(".workbench-" + secrets.token_hex(12))
    try:
        with temp.open("xb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if new:
            os.link(temp, path)
        else:
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def receipt(record, target=RECEIPT):
    write(target, json.dumps(record, ensure_ascii=False, indent=2).encode())


@contextmanager
def exclusive():
    check_environment()
    checked(ROOT.parent, directory=True, private=False)
    file = ROOT.parent / (LABEL + ".lock")
    with os.fdopen(os.open(file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+b") as guard:
        checked(file)
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("本机服务器正在维护，请稍后再试") from None
        yield


def configuration(record, secret):
    entries = {
        "Address": record["address"], "Port": record["port"], "MusicFolder": record["music"],
        "DataFolder": str(DATA), "CacheFolder": str(ROOT/"cache"),
        "PasswordEncryptionKey": secret, "Subsonic.DefaultReportRealPath": True,
        "EnableInsightsCollector": False, "EnableExternalServices": False, "EnableSharing": False,
        "Backup.Path": str(ROOT/"scheduled"), "Backup.Schedule": "0 3 * * *", "Backup.Count": 7,
    }
    return "".join(f"{k} = {json.dumps(value, ensure_ascii=False)}\n" for k, value in entries.items()).encode()


def plist(record):
    # On removable volumes do not start a scanner against a missing mount on login.
    external = Path(record["music"]).is_relative_to("/Volumes")
    return plistlib.dumps(dict(
        Label=LABEL, WorkingDirectory=str(APP),
        ProgramArguments=[str(PROGRAM), "-n", "-c", str(CONFIG), "--address=" + record["address"],
                          "--port=" + str(record["port"]), "--musicfolder=" + record["music"],
                          "--datafolder=" + str(DATA)],
        RunAtLoad=not external, KeepAlive=False if external else dict(SuccessfulExit=False),
        ThrottleInterval=10, Umask=0o077,
        EnvironmentVariables=ENV, StandardOutPath=str(LOG), StandardErrorPath=str(LOG),
    ))


def launchctl(*args, allow_failure=False):
    result = subprocess.run(["/bin/launchctl", *args], stdin=subprocess.DEVNULL, env=ENV,
                            capture_output=True, timeout=45)
    if result.returncode and not allow_failure:
        raise ValueError("macOS 未完成用户服务操作，请检查登录项和后台运行权限")
    return result


def job():
    result = launchctl("print", SERVICE, allow_failure=True)
    if result.returncode:
        return None
    text = result.stdout.decode(errors="replace")
    # A job with our label but a different plist or executable is not ours.
    values = dict(re.findall(r"(?m)^\s*(program|path|pid) = ([^\r\n]+)$", text))
    if values.get("program") != str(PROGRAM) or values.get("path") != str(AGENT):
        raise ValueError("系统已有不同来源的同名服务，未接管")
    return int(values.get("pid", "0"))


def owned():
    check_environment()
    for d in (ROOT, APP, DATA, BACKUPS, ROOT/"cache", ROOT/"scheduled"):
        checked(d, directory=True)
    for p in (PROGRAM, CONFIG, RECEIPT, LOG):
        checked(p)
    record = json.loads(RECEIPT.read_bytes())
    if (record["schema"] != 1 or record["label"] != LABEL or record["uid"] != os.getuid()
            or valid_port(record["port"]) != record["port"]
            or not re.fullmatch(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}", record["version"])
            or not re.fullmatch("[a-f0-9]{32}", record["id"])
            or record["binary"] != digest(PROGRAM) or record["config"] != digest(CONFIG)):
        raise ValueError("本机部署记录、配置或服务器程序已变化，未执行操作")
    if record["address"] != LOCAL:
        private_address(record["address"])
    cfg = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    if configuration(record, cfg["PasswordEncryptionKey"]) != CONFIG.read_bytes():
        raise ValueError("服务配置与部署记录不一致")
    if os.path.lexists(AGENT):
        if checked(AGENT).read_bytes() != plist(record):
            raise ValueError("登录服务已被外部修改，未执行操作")
    elif job() is not None:
        raise ValueError("运行中的服务缺少本机部署文件")
    return record


def probe(port=4533, music=""):
    check_environment()
    port = valid_port(port)
    state = dict(program=str(PROGRAM), data=str(DATA), backups=str(BACKUPS), port=port,
                 owned=False, running=False, lan=False, music=music, url=f"http://{LOCAL}:{port}")
    if os.path.lexists(ROOT) or os.path.lexists(AGENT):
        try:
            record = owned()
            address, port = record["address"], record["port"]
            state.update(owned=True, deployment=record["id"], version=record["version"], running=bool(job()), port=port,
                         lan=address != LOCAL, music=record["music"], url=f"http://{address}:{port}",
                         external=Path(record["music"]).is_relative_to("/Volumes"))
        except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError):
            return dict(state, mode="blocked", detail="检测到旧数据或无法核对的服务，已保留原文件。请检查部署记录。")
        return dict(state, mode="existing", detail="已核对当前用户的本机部署记录。")
    if job() is not None or subprocess.run(["/usr/bin/pgrep", "-x", "navidrome"], capture_output=True,
                                            env=ENV, timeout=5).returncode == 0:
        return dict(state, mode="existing", detail="检测到已有的 Navidrome 进程，请使用「添加连接」。")
    if not free_port(port):
        other = next((p for p in range(4534, 4565) if free_port(p)), None)
        return dict(state, mode="busy", alternate=other, detail="端口已占用，请选择其他端口。")
    if music:
        state["music"] = str(check_music(music))
    if shutil.disk_usage(ROOT.parent).free < 1024**3:
        raise ValueError("系统盘可用空间不足 1 GiB")
    return dict(state, mode="new", detail="可以部署。服务使用当前用户权限，首次仅本机可访问。")


def health(record):
    expected = f'{record["address"]}:{record["port"]}'
    for _ in range(65):
        pid = job()
        if pid:
            client = http.client.HTTPConnection(record["address"], record["port"], timeout=1)
            try:
                client.request("GET", "/ping")
                with client.getresponse() as response:
                    if response.status == 200:
                        result = subprocess.run(["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid),
                                                 "-iTCP", "-sTCP:LISTEN", "-Fn"],
                                                env=ENV, capture_output=True, timeout=10)
                        if (not result.returncode and job() == pid
                                and re.findall(r"(?m)^n(.+)$", result.stdout.decode()) == [expected]):
                            return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                client.close()
        time.sleep(.4)
    raise ValueError("服务器未在指定地址就绪。请检查端口、音乐目录权限和后台项目")


def stop(record):
    if os.path.lexists(AGENT) and checked(AGENT).read_bytes() != plist(record):
        raise ValueError("登录服务与部署记录不符，未停止其他实例")
    pid = job()
    if pid is not None:
        launchctl("bootout", SERVICE)
        for _ in range(100):
            if job() is None and (not pid or not alive(pid)):
                break
            time.sleep(.2)
        else:
            raise ValueError("等待服务退出超时，未修改服务器数据")
    if os.path.lexists(AGENT):
        if checked(AGENT).read_bytes() != plist(record):
            raise ValueError("登录服务已改变")
        AGENT.unlink()


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def start(record):
    if record != owned():
        raise ValueError("本机服务记录已经变化")
    library = check_music(record["music"])
    if library.stat().st_ino != record["music_id"]:
        raise ValueError("音乐文件夹已更换，请先接回原来的曲库")
    if job() is not None:
        health(record)
        return
    if not free_port(record["port"], record["address"]):
        raise ValueError("指定的地址不可用或端口被占用")
    AGENT.parent.mkdir(mode=0o700, exist_ok=True)
    checked(AGENT.parent, directory=True, private=False)
    if not os.path.lexists(AGENT):
        write(AGENT, plist(record), new=True)
    try:
        launchctl("bootstrap", DOMAIN, str(AGENT))
        if library.is_relative_to("/Volumes"):
            launchctl("kickstart", SERVICE)
        health(record)
    except BaseException:
        stop(record)
        raise


def cli(*args):
    reply = subprocess.run([PROGRAM, "-n", "-c", CONFIG, "-l", "error", *args], env=ENV, cwd=APP,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
    if reply.returncode:
        raise ValueError("Navidrome 维护命令未完成，请检查服务日志和可用空间")
    return reply.stdout


def user_ids():
    users = json.loads(cli("user", "list", "--format", "json"))
    if users is None:
        return set()
    if not isinstance(users, list):
        raise ValueError("无法核对服务器账号")
    return {(u["id"], u.get("admin") is True) for u in users}


def check_database(file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size < 4096:
        raise ValueError("备份数据库不完整")
    db = sqlite3.connect(file.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("备份数据库完整性未通过")
    finally:
        db.close()


def backup(record):
    if job() is not None or owned() != record:
        raise ValueError("请先核对当前实例并停止服务")
    dest = BACKUPS / ("snapshot-" + time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(4))
    dest.mkdir(mode=0o700)
    cli("backup", "create", "-d", str(dest))
    db, = dest.glob("*.db")
    check_database(db)
    for path in (CONFIG, RECEIPT):
        write(dest/path.name, path.read_bytes(), new=True)
    files = (db, dest/CONFIG.name, dest/RECEIPT.name)
    write(dest/"SHA256.txt", "".join(digest(p)+"  "+p.name+"\n" for p in files).encode(), new=True)
    return dest


def put_program(target, package):
    data = Path(package["path"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != package["binary"]:
        raise ValueError("核验后服务器程序已变化，未执行")
    write(target, data, new=True, mode=0o700)
    result = subprocess.run([target, "--version"], env=ENV, capture_output=True, timeout=30)
    version = re.escape(package["version"].encode())
    if result.returncode or not re.search(rb"(?<![\d.])" + version + rb"(?![\d.])", result.stdout + result.stderr):
        raise ValueError("安装包内的版本与选择的版本不符")


def install(port, music, package):
    if probe(port, music)["mode"] != "new" or not music:
        raise ValueError("检测到其他安装或端口已占用，未执行部署")
    root = check_music(music)
    record = dict(schema=1, id=secrets.token_hex(16), label=LABEL, uid=os.getuid(), port=port,
                  address=LOCAL, music=str(root), music_id=root.stat().st_ino,
                  version=package["version"], binary=package["binary"])
    ROOT.mkdir(mode=0o700)
    try:
        for d in (APP, DATA, BACKUPS, ROOT/"cache", ROOT/"scheduled"):
            d.mkdir(mode=0o700)
        write(LOG, b"", new=True)
        put_program(PROGRAM, package)
        write(CONFIG, configuration(record, secrets.token_hex(32)), new=True)
        record["config"] = digest(CONFIG)
        receipt(record)
        start(record)
    except BaseException:
        # Only the new instance's private tree can move. Never remove data,
        # even when the official executable fails its first health check.
        if job() is None and not os.path.lexists(AGENT):
            ROOT.rename(ROOT.with_name(ROOT.name + ".incomplete-" + record["id"]))
        raise


def network(record, address):
    if address != LOCAL:
        private_address(address)
        if not any(admin for _, admin in user_ids()):
            raise ValueError("请先在本机网页创建首个管理员")
        if not free_port(record["port"], address):
            raise ValueError("该私网地址不在本机或端口被占用")
    if address == record["address"]:
        return
    old = CONFIG.read_bytes()
    changed = dict(record, address=address)
    secret = tomllib.loads(old.decode())["PasswordEncryptionKey"]
    new = configuration(changed, secret)
    changed["config"] = hashlib.sha256(new).hexdigest()
    try:
        write(CONFIG, new)
        receipt(changed)
        start(changed)
    except BaseException:
        # A failed switch back to loopback must never reopen a network listener.
        local = dict(record, address=LOCAL)
        write(CONFIG, configuration(local, secret))
        receipt(dict(local, config=digest(CONFIG)))
        raise


def verify_new(record, expected_users):
    health(record)
    if user_ids() != expected_users:
        raise ValueError("升级后账号核对失败")


def upgrade(record, package):
    version = package["version"]
    if tuple(map(int, version.split("."))) <= tuple(map(int, record["version"].split("."))):
        raise ValueError("只允许升级到更高版本")
    expected_users = user_ids()
    snapshot = backup(record)
    # Build a private copy of the cold database. The real server migrates the
    # copy, preserving the complete previous tree including any WAL files.
    size = 0
    for p in DATA.rglob("*"):
        if p.is_symlink() or p.stat().st_dev != DATA.stat().st_dev or not (p.is_dir() or p.is_file()):
            raise ValueError("数据库目录含链接、挂载点或特殊文件")
        if p.is_file():
            size += p.stat().st_size
    if shutil.disk_usage(ROOT).free < size + 512 * 1024**2:
        raise ValueError("系统盘空间不足，已保留备份和原版本")
    staged = snapshot / "candidate"
    staged.mkdir(mode=0o700)
    put_program(staged / PROGRAM.name, package)
    write(staged / CONFIG.name, CONFIG.read_bytes(), new=True)
    shutil.copytree(DATA, staged / DATA.name, symlinks=True)
    if any(p.is_symlink() for p in (staged / DATA.name).rglob("*")):
        raise ValueError("复制数据库时路径发生变化")
    updated = dict(record, binary=package["binary"], version=version)
    receipt(updated, staged / RECEIPT.name)
    if job() is not None or owned() != record:
        raise ValueError("升级前部署记录已变化")
    saved = snapshot / "previous"
    APP.rename(saved)
    switched = False
    try:
        staged.rename(APP)
        switched = True
        start(updated)
        verify_new(updated, expected_users)
    except BaseException as cause:
        try:
            if switched:
                stop(updated)
                APP.rename(snapshot/"failed")
            saved.rename(APP)
            start(record)
            health(record)
            if user_ids() != expected_users:
                raise ValueError("恢复后账号核对失败")
        except BaseException as failure:
            raise ValueError("自动恢复未通过。升级前备份仍在，请暂勿重试，检查备份文件夹。") from failure
        raise ValueError("升级验证未通过，已恢复旧版、配置和数据库。") from cause


def apply(action, port, *, music="", package=None, address="", expected_id=""):
    port = valid_port(port)
    with exclusive():
        if action == "install":
            return install(port, music, package)
        if action not in ("start", "stop", "restart", "backup", "remove", "upgrade", "lan", "local"):
            raise ValueError("未知的本机服务操作")
        record = owned()
        if record["port"] != port or (expected_id and record["id"] != expected_id):
            raise ValueError("服务器或端口已改变，请刷新")
        if action == "start":
            return start(record)
        if action == "lan":
            private_address(address)
            if address != record["address"] and not free_port(port, address):
                raise ValueError("请使用本机当前可用的私网地址和端口")
        running = job() is not None
        stop(record)
        if action == "stop":
            return
        try:
            if action == "restart":
                return start(record)
            if action == "upgrade":
                return upgrade(record, package)
            if action in ("local", "lan"):
                return network(record, LOCAL if action == "local" else private_address(address))
            snapshot = backup(record)
            if action == "remove":
                if owned() != record:
                    raise ValueError("备份后服务器已变化，未卸载")
                PROGRAM.unlink()
                RECEIPT.rename(snapshot/"uninstalled.json")
                return
            return snapshot
        finally:
            if RECEIPT.is_file() and action != "restart" and PROGRAM.is_file():
                current = owned()
                if running and job() is None:
                    # Even a full disk during rollback must not bring the old
                    # private-network listener back after "local only".
                    if action != "local" or current["address"] == LOCAL:
                        start(current)
                elif not running and job() is not None:
                    stop(current)
