"""Independent WSL1 service setup. Never modifies an existing distribution."""
from __future__ import annotations

import argparse
import codecs
import ctypes
import getpass
import gzip
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import credentials_store
import uuid
from contextlib import suppress
from pathlib import Path


def resolve_root():
    override = os.environ.get("MUSIC_WORKBENCH_ROOT")
    if override:
        return Path(override).resolve()
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).resolve().parent
        return folder.parent if folder.name.lower() == "service-tools" else folder
    folder = Path(__file__).resolve().parent
    return folder.parent if folder.name == "source" else folder


ROOT = resolve_root()
PREFIX = "MusicWorkbench-Portable-"


def read_state(root=None):
    root = ROOT if root is None else Path(root)
    path = root / "service-runtime/service.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    identifier = data["id"]
    if not isinstance(identifier, str) or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError("服务记录 ID 无效，未执行 WSL 操作")
    if data["name"] != PREFIX + identifier[:12]:
        raise ValueError("服务名称不属于本便携版，未执行 WSL 操作")
    expected = (root / "service-runtime/distro").resolve()
    if Path(data["install_dir"]).resolve() != expected:
        raise ValueError("服务环境安装后移动过目录。请移回安装时的位置；主程序和转码仍可便携运行。")
    return data


def write_state(data):
    path = ROOT / "service-runtime/service.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def call(args, **kwargs):
    args = [str(a) for a in args]
    if os.name == "nt":
        args[0] = str(Path(os.environ["SystemRoot"]) / "System32" / args[0])
        if kwargs.get("capture_output") or os.environ.get("MW_EMBEDDED") == "1":
            kwargs.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    return subprocess.run(args, **kwargs)


def decode(data):
    if b"\x00" in data or data.startswith(b"\xff\xfe"):
        return data.decode("utf-16-le", "replace").lstrip("\ufeff")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # A UTF-16LE diagnostic consisting solely of CJK text may have no NUL bytes.
        wide = data.decode("utf-16-le", "replace")
        if any(token in wide for token in ("分发", "重启", "重新启动", "未启用", "子系统")):
            return wide
        return data.decode("oem" if os.name == "nt" else "utf-8", "replace")


def output(result):
    return decode(result.stdout) + "\n" + decode(result.stderr)


def probe(option):
    return call(["wsl.exe", *option], capture_output=True, stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=6)


def missing_feature(message):
    return any(token in message.casefold() for token in (
        "wsl_e_wsl_optional_component_required", "0x8007019e", "wsl_e_wsl1_not_supported",
        "wsl 1 is not supported", "wsl1 is not supported", "wsl1 不受支持",
        "不支持 wsl1", "is not installed", "has not been installed", "尚未安装适用于 linux",
        "未安装适用于 linux", "未启用"))


def _probe_message(result):
    message = output(result).casefold()
    if result.returncode and any(token in message for token in (
            "e_accessdenied", "status_access_denied", "0x80070005", "0xd0000022",
            "access is denied", "拒绝访问")):
        # A blocked caller cannot determine feature state. Do not offer DISM.
        raise PermissionError("Windows 拒绝访问 WSL。请用当前用户运行 wsl --list --verbose，"
                              "检查工作台的访问权限后重试。")
    return message


def list_distributions():
    try:
        result = probe(["--list", "--quiet"])
        message = _probe_message(result)
        if missing_feature(message):
            return 1, []
        if any(s in message for s in ("no installed distributions", "没有已安装的分发",
                                      "没有安装的分发", "未安装分发版", "wsl_e_default_distro_not_found")):
            return 0, []
        if result.returncode == 0:
            return 0, [line.strip() for line in decode(result.stdout).splitlines() if line.strip()]
        status = probe(["--status"])
        if missing_feature(_probe_message(status)):
            return 1, []
        if status.returncode == 0:
            return 0, []
        raise OSError(f"无法查询 WSL 状态（列表返回 {result.returncode}，状态返回 {status.returncode}）。"
                      "请检查 wsl --status 后重试。")
    except FileNotFoundError:
        return 1, []


