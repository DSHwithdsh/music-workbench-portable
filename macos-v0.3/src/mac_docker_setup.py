"""Prepare Docker Desktop for the local Apple Silicon download service."""
import hashlib
from http.client import HTTPException
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, HTTPSHandler, Request


BASE = "https://desktop.docker.com/mac/main/arm64/"
SIGNATURE = ('anchor apple generic and identifier "com.docker.docker" and '
             'certificate leaf[subject.OU] = "9BNSXJN65R" and '
             'certificate leaf[field.1.2.840.113635.100.6.1.13] exists')
ENGINE_TIMEOUT = 300


def find_desktop():
    for app in (Path("/Applications/Docker.app"), Path.home() / "Applications/Docker.app"):
        if (app / "Contents/Resources/bin/docker").is_file():
            return app
    return None


def find_cli():
    app = find_desktop()
    if app:
        return app / "Contents/Resources/bin/docker"
    for path in (Path.home() / ".docker/bin/docker", Path("/opt/homebrew/bin/docker"),
                 Path("/usr/local/bin/docker")):
        if path.is_file() and os.access(path, os.X_OK):
            return path
    found = shutil.which("docker")
    return Path(found) if found else None


def docker_command(cli, *args):
    """Always use a local Unix socket, including when the active context is remote."""
    desktop_socket = Path.home() / ".docker/run/docker.sock"
    socket = desktop_socket if desktop_socket.is_socket() else Path("/var/run/docker.sock")
    return [str(cli), "--host", "unix://" + str(socket), *map(str, args)]


def docker_env():
    env = os.environ.copy()
    app = find_desktop()
    if app:
        # Finder does not inherit the shell PATH that exposes Docker's credential helpers.
        bundle_bin = str(app / "Contents/Resources/bin")
        search_path = (env.get("PATH") or os.defpath).split(os.pathsep)
        env["PATH"] = os.pathsep.join([bundle_bin] + [path for path in search_path if path != bundle_bin])
    for key in ("DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_TLS", "DOCKER_TLS_VERIFY",
                "DOCKER_CERT_PATH", "DOCKER_API_VERSION"):
        env.pop(key, None)
    return env


def engine_ready(cli):
    if not cli:
        return False
    try:
        result = subprocess.run(docker_command(cli, "info", "--format", "{{.OSType}}/{{.Architecture}}"),
                                env=docker_env(), capture_output=True, text=True, timeout=7)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and result.stdout.strip() in {"linux/arm64", "linux/aarch64"}


def copy_command(installer_dmg=None):
    from mac_runtime import launch_executable
    args = [launch_executable()]
    if not getattr(sys, "frozen", False):
        args.append(str(Path(__file__).resolve().with_name("mac_entry.py")))
    args.append("--prepare-download-env")
    if installer_dmg:
        args.extend(["--docker-dmg", str(Path(installer_dmg).expanduser().absolute())])
    return shlex.join(args)


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise RuntimeError("已取消准备下载环境，可随时重试。")


