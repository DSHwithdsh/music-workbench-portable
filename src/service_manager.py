"""Independent WSL1 service setup. Never modifies an existing distribution."""
from __future__ import annotations

import argparse
import ctypes
import getpass
import gzip
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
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


def list_distributions():
    try:
        result = probe(["--list", "--quiet"])
        message = output(result).casefold()
        if missing_feature(message):
            return 1, []
        if any(s in message for s in ("no installed distributions", "没有已安装的分发",
                                      "没有安装的分发", "未安装分发版", "wsl_e_default_distro_not_found")):
            return 0, []
        if result.returncode == 0:
            return 0, [line.strip() for line in decode(result.stdout).splitlines() if line.strip()]
        status = probe(["--status"])
        if status.returncode == 0 and not missing_feature(output(status)):
            return 0, []
        return 1, []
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
               "-Verb RunAs -Wait -PassThru; exit $p.ExitCode")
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


def start(gui=False):
    ports = ports_ready()
    if len(ports) == 2:
        print("端口已经就绪，使用现有服务；没有启动或改动其他环境。")
        return
    if ports:
        raise RuntimeError("10020/20020 中只有一个端口被占用，请先检查已有服务；未启动新服务")
    if not setup(gui):
        return
    state = read_state()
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
    print("下载期间保持此窗口打开；验证码如有提示请在本窗口输入。Ctrl+C 可结束本便携版服务。")
    wsl = str(Path(os.environ["SystemRoot"]) / "System32" / "wsl.exe")
    # WSL1 lacks the mount namespace used by /root/wrapper.
    script = PREPARE_CHROOT + 'exec chroot /root/rootfs /system/bin/main -H 127.0.0.1 -L "$1"'
    args = [wsl, "-d", state["name"], "-u", "root", "--cd", "/root", "-e",
            "/bin/sh", "-c", script, "workbench", f"{user}:{password}"]
    try:
        process = subprocess.Popen(args, env=session_environment())
        password = ""
        args[-1] = "[not retained]"
        rc = process.wait()
        if rc != 0 and len(ports_ready()) < 2:
            raise RuntimeError(f"解密服务已退出（退出码 {rc}），请检查上方的账号密码、两步验证或网络提示后重试。")
    except KeyboardInterrupt:
        # The foreground WSL client also receives the console interrupt.
        print("本便携版服务已结束，其他 WSL 环境未受影响。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--start", action="store_true")
    parser.add_argument("--enable-wsl", action="store_true")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--feature-only", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.plan or options.status:
        print(json.dumps(plan() if options.plan else inspect_environment(), ensure_ascii=True, indent=2))
        return 0
    try:
        if options.stop:
            stop()
            return 0
        if options.feature_only:
            if not options.enable_wsl or not ctypes.windll.shell32.IsUserAnAdmin():
                raise RuntimeError("启用组件需要管理员权限。")
            return enable_feature()
        if options.enable_wsl:
            enable_wsl(options.gui)
        elif options.start:
            start(options.gui)
        elif setup(options.gui):
            notify(READY, options.gui)
    except Exception as exc:
        notify(str(exc), options.gui, error=True)
        return 1
    finally:
        if sys.stdin is not None and (options.start or (
                not options.stop and not options.gui and not options.feature_only and sys.stdin.isatty())):
            with suppress(EOFError, OSError, ValueError):
                input("\n按 Enter 关闭此窗口…")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