def inspect_environment(root=None):
    ports = ports_ready()
    if ports:
        return {"status": "running" if len(ports) == 2 else "port_conflict", "ports": ports}
    try:
        state = read_state(root)
        code, names = list_distributions()
        if code:
            return {"status": "wsl_missing"}
        if state and state["name"].casefold() in {name.casefold() for name in names}:
            return {"status": "distro_ready"}
        install = Path(root or ROOT) / "service-runtime/distro"
        if install.exists() and any(install.iterdir()):
            raise ValueError("发行版未注册且服务目录非空，请检查 service-runtime。")
        return {"status": "wsl_ready"}
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "state_error", "detail": str(exc)}


def plan():
    return {"root": str(ROOT), "operation": "plan-only; no WSL or OS changes",
            "distro_name": PREFIX + "<new-random-id>",
            "install_dir": str(ROOT / "service-runtime/distro"),
            "rootfs": str(ROOT / "service/clean-rootfs.tar.gz"),
            "import": ["wsl.exe", "--import", PREFIX + "<new-random-id>", "<portable-root>/service-runtime/distro", "<portable-root>/service-runtime/<temporary>.tar", "--version", "1"],
            "existing_distributions": "never shutdown, convert, overwrite or unregister"}


REBOOT = ("请保存工作并手动重启 Windows。重启后重新打开 Music 工作台，点击「打开解密服务」"
          "或「下载」，工作台会自动导入随附的离线镜像，然后请登录自己的 Apple Music 账号。")
READY = "离线服务环境已就绪。请在 Music 工作台点击「打开解密服务」，登录自己的 Apple Music 账号。"


def notify(message, gui, error=False):
    print(message, flush=True)
    if gui:
        ctypes.windll.user32.MessageBoxW(None, message, "Music 工作台", 0x10 if error else 0x40)


def enable_feature():
    command = ["dism.exe", "/online", "/enable-feature",
               "/featurename:Microsoft-Windows-Subsystem-Linux", "/all", "/norestart"]
    if sys.getwindowsversion().build >= 22000:
        try:
            help_text = output(probe(["--help"]))
        except FileNotFoundError:
            help_text = ""
        if ("--no-distribution" in help_text and "--enable-wsl1" in help_text
                and list_distributions()[0]):
            command = ["wsl.exe", "--install", "--no-distribution", "--enable-wsl1"]
    result = call(command, capture_output=True, stdin=subprocess.DEVNULL)
    message = output(result).strip()
    if result.returncode == 3010:
        return 3010
    if result.returncode:
        raise RuntimeError(f"启用 WSL1 失败（{result.returncode}）\n{message}")
    if any(phrase in message.casefold() for phrase in ("no reboot is required", "no restart is required",
                                                      "不需要重启", "不需要重新启动")):
        return 0
    restart = ("reboot is required", "restart is required", "system is rebooted",
               "system is restarted", "需要重新启动", "需要重启", "重新启动系统后", "重新启动后")
    return 3010 if any(word in message.casefold() for word in restart) else 0


def elevated_feature(gui):
    # Wait for just the system change. WSL registrations belong to the original user.
    args = ["--enable-wsl", "--feature-only"]
    if gui:
        args.append("--gui")
    if not getattr(sys, "frozen", False):
        args.insert(0, str(Path(__file__).resolve()))
    env = dict(os.environ, MW_FEATURE_EXE=sys.executable, MW_FEATURE_ARGS=subprocess.list2cmdline(args))
    command = ("$ErrorActionPreference='Stop'; "
               "$p=Start-Process -FilePath $env:MW_FEATURE_EXE -ArgumentList $env:MW_FEATURE_ARGS "
               "-Verb RunAs -Wait -PassThru -WindowStyle Hidden; exit $p.ExitCode")
    return call(["WindowsPowerShell/v1.0/powershell.exe", "-NoProfile", "-NonInteractive",
                 "-Command", command], env=env).returncode