class _OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc != "desktop.docker.com" or not url.path.startswith("/mac/main/arm64/"):
            raise RuntimeError("Docker 下载跳转到了非官方地址，已停止。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_dmg(path, progress, cancel):
    # Homebrew's OpenSSL path in a frozen app may be absent on a clean Mac.
    system_roots = Path("/etc/ssl/cert.pem")
    context = ssl.create_default_context(cafile=str(system_roots) if system_roots.is_file() else None)
    opener = build_opener(_OfficialRedirect(), HTTPSHandler(context=context))
    progress("正在从 Docker 官网读取 Apple Silicon 安装包校验值…")
    try:
        with opener.open(BASE + "checksums.txt", timeout=25) as response:
            checksum = response.read(8192).decode("ascii")
        match = re.search(r"(?im)^([a-f0-9]{64})[ \t]+\*?Docker\.dmg[ \t\r]*$", checksum)
        if not match:
            raise RuntimeError("Docker 官网未返回安装包校验值，请重试或选择已下载的 Docker.dmg。")
        expected = match.group(1).lower()
        req = Request(BASE + "Docker.dmg", headers={"Accept-Encoding": "identity"})
        sha = hashlib.sha256()
        received = 0
        with opener.open(req, timeout=40) as response, path.open("xb") as output:
            length = int(response.headers.get("Content-Length") or 0)
            last_update = 0.0
            while True:
                _check_cancel(cancel)
                block = response.read(1024 * 1024)
                if not block:
                    break
                received += len(block)
                output.write(block)
                sha.update(block)
                now = time.monotonic()
                if now - last_update >= 0.5:
                    label = f"{received / 1048576:.0f} MiB"
                    if length:
                        label += f" / {length / 1048576:.0f} MiB"
                    progress("正在下载 Docker Desktop · " + label)
                    last_update = now
        if not received or (length and length != received) or sha.hexdigest() != expected:
            raise RuntimeError("Docker.dmg 下载不完整或 SHA256 校验失败，请重试。")
    except (OSError, ValueError, HTTPException) as exc:
        raise RuntimeError("无法获取 Docker 安装包。请检查网络或选择已下载的 Docker.dmg。"
                           + f"（{exc}）") from exc


def _run(args, timeout=120):
    try:
        result = subprocess.run(list(map(str, args)), capture_output=True, text=True,
                                errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("系统操作失败或超时：" + Path(args[0]).name) from exc
    if result.returncode:
        raise RuntimeError((result.stderr.strip() or result.stdout.strip() or
                            f"{Path(args[0]).name} 返回 {result.returncode}")[-700:])
    return result.stdout


def _verify_app(app):
    installer = app / "Contents/MacOS/install"
    cli = app / "Contents/Resources/bin/docker"
    backend = app / "Contents/MacOS/com.docker.backend"
    if not all(item.is_file() and item.resolve().is_relative_to(app.resolve()) for item in (installer, cli, backend)):
        raise RuntimeError("镜像内缺少 Docker 官方安装器，请选择 Apple Silicon 版 Docker.dmg。")
    try:
        _run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "-R=" + SIGNATURE, app], 180)
        for binary in (cli, backend):
            description = _run(["/usr/bin/file", "-Lb", binary])
            if "Mach-O" not in description or not re.search(r"\barm64\b", description):
                raise RuntimeError(f"{binary.name} 缺少 ARM64 版本")
    except RuntimeError as exc:
        raise RuntimeError("Docker 官方签名或 ARM64 架构校验失败：" + str(exc)) from exc


# All privileged commands and paths inside the mount are fixed. Use a root-owned
# copy to prevent substitution of the user-owned image between checking and execution.
_ROOT_INSTALL = r'''set -eu
umask 077
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
stage=$(/usr/bin/mktemp -d /private/tmp/musicworkbench-docker.XXXXXXXX)
mount="$stage/volume"
/bin/mkdir "$mount"
mounted=0
cleanup() {
    if [ "$mounted" = 1 ]; then /usr/bin/hdiutil detach "$mount" >/dev/null || return 1; fi
    /bin/rm -f "$stage/verified.dmg"
    if [ -d "$mount" ]; then /bin/rmdir "$mount"; fi
    /bin/rmdir "$stage"
}
trap cleanup EXIT
/bin/cp "$1" "$stage/verified.dmg"
digest=$(/usr/bin/shasum -a 256 "$stage/verified.dmg")
[ "${digest%% *}" = "$2" ] || { echo "Docker.dmg changed during installation" >&2; exit 2; }
/usr/bin/hdiutil attach -readonly -nobrowse -noautoopen -mountpoint "$mount" "$stage/verified.dmg" >/dev/null
mounted=1
app="$mount/Docker.app"
/usr/bin/codesign --verify --deep --strict "-R=$3" "$app"
for binary in "$app/Contents/Resources/bin/docker" "$app/Contents/MacOS/com.docker.backend"; do
    /usr/bin/file -Lb "$binary" | /usr/bin/grep -Eq 'Mach-O.*arm64' || exit 3
done
installer="$app/Contents/MacOS/install"
while [ -L "$installer" ]; do
    link=$(/usr/bin/readlink "$installer")
    case "$link" in
        /*) installer="$link" ;;
        *) installer="${installer%/*}/$link" ;;
    esac
done
parent=$(cd -P "${installer%/*}" && pwd -P)
installer="$parent/${installer##*/}"
case "$installer" in "$mount"/Docker.app/*) ;; *) exit 3 ;; esac
"$app/Contents/MacOS/install"
'''