def enable_wsl(gui=False):
    code = enable_feature() if ctypes.windll.shell32.IsUserAnAdmin() else elevated_feature(gui)
    if code == 3010:
        notify(REBOOT, gui)
    elif code:
        raise RuntimeError(f"未能获得权限或启用 WSL1（{code}）。")
    elif setup(gui, allow_enable=False):
        notify(READY, gui)


def request_feature_setup(gui):
    message = "需要管理员权限启用 WSL1。现在继续吗？如需重启，请按随后提示手动操作。"
    if gui:
        accepted = ctypes.windll.user32.MessageBoxW(None, message, "Music 工作台", 0x24) == 6
    else:
        accepted = input(message + " [Y/N] ").strip().lower() == "y"
    if accepted:
        enable_wsl(gui)
    return False


def verify_archive():
    archive = ROOT / "service/clean-rootfs.tar.gz"
    manifest = json.loads((ROOT / "service/rootfs-manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256()
    with archive.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != manifest["sha256"]:
        raise RuntimeError("离线服务文件校验失败，请重新完整解压便携包")
    return archive


def setup(gui=False, allow_enable=True):
    print("Music 工作台：独立解密服务准备\n仅创建 MusicWorkbench-Portable-* 环境。", flush=True)
    state = read_state()
    code, names = list_distributions()
    if code:
        if allow_enable:
            return request_feature_setup(gui)
        raise RuntimeError("启用组件后 WSL 仍不可用，请检查 wsl --status。")
    names = {name.casefold() for name in names}
    if state and state["name"].casefold() in names:
        print("本便携版环境已存在，跳过安装。")
        return True
    if not state:
        identifier = uuid.uuid4().hex
        state = {"id": identifier, "name": PREFIX + identifier[:12],
                 "install_dir": str((ROOT / "service-runtime/distro").resolve())}
        if state["name"].casefold() in names:
            raise RuntimeError("服务名称已被占用，未覆盖现有环境")
    archive = verify_archive()
    runtime = ROOT / "service-runtime"
    install = Path(state["install_dir"])
    if install.exists() and any(install.iterdir()):
        raise RuntimeError("新环境目录非空但 WSL 未注册；保留现场，未覆盖。请检查 service-runtime。")
    runtime.mkdir(parents=True, exist_ok=True)
    # Windows releases this lock if the process exits during extraction or import.
    import msvcrt
    with (runtime / "setup.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("另一个窗口正在准备服务，请等待完成。") from exc
        if read_state() not in (None, state) or (install.exists() and any(install.iterdir())):
            raise RuntimeError("服务状态已改变，请刷新后重试。")
        write_state(state)
        created = not install.exists()
        install.mkdir(exist_ok=True)
        expanded = None
        imported = False
        try:
            with tempfile.NamedTemporaryFile(dir=runtime, suffix=".tar", delete=False) as dst:
                expanded = Path(dst.name)
                with gzip.open(archive, "rb") as src:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
            result = call(["wsl.exe", "--import", state["name"], install, expanded, "--version", "1"],
                          capture_output=True, stdin=subprocess.DEVNULL)
            imported = result.returncode == 0
        finally:
            if expanded:
                expanded.unlink(missing_ok=True)
            if created and not imported:
                with suppress(OSError):
                    install.rmdir()  # Only an empty directory can be removed.
    if not imported:
        message = output(result)
        if allow_enable and missing_feature(message):
            return request_feature_setup(gui)
        raise RuntimeError(f"离线镜像导入失败（{result.returncode}）\n{message}")
    check = call(["wsl.exe", "-d", state["name"], "-u", "root", "-e", "/bin/sh", "-c", "test -x /root/wrapper && test -x /root/rootfs/system/bin/main"])
    if check.returncode:
        raise RuntimeError("已导入，但 wrapper 文件检查失败；未启动登录")
    print("独立解密环境准备完成。")
    return True


def ports_ready():
    ports = []
    for port in (10020, 20020):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                ports.append(port)
        except OSError:
            pass
    return ports


def registered_here(state):
    """A reused distribution name alone does not establish ownership."""
    import winreg
    registry = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, registry) as distros:
        for index in range(winreg.QueryInfoKey(distros)[0]):
            with winreg.OpenKey(distros, winreg.EnumKey(distros, index)) as distro:
                name = winreg.QueryValueEx(distro, "DistributionName")[0]
                if name.casefold() == state["name"].casefold():
                    location = winreg.QueryValueEx(distro, "BasePath")[0]
                    return Path(location.removeprefix('\\\\?\\')).resolve() == Path(state["install_dir"]).resolve()
    return False


def stop(root=None, *, session=None):
    state = read_state(root)
    if state is None:
        return False
    code, names = list_distributions()
    if code:
        raise RuntimeError("无法核对 WSL 注册状态")
    name = state["name"]
    if name.casefold() not in {item.casefold() for item in names}:
        return False
    if not registered_here(state):
        raise ValueError("发行版注册路径与本工作台不符，未关闭服务")
    if session is not None:
        # Require every legacy wrapper or chroot service to carry our launch token.
        check = ('found=1; for p in /proc/[0-9]*; do '
                 'case "$(readlink "$p/exe")" in '
                 '/root/wrapper|/root/rootfs/system/bin/main|/system/bin/main) ;; *) continue ;; esac; '
                 'tr "\\000" "\\n" < "$p/environ" | grep -Fxq "MUSIC_WORKBENCH_SESSION=$1" || exit 1; '
                 'found=0; done; exit "$found"')
        running = probe(["--list", "--running", "--quiet"])
        if running.returncode or name.casefold() not in decode(running.stdout).casefold().splitlines():
            return False
        if probe(["-d", name, "-u", "root", "-e", "/bin/sh", "-c", check, "workbench", session]).returncode:
            return False
    result = probe(["--terminate", name])
    if result.returncode:
        raise RuntimeError("关闭独立解密服务失败：" + output(result))
    return True


def session_environment():
    env = os.environ.copy()
    key = "MUSIC_WORKBENCH_SESSION"
    entries = [item for item in env.get("WSLENV", "").split(":")
               if item and item.partition("/")[0].upper() != key]
    env["WSLENV"] = ":".join([*entries, key + "/u"])
    return env


# An imported WSL1 rootfs can contain empty regular files at device paths.
# Only replace those placeholders. Keep an existing usable node in place.
PREPARE_CHROOT = r"""set -eu
cd /root/rootfs
umask 077
mkdir -p data/data/com.apple.android.music/files/mpl_db
mkdir -p dev proc
mountpoint -q proc || mount -t proc proc proc
ensure_device() (
    path=dev/$1
    minor=$2
    if [ ! -L "$path" ] && [ -c "$path" ] && [ "$(stat -c '%t:%T' "$path")" = "1:$minor" ]; then
        exit 0
    fi
    if [ -L "$path" ] || { [ -e "$path" ] && { [ ! -f "$path" ] || [ -s "$path" ]; }; }; then
        echo "Unexpected device at /root/rootfs/$path" >&2
        exit 1
    fi
    tmp=$(mktemp -d dev/.workbench-device.XXXXXX)
    trap 'rm -f "$tmp/node"; rmdir "$tmp"' EXIT
    mknod -m 666 "$tmp/node" c 1 "$minor"
    mv -fT "$tmp/node" "$path"
)
ensure_device urandom 9
ensure_device null 3
if [ "$(head -c 1 dev/urandom | wc -c)" -ne 1 ]; then
    echo "Cannot read /root/rootfs/dev/urandom" >&2
    exit 1
fi
"""


def _remember_credentials_enabled(root=None):
    try:
        data = json.loads(((ROOT if root is None else Path(root)) / "settings.json").read_text(encoding="utf-8"))
        return bool(data.get("remember_service_credentials", True))
    except (OSError, ValueError, AttributeError):
        return True


def _prompt_credentials(gui):
    if gui:
        import tkinter as tk
        from tkinter import simpledialog
        window = tk.Tk()
        window.withdraw()
        try:
            user = simpledialog.askstring("Apple Music 登录", "Apple ID", parent=window)
            if not user:
                return
            password = simpledialog.askstring("Apple Music 登录", "密码", show="*", parent=window)
            if password is None:
                return
        finally:
            window.destroy()
    else:
        user = input("Apple ID: ").strip()
        password = getpass.getpass("密码（输入不显示）: ")
    if not user or not password:
        raise RuntimeError("账号或密码为空，未启动服务")
    return user, password


def _retry_login(gui):
    if gui:
        return ctypes.windll.user32.MessageBoxW(
            None, "使用已保存的登录信息启动失败，是否重新输入账号密码重试？", "Apple Music 登录", 0x24) == 6
    return bool(sys.stdin and sys.stdin.isatty() and
                input("是否重新输入 Apple ID 和密码重试？ [Y/N] ").strip().lower() in ("y", "yes"))


PROMPT = "__MW_PROMPT__:"
SERVICE_LOG = "__MW_LOG__:"
OTP_TYPE = r"(?:2fa|two[- ]?factor(?:\s+authentication)?|verification|security|one[- ]?time|otp)"
NON_OTP_CODE = re.compile(
    r"\b(?:postal|zip|area|promo|discount|coupon|country|error|status|exit|return|http|source|"
    r"currency|language|invite|referral)[\s-]+code\b", re.I)
OTP = re.compile(
    rf"(?:^|[:：>])\s*(?:(?:please\s+)?enter\s+(?:(?:your|the)\s+)?{OTP_TYPE}"
    rf"(?:\s*(?:code|password)(?:\s+(?:sent|from|to)\b[^:：>]*)?)?|"
    r"(?:please\s+)?enter\s+(?:(?:your|the)\s+)?(?:(?:[4-9]|10)[- ]digit|access)\s+code|"
    r"please\s+enter\s+(?:(?:your|the)\s+)?code(?:\s+(?:sent|from|to)\b[^:：>]*)?|"
    r"(?:请输入|输入)[^:：>]*?验证码)\s*[:：>?？]?\s*$|"
    rf"(?:\b{OTP_TYPE}\s*(?:code|password)|验证码)\s*[:：>]\s*$", re.I)
OTP_LOG = re.compile(r"https?://|\[(?:MediaPlatform|SVStoreServices|\+|\*)\]|HTTPRequest|URLRequest|正在启动服务", re.I)
OTP_PAUSE = 0.35


def is_otp_prompt(line):
    line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
    return not OTP_LOG.search(line) and not NON_OTP_CODE.search(line) and bool(OTP.search(line))


def embedded_response():
    line = sys.stdin.readline()
    if not line:
        return None
    try:
        data = json.loads(line)
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except ValueError:
        raise ValueError("无法读取登录对话框的响应") from None


def embedded_credentials():
    print(PROMPT + '{"kind":"credentials"}', flush=True)
    while True:
        response = embedded_response()
        if response is None:
            return
        # A delayed verification reply cannot answer an account dialog.
        if "code" in response or "request_id" in response:
            continue
        if response.get("cancel"):
            return
        break
    values = response.get("apple_id"), response.get("password")
    if not all(isinstance(v, str) and v and not any(c in v for c in "\r\n\0") for v in values):
        raise ValueError("请填写有效的账号与密码")
    return values


def bridge_service(process, secrets, ready=None):
    """Keep stdin usable even if the wrapper buffers its prompt or omits a newline."""
    cancelled = threading.Event()
    if ready is None:
        ready = threading.Event()
    output_lock = threading.Lock()
    active_request = None
    last_prompted = -1
    timer = None

    def close_prompt():
        # Caller holds output_lock so a close can never overtake its matching open.
        nonlocal active_request
        if active_request is not None:
            print(PROMPT + json.dumps({"kind": "2fa_closed", "request_id": active_request}), flush=True)
            active_request = None

    def authenticated():
        return ready.is_set() or len(ports_ready()) == 2

    def forward_input():
        try:
            while process.poll() is None:
                response = embedded_response()
                if response is None:
                    if not authenticated() and process.poll() is None:
                        cancelled.set()
                        process.terminate()
                    break
                request_id = response.get("request_id")
                with output_lock:
                    if type(request_id) is not int or active_request != request_id:
                        continue
                already_ready = authenticated()
                with output_lock:
                    if active_request != request_id:
                        continue
                    if already_ready or ready.is_set() or process.poll() is not None:
                        close_prompt()
                        continue
                    if response.get("cancel"):
                        close_prompt()
                        cancelled.set()
                        process.terminate()
                        break
                    code = response.get("code", "")
                    if isinstance(code, str) and re.fullmatch(r"[0-9]{4,10}", code):
                        process.stdin.write((code + "\n").encode("ascii"))
                        process.stdin.flush()
                        close_prompt()
        except (ValueError, OSError):
            if process.poll() is None:
                process.terminate()

    threading.Thread(target=forward_input, daemon=True).start()
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def cancel_timer():
        nonlocal timer
        with output_lock:
            if timer is not None:
                timer.cancel()
                timer = None

    def check_after_pause(candidate, line_number):
        nonlocal timer, last_prompted
        if not is_otp_prompt(candidate) or line_number == last_prompted or authenticated():
            return

        def emit():
            nonlocal last_prompted, active_request
            if authenticated():
                return
            with output_lock:
                # Output or EOF may have invalidated this timer during the port probe.
                if timer is scheduled and process.poll() is None and not ready.is_set():
                    close_prompt()
                    last_prompted = line_number
                    active_request = line_number + 1
                    print(PROMPT + json.dumps({"kind": "2fa", "request_id": active_request,
                                              "prompt": "请输入 Apple 验证码"}, ensure_ascii=False), flush=True)
                else:
                    return
            while not ready.wait(.25):
                with output_lock:
                    if active_request != line_number + 1 or process.poll() is not None:
                        return
            with output_lock:
                if active_request == line_number + 1:
                    close_prompt()

        scheduled = threading.Timer(OTP_PAUSE, emit)
        scheduled.daemon = True
        timer = scheduled
        scheduled.start()

    def log(line):
        from music_core import redact
        for secret in secrets:
            if secret:
                line = line.replace(secret, "***")
        line = re.sub(r"(?<!\d)\d{4,10}(?!\d)", "***", redact(line))
        if line.strip():
            with output_lock:
                print(SERVICE_LOG + line, flush=True)

    pending, line_number, ended_cr = "", 0, False
    try:
        while chunk := process.stdout.read1(4096):
            output = decoder.decode(chunk)
            if not output:
                continue
            if ended_cr:
                output = output.removeprefix("\n")
                ended_cr = False
            if not output:
                continue
            ended_cr = output.endswith("\r")
            cancel_timer()
            parts = re.split(r"\r+\n|[\r\n]", pending + output)
            for line in parts[:-1]:
                log(line)
                line_number += 1
            pending = parts[-1]
            # Only the last physical line in a burst can be waiting for input.
            candidate = pending or parts[-2]
            candidate_line = line_number if pending else line_number - 1
            with output_lock:
                if active_request is not None:
                    # An unrelated background diagnostic can arrive while input is pending.
                    same_line = active_request == candidate_line + 1
                    interactive = is_otp_prompt(candidate)
                    if (same_line and not interactive) or (not same_line and interactive):
                        close_prompt()
            check_after_pause(candidate, candidate_line)
        cancel_timer()
        log(pending + decoder.decode(b"", final=True))
        rc = process.wait()
        return None if cancelled.is_set() else rc
    finally:
        cancel_timer()
        with output_lock:
            close_prompt()
        if process.poll() is None:
            process.terminate()
            process.wait()
        process.stdin.close()
        process.stdout.close()


SESSION_DB = "/root/rootfs/data/data/com.apple.android.music/files/mpl_db/kvs.sqlitedb"


def request_account_change(root):
    marker = Path(root) / "service-runtime" / "account-change"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(uuid.uuid4().hex, encoding="ascii")


def has_account_session(name):
    result = probe(["-d", name, "-u", "root", "-e", "/bin/sh", "-c",
                    'test -f "$1" && test -s "$1"', "workbench", SESSION_DB])
    if result.returncode not in (0, 1):
        raise RuntimeError("无法检查现有登录会话，请检查 WSL 状态后重试。")
    return result.returncode == 0


def resume_account_session(name):
    print("正在尝试已有登录会话，等待服务就绪。", flush=True)
    wsl = str(Path(os.environ["SystemRoot"]) / "System32" / "wsl.exe")
    script = PREPARE_CHROOT + 'exec chroot /root/rootfs /system/bin/main -H 127.0.0.1'
    environment = session_environment()
    environment.setdefault("MUSIC_WORKBENCH_SESSION", uuid.uuid4().hex)
    process = subprocess.Popen([wsl, "-d", name, "-u", "root", "--cd", "/root", "-e", "/bin/sh", "-c", script],
                               env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    deadline = time.monotonic() + 75
    while process.poll() is None:
        if len(ports_ready()) == 2 and process.poll() is None:
            print("已有登录会话已恢复，服务就绪。", flush=True)
            process.wait()
            return True
        if time.monotonic() >= deadline:
            if stop(session=environment["MUSIC_WORKBENCH_SESSION"]):
                process.wait(timeout=10)
                return False
            raise RuntimeError("已有会话未在预期时间内就绪，请检查服务状态后再重试登录。")
        try:
            process.wait(timeout=.25)
        except subprocess.TimeoutExpired:
            pass
    if ports_ready():
        raise RuntimeError("已有会话退出后仍有服务端口被占用，请先检查服务状态。")
    return False


def start(gui=False, relogin=False, *, embedded=False):
    ports = ports_ready()
    if len(ports) == 2:
        print("端口已经就绪，使用现有服务；没有启动或改动其他环境。")
        return
    if ports:
        raise RuntimeError("10020/20020 中只有一个端口被占用，请先检查已有服务；未启动新服务")
    if not (setup(False, allow_enable=False) if embedded else setup(gui)):
        return
    state = read_state()
    change = ROOT / "service-runtime" / "account-change"
    requested_change = change.read_bytes() if change.exists() else None
    if not relogin and requested_change is None and has_account_session(state["name"]):
        if resume_account_session(state["name"]):
            return
        print("已有会话未能恢复，请重新登录。", flush=True)
        relogin = True
    credentials = None
    if not relogin and _remember_credentials_enabled(ROOT):
        credentials = credentials_store.load_credentials(ROOT)
    saved = credentials is not None
    if not saved:
        credentials = embedded_credentials() if embedded else _prompt_credentials(gui)
        if not credentials:
            return
    user, password = credentials
    del credentials
    hint = credentials_store.mask_apple_id(user)
    if saved:
        print(f"已读取本地加密保存的账号（{hint}），正在启动解密服务…")
    print("正在启动服务。验证码可在工作台中输入。" if embedded else
          "下载期间保持此窗口打开；验证码如有提示请在本窗口输入。Ctrl+C 可结束本便携版服务。", flush=True)
    wsl = str(Path(os.environ["SystemRoot"]) / "System32" / "wsl.exe")
    # WSL1 lacks the mount namespace used by /root/wrapper.
    script = PREPARE_CHROOT + 'exec chroot /root/rootfs /system/bin/main -H 127.0.0.1 -L "$1"'
    if embedded:
        # Some login builds read /dev/tty. util-linux script bridges that terminal
        # to our pipes; carry the credential as a literal argument, never shell code.
        script = PREPARE_CHROOT + """if command -v script >/dev/null 2>&1; then
    export MW_SERVICE_LOGIN="$1"
    exec script -q -e -f -c 'set -- "$MW_SERVICE_LOGIN"; unset MW_SERVICE_LOGIN; stty -echo; exec chroot /root/rootfs /system/bin/main -H 127.0.0.1 -L "$1"' /dev/null
fi
exec chroot /root/rootfs /system/bin/main -H 127.0.0.1 -L "$1"
"""
    args = [wsl, "-d", state["name"], "-u", "root", "--cd", "/root", "-e",
            "/bin/sh", "-c", script, "workbench", f"{user}:{password}"]
    finished = threading.Event()
    ready = threading.Event()

    def watch():
        nonlocal password
        try:
            while not finished.is_set() and process.poll() is None:
                if len(ports_ready()) == 2 and process.poll() is None:
                    ready.set()
                    if requested_change is not None and change.exists() and change.read_bytes() == requested_change:
                        change.unlink(missing_ok=True)
                    if password and not saved and _remember_credentials_enabled(ROOT):
                        credentials_store.save_credentials(ROOT, user, password)
                        print(f"已本地加密保存账号（{hint}），下次启动及版本更新后可直接使用。")
                    return
                finished.wait(0.25)
        except (OSError, ValueError):
            print("无法本地加密保存账号。")
        finally:
            password = ""

    try:
        pipes = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) if embedded else {}
        secrets = (user, password) if embedded else ()
        process = subprocess.Popen(args, env=session_environment(), **pipes)
    finally:
        args[-1] = "[not retained]"
    if saved or not _remember_credentials_enabled(ROOT):
        password = ""
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        rc = bridge_service(process, secrets, ready) if embedded else process.wait()
    except KeyboardInterrupt:
        print("本便携版服务已结束，其他 WSL 环境未受影响。")
        return
    finally:
        finished.set()
        watcher.join()
        password = ""
    if rc is not None and not ready.is_set() and len(ports_ready()) < 2:
        if saved and not embedded and _retry_login(gui):
            return start(gui=gui, relogin=True)
        raise RuntimeError(f"解密服务已退出（退出码 {rc}），请检查上方的账号密码、两步验证或网络提示后重试。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--clear-credentials", action="store_true")
    parser.add_argument("--relogin", action="store_true")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--embedded", action="store_true")
    parser.add_argument("--enable-wsl", action="store_true")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--feature-only", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    # Redirected logs must support Chinese on non-Chinese Windows hosts.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")
    if options.embedded:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    if options.plan or options.status:
        print(json.dumps(plan() if options.plan else inspect_environment(), ensure_ascii=True, indent=2))
        return 0
    try:
        if options.clear_credentials:
            credentials_store.clear_credentials(ROOT)
            request_account_change(ROOT)
            notify("本地保存的登录信息已清除。", options.gui)
            return 0
        if options.stop:
            stop()
            return 0
        if options.feature_only:
            if not options.enable_wsl or not ctypes.windll.shell32.IsUserAnAdmin():
                raise RuntimeError("启用组件需要管理员权限。")
            return enable_feature()
        if options.enable_wsl:
            enable_wsl(options.gui)
        elif options.embedded:
            start(relogin=options.relogin, embedded=True)
        elif options.start or options.relogin:
            start(options.gui, relogin=options.relogin)
        elif setup(options.gui):
            notify(READY, options.gui)
    except Exception as exc:
        notify(str(exc), options.gui, error=True)
        return 1
    finally:
        if not options.embedded and not options.clear_credentials and sys.stdin is not None and (options.start or (
                not options.stop and not options.gui and not options.feature_only and sys.stdin.isatty())):
            with suppress(EOFError, OSError, ValueError):
                input("\n按 Enter 关闭此窗口…")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