def _install_verified(image, digest, *, terminal):
    args = ["/bin/sh", "-c", _ROOT_INSTALL, "musicworkbench-installer", str(image), digest, SIGNATURE]
    if terminal and sys.stdin is not None and sys.stdin.isatty():
        result = subprocess.run(["/usr/bin/sudo", "--", *args], timeout=900)
        if result.returncode:
            raise RuntimeError("Docker 安装未完成。请查看终端提示后重试。")
    elif terminal and os.environ.get("CI") == "true":
        _run(["/usr/bin/sudo", "-n", "--", *args], 900)
    else:
        script = "on run argv\ndo shell script (item 1 of argv) with administrator privileges\nend run"
        _run(["/usr/bin/osascript", "-e", script, shlex.join(args)], 900)


def _install_dmg(image, progress=print, cancel=None, *, terminal=False):
    _check_cancel(cancel)
    image = Path(image).expanduser().resolve()
    if image.suffix.lower() != ".dmg" or not image.is_file():
        raise RuntimeError("请选择 Apple Silicon 版 Docker.dmg 文件。")
    progress("正在核验 Docker 安装包、开发者签名和 ARM64 架构…")
    with image.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    # An unexpected detach failure must never trigger recursive deletion into a mount.
    folder = Path(tempfile.mkdtemp(prefix="musicworkbench-docker-check-"))
    mount = folder / "volume"
    mount.mkdir()
    try:
        _check_cancel(cancel)
        _run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen",
              "-mountpoint", mount, image])
        try:
            _verify_app(mount / "Docker.app")
        finally:
            _run(["/usr/bin/hdiutil", "detach", mount], 90)
    finally:
        if not os.path.ismount(mount):
            if mount.exists():
                mount.rmdir()
            folder.rmdir()
    _check_cancel(cancel)
    progress("请按 macOS 提示授权安装 Docker Desktop。")
    _install_verified(image, digest, terminal=terminal)


def install_desktop(progress=print, cancel=None, *, installer_dmg=None, terminal=False):
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise RuntimeError("此安装功能需要 Apple Silicon Mac。")
    _check_cancel(cancel)
    if installer_dmg is not None:
        _install_dmg(installer_dmg, progress, cancel, terminal=terminal)
    else:
        with tempfile.TemporaryDirectory(prefix="musicworkbench-docker-download-") as directory:
            image = Path(directory) / "Docker.dmg"
            _download_dmg(image, progress, cancel)
            _install_dmg(image, progress, cancel, terminal=terminal)


def _open_desktop(app):
    _run(["/usr/bin/open", "-a", app], timeout=30)


def prepare_docker(progress=print, *, cancel=None, confirm_install=None, installer_dmg=None, terminal=False):
    """Return a ready local ARM64 Linux Docker CLI. Call on a background thread."""
    _check_cancel(cancel)
    cli = find_cli()
    if engine_ready(cli):
        progress("本机 Docker 引擎已就绪。")
        return cli
    app = find_desktop()
    if app is None:
        if confirm_install is not None and not confirm_install():
            raise RuntimeError("已取消安装 Docker Desktop。")
        install_desktop(progress, cancel, installer_dmg=installer_dmg, terminal=terminal)
        app = find_desktop()
        if app is None:
            raise RuntimeError("安装器已结束，但未找到 Docker.app。请检查“应用程序”文件夹。")
    _check_cancel(cancel)
    progress("正在打开 Docker Desktop。首次使用请在 Docker 窗口中确认条款，等待引擎启动…")
    _open_desktop(app)
    deadline = time.monotonic() + ENGINE_TIMEOUT
    event = cancel if cancel is not None else threading.Event()
    while time.monotonic() < deadline:
        _check_cancel(cancel)
        cli = find_cli()
        if engine_ready(cli):
            progress("本机 Docker 引擎已就绪。")
            return cli
        event.wait(2)
    raise RuntimeError("等待本机 ARM64 Docker 引擎超时。请打开 Docker Desktop 完成首次设置，显示运行中后重试。")
