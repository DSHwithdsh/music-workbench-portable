"""App-owned ARM64 Docker service; no credentials in Docker config or scripts."""
from contextlib import contextmanager
import argparse
import re
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile

from mac_runtime import ROOT, RESOURCES
from mac_docker_setup import docker_command, docker_env, find_cli

WRAPPER_SHA = "8de5da67e375038ff5a08761c71ccaf90ac5ec711a6d0924ba7328b5e116e0a6"
PREFIX = "musicworkbench-mac-"
LABEL = "org.musicworkbench.owner"
LEGACY_IMAGE = "musicworkbench-wrapper-arm64:" + WRAPPER_SHA[:12]
RUNTIME_LABEL = "org.musicworkbench.service-runtime"
RUNTIME_VERSION = "oci-v1"
IMAGE = LEGACY_IMAGE + "-" + RUNTIME_VERSION

OTP_TYPE = r"(?:2fa|two[- ]?factor(?:\s+authentication)?|verification|security|one[- ]?time|otp)"
NON_OTP_CODE = re.compile(
    r"\b(?:postal|zip|area|promo|discount|coupon|country|error|status|exit|return|http|source|"
    r"currency|language|invite|referral)[\s-]+code\b", re.I)
OTP_PROMPT = re.compile(
    rf"(?:^|[:：>])\s*(?:(?:please\s+)?enter\s+(?:(?:your|the)\s+)?{OTP_TYPE}"
    rf"(?:\s*(?:code|password)(?:\s+(?:sent|from|to)\b[^:：>]*)?)?|"
    r"(?:please\s+)?enter\s+(?:(?:your|the)\s+)?(?:(?:[4-9]|10)[- ]digit|access)\s+code|"
    r"please\s+enter\s+(?:(?:your|the)\s+)?code(?:\s+(?:sent|from|to)\b[^:：>]*)?|"
    r"(?:请输入|输入)[^:：>]*?验证码)\s*[:：>?？]?\s*$|"
    rf"(?:\b{OTP_TYPE}\s*(?:code|password)|验证码)\s*[:：>]\s*$", re.I)
OTP_LOG = re.compile(r"https?://|\[(?:MediaPlatform|SVStoreServices|\+|\*)\]|HTTPRequest|URLRequest|正在启动服务", re.I)
OTP_PAUSE = 0.35
MOUNT_DENIED = b"mount /dev/urandom failed: Operation not permitted"


class ServiceTerminalError(RuntimeError):
    """Expected attach exit, safe to display without a terminal transcript."""


class VerificationPromptError(RuntimeError):
    """A changed login prompt with a safe, user-facing message."""


def is_otp_prompt(line):
    if len(line) > 2048 or "\0" in line:
        return False
    line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
    return not OTP_LOG.search(line) and not NON_OTP_CODE.search(line) and bool(OTP_PROMPT.search(line))


def docker_binary():
    return find_cli() or Path("/Applications/Docker.app/Contents/Resources/bin/docker")


def call(*args, capture=True):
    command = docker_command(docker_binary(), *map(str, args))
    result = subprocess.run(command, env=docker_env(), capture_output=capture, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError("Docker 操作失败，请检查 Docker Desktop 是否启动：" + (result.stderr[-1500:] if capture else str(result.returncode)))
    return result


def read_state():
    path = ROOT / "service-runtime/service.json"
    if not path.exists():
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    identity = state.get("id", "")
    if len(identity) != 32 or any(c not in "0123456789abcdef" for c in identity) or state.get("name") != PREFIX + identity[:12]:
        raise ValueError("服务状态不属于本 Mac 工作台，未操作容器")
    return state


def ports():
    ready = []
    for port in (10020, 20020):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                ready.append(port)
        except OSError:
            pass
    return ready


def plan():
    return {"operation": "plan only; no Docker commands or service state writes", "platform": "linux/arm64",
            "image": IMAGE, "container": PREFIX + "<unique-id>",
            "host_ports": ["127.0.0.1:10020:10020", "127.0.0.1:20020:20020"],
            "account_storage": str(ROOT / "service-runtime/account"),
            "credentials": "entered inside interactive container; never passed as Docker environment, command arguments or log input",
            "other_containers": "never replaced, stopped or removed", "privileged": False,
            "macOS_runtime": "not yet verified"}


def unpack_wrapper(destination):
    archive = RESOURCES / "service/Wrapper.arm64.latest.zip"
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != WRAPPER_SHA:
            raise ValueError("ARM64 服务素材校验失败")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("服务构建目录必须为空")
    destination.mkdir(parents=True, exist_ok=True)
    symlinks = []
    with zipfile.ZipFile(archive) as source:
        for member in source.infolist():
            relative = PurePosixPath(member.filename)
            if relative.is_absolute() or ".." in relative.parts or "\\" in member.filename:
                raise ValueError("服务压缩包包含不安全路径")
            if not relative.parts or relative.parts[0] not in ("wrapper", "rootfs"):
                continue
            if str(relative).startswith("rootfs/data/") and not member.is_dir() and not member.filename.endswith(".gitkeep"):
                raise ValueError("服务素材意外包含账号文件，未继续")
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            mode = member.external_attr >> 16
            if member.is_dir():
                target.mkdir(exist_ok=True)
            elif mode & 0o170000 == 0o120000:
                link = source.read(member).decode("utf-8")
                # Android images use absolute /system links; retain inside image only.
                symlinks.append((link, target))
            else:
                target.write_bytes(source.read(member))
                target.chmod(mode & 0o777 or 0o644)
    # Install links last, so no archive member can write through an earlier link.
    for link, target in symlinks:
        if target.exists():
            raise ValueError("服务素材存在文件与链接路径冲突")
        os.symlink(link, target)
    (destination / "wrapper").chmod(0o755)
    for name in ("Dockerfile", "login.sh"):
        shutil.copy2(RESOURCES / "service" / name, destination / name)


def owned_container(state):
    result = subprocess.run(docker_command(docker_binary(), "container", "inspect", state["name"]),
                            env=docker_env(), capture_output=True, text=True)
    if result.returncode:
        # Confirm daemon availability; an inspect error alone is not proof of absence.
        call("info", "--format", "{{.ServerVersion}}")
        return None
    data = json.loads(result.stdout)[0]
    if data.get("Config", {}).get("Labels", {}).get(LABEL) != state["id"]:
        raise ValueError("同名容器不属于本工作台，未操作")
    return data


def prepare(*, progress=None, cancel=None):
    import fcntl
    progress = progress or (lambda message: print(message, flush=True))
    if not docker_binary().is_file():
        raise RuntimeError("请在工作台点击「一键准备下载环境」安装并启动 Docker Desktop。")
    call("info", "--format", "{{.ServerVersion}}")
    runtime = ROOT / "service-runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime / "prepare.lock").open("a+b") as lock:
        if cancel is None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            while not cancel.is_set():
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    cancel.wait(0.25)
            if cancel.is_set():
                raise RuntimeError("已取消准备下载环境。")
        return prepare_container(runtime, progress, cancel)


def save_state(runtime, state):
    staged = runtime / ("service-" + uuid.uuid4().hex + ".tmp")
    try:
        staged.write_text(json.dumps(state), encoding="utf-8")
        staged.replace(runtime / "service.json")
    finally:
        staged.unlink(missing_ok=True)


def prepare_container(runtime, progress, cancel):
    state = read_state()
    if state is None:
        identity = uuid.uuid4().hex
        state = {"id": identity, "name": PREFIX + identity[:12]}
        save_state(runtime, state)
    existing = owned_container(state)
    migration = False
    if existing is not None:
        config = existing["Config"]
        if config.get("Labels", {}).get(RUNTIME_LABEL) == RUNTIME_VERSION and config.get("Image") == IMAGE:
            return state
        if config.get("Image") != LEGACY_IMAGE or config.get("Labels", {}).get(RUNTIME_LABEL):
            raise ValueError("下载服务的镜像版本无法识别，已保留当前容器。")
        if existing["State"]["Running"]:
            raise RuntimeError("请先在工作台停止旧版下载服务，然后重新准备下载环境。")
        if not (runtime / "account").is_dir():
            raise RuntimeError("旧版账号目录不可用，请检查服务数据目录后重试。")
        # Keep the stopped legacy container and its receipt until its replacement is
        # ready. A deterministic ID recovers a completed docker create after interruption.
        identity = uuid.uuid5(uuid.UUID(hex=state["id"]), RUNTIME_VERSION).hex
        state = {"id": identity, "name": PREFIX + identity[:12]}
        candidate = owned_container(state)
        if candidate is not None:
            config = candidate["Config"]
            if config.get("Labels", {}).get(RUNTIME_LABEL) != RUNTIME_VERSION or config.get("Image") != IMAGE:
                raise ValueError("升级容器的镜像版本不符，已保留现有服务。")
            save_state(runtime, state)
            return state
        migration = True
        progress("正在升级下载服务，复用本机已有的账号目录…")
    image = subprocess.run(docker_command(docker_binary(), "image", "inspect", IMAGE), env=docker_env(), capture_output=True, text=True)
    if image.returncode == 0:
        labels = json.loads(image.stdout)[0].get("Config", {}).get("Labels", {})
        if labels.get("org.musicworkbench.wrapper-sha256") != WRAPPER_SHA or labels.get(RUNTIME_LABEL) != RUNTIME_VERSION:
            raise ValueError("同名镜像来源不符，未覆盖")
    else:
        progress("首次构建 ARM64 下载服务镜像，正在联网获取 Debian 基础镜像…")
        with tempfile.TemporaryDirectory(prefix="build-", dir=runtime) as folder:
            unpack_wrapper(Path(folder))
            args = ("build", "--platform", "linux/arm64", "--label", "org.musicworkbench.wrapper-sha256=" + WRAPPER_SHA,
                    "--label", RUNTIME_LABEL + "=" + RUNTIME_VERSION,
                    "-t", IMAGE, folder)
            if cancel is None:
                call(*args, capture=False)
            else:
                with tempfile.TemporaryFile() as output, subprocess.Popen(docker_command(docker_binary(), *args),
                        env=docker_env(), stdout=output, stderr=subprocess.STDOUT) as build:
                    while build.poll() is None:
                        if cancel.wait(0.25):
                            build.terminate()
                            try:
                                build.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                build.kill()
                            raise RuntimeError("已取消构建下载服务镜像。")
                    if build.returncode:
                        output.seek(max(0, output.tell() - 1500))
                        raise RuntimeError("构建下载服务镜像失败：" + output.read().decode("utf-8", "replace"))
    if cancel is not None and cancel.is_set():
        raise RuntimeError("已取消准备下载环境。")
    progress("正在创建本机下载服务容器…")
    account = runtime / "account"
    account.mkdir(exist_ok=True)
    account.chmod(0o700)
    call("create", "--platform", "linux/arm64", "-it", "--name", state["name"], "--label", LABEL + "=" + state["id"],
         "--label", RUNTIME_LABEL + "=" + RUNTIME_VERSION, "--log-driver", "none",
         "-p", "127.0.0.1:10020:10020", "-p", "127.0.0.1:20020:20020",
         "--mount", f"type=bind,source={account},target=/data",
         "--entrypoint", "/app/workbench-login.sh", IMAGE)
    if migration:
        save_state(runtime, state)
    return state


@contextmanager
def locked_session(path):
    # Serialize cancellation with Docker start and recording its instance identity.
    import fcntl
    with (path.parent / "launch.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            with path.open("r+", encoding="utf-8") as stream:
                yield stream
        else:
            yield None


def stop_session(path):
    stopped = release_session(path)
    wait_for_terminal_exit(path)
    return stopped


def release_session(path):
    with locked_session(path) as stream:
        receipt = stream.read() if stream is not None else ""
        stopped = False
        if receipt:
            instance = json.loads(receipt)
            if not isinstance(instance, list) or len(instance) != 2 or not all(isinstance(v, str) and v for v in instance):
                raise ValueError("启动记录无效，保留现有容器")
            stopped = stop(instance)
        # Revoking a pending launch under the same lock prevents a late Terminal open.
        path.unlink(missing_ok=True)
    return stopped


@contextmanager
def terminal_session(path):
    import fcntl
    lease_path = path.with_suffix(".terminal")
    lease = None
    try:
        with locked_session(path) as stream:
            if stream is not None:
                lease = lease_path.open("ab")
                try:
                    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    lease.close()
                    lease = None
        yield lease is not None
    finally:
        if lease is not None:
            lease.close()


def wait_for_terminal_exit(path):
    import fcntl
    lease_path = path.with_suffix(".terminal")
    try:
        lease = lease_path.open("rb")
    except FileNotFoundError:
        return
    with lease:
        deadline = time.monotonic() + 15
        while True:
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("登录终端仍在结束，请稍后重试。")
                time.sleep(.1)
        lease_path.unlink(missing_ok=True)


class LaunchCancellation:
    def __init__(self, session):
        self.session = session

    def is_set(self):
        return not self.session.is_file()

    def wait(self, timeout):
        if not self.is_set():
            time.sleep(timeout)
        return self.is_set()


def _fifo_identity(info):
    if stat.S_ISFIFO(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
        return info.st_dev, info.st_ino, info.st_ctime_ns


def pending_verification_prompt(session):
    try:
        return _fifo_identity(session.with_suffix(".otp").lstat())
    except FileNotFoundError:
        return None


def send_verification_code(session_path, code, *, expected_prompt=None):
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("请输入六位数字验证码。")
    if session_path is None:
        raise RuntimeError("请在启动服务的终端输入验证码。")
    path = Path(session_path)
    if path.parent != ROOT / "service-runtime" or not re.fullmatch(r"launch-[0-9a-f]{32}", path.name):
        raise ValueError("会话不属于当前工作台。")
    with locked_session(path) as stream:
        receipt = stream.read() if stream is not None else ""
        if not receipt:
            raise RuntimeError("当前会话尚未启动。")
        data = owned_container(read_state())
        if not data or not data["State"]["Running"] or json.loads(receipt) != [data["Id"], data["State"]["StartedAt"]]:
            raise RuntimeError("当前服务会话已结束。")
        if len(ports()) == 2:
            raise VerificationPromptError("下载服务已就绪，无需输入验证码。")
        try:
            fd = os.open(path.with_suffix(".otp"), os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        except OSError:
            raise RuntimeError("请等待服务终端显示验证码提示，也可以直接在该终端输入。") from None
        try:
            identity = _fifo_identity(os.fstat(fd))
            if not identity:
                raise RuntimeError("无效的会话输入通道。")
            if expected_prompt is not None and identity != expected_prompt:
                raise VerificationPromptError("验证码提示已更新，请按当前提示重新输入。")
            os.write(fd, code.encode("ascii") + b"\n")
        finally:
            os.close(fd)


def attach_with_terminal(session, container, *, cancelled=None):
    """Forward Terminal I/O without recording it. Offer GUI input only during an OTP prompt."""
    import pty
    import selectors
    import termios
    import tty
    from contextlib import ExitStack
    channel = session.with_suffix(".otp")
    terminal = sys.stdin.fileno()
    master, slave = pty.openpty()
    with ExitStack() as stack:
        stack.callback(os.close, master)
        stack.callback(os.close, slave)
        settings = termios.tcgetattr(terminal)
        stack.callback(termios.tcsetattr, terminal, termios.TCSADRAIN, settings)
        # Both input routes ultimately feed the same Docker attach terminal.
        termios.tcsetattr(slave, termios.TCSANOW, settings)
        tty.setraw(terminal)
        proc = subprocess.Popen(docker_command(docker_binary(), "attach", container), stdin=slave, stdout=slave,
                                stderr=slave, env=docker_env())
        def finish():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        stack.callback(finish)
        selector = stack.enter_context(selectors.DefaultSelector())
        selector.register(master, selectors.EVENT_READ)
        selector.register(terminal, selectors.EVENT_READ)
        reader = None
        pending_line = b""
        ended_cr = False
        line_number = 0
        prompt_line = None
        prompt_due = None
        mount_tail = b""
        mount_denied = False
        def close_prompt():
            nonlocal reader, prompt_due
            prompt_due = None
            if reader is not None:
                channel.unlink(missing_ok=True)
                selector.unregister(reader)
                os.close(reader)
                reader = None
        stack.callback(close_prompt)
        while True:
            if cancelled is not None and cancelled():
                return
            exited = proc.poll() is not None
            timeout = 0.3 if prompt_due is None else max(0, min(0.3, prompt_due - time.monotonic()))
            events = selector.select(timeout=0 if exited else timeout)
            if exited:
                # The child may have written a final diagnostic immediately before exit.
                events = [(key, mask) for key, mask in events if key.fd == master]
                if not events:
                    break
            for event, _ in events:
                if event.fd == master:
                    block = os.read(master, 4096)
                    if not block:
                        selector.unregister(master)
                        proc.wait()
                        break
                    sys.stdout.buffer.write(block)
                    sys.stdout.buffer.flush()
                    mount_chunk = mount_tail + block
                    mount_denied |= MOUNT_DENIED in mount_chunk
                    mount_tail = mount_chunk[-(len(MOUNT_DENIED) - 1):]
                    if ended_cr:
                        block = block.removeprefix(b"\n")
                    if not block:
                        continue
                    ended_cr = block.endswith(b"\r")
                    lines = re.split(rb"\r\n|[\r\n]", pending_line + block)
                    line_number += len(lines) - 1
                    pending_line = lines[-1]
                    candidate = pending_line or (lines[-2] if len(lines) > 1 else b"")
                    candidate_line = line_number if pending_line else line_number - 1
                    matches = is_otp_prompt(candidate.decode("utf-8", "replace"))
                    if not (matches and reader is not None and candidate_line == prompt_line):
                        close_prompt()
                        if matches:
                            prompt_line = candidate_line
                            prompt_due = time.monotonic() + OTP_PAUSE
                    if len(pending_line) > 8192:
                        pending_line = b"\0"  # Ignore the rest of an overlong diagnostic line.
                elif event.fd == terminal:
                    block = os.read(terminal, 4096)
                    if not block:
                        return
                    close_prompt()
                    pending_line = b""
                    os.write(master, block)
                elif reader is not None and event.fd == reader:
                    message = os.read(reader, 64)
                    close_prompt()
                    pending_line = b""
                    if re.fullmatch(rb"[0-9]{6}\n", message) and len(ports()) != 2:
                        os.write(master, message.rstrip() + b"\r")
            if prompt_due is not None and time.monotonic() >= prompt_due and proc.poll() is None:
                prompt_due = None
                if len(ports()) != 2:
                    os.mkfifo(channel, 0o600)
                    reader = os.open(channel, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
                    selector.register(reader, selectors.EVENT_READ)
        if proc.returncode:
            if mount_denied:
                raise ServiceTerminalError("下载服务启动失败。Docker 拒绝容器挂载 /dev/urandom。请回到工作台检查下载环境。")
            raise ServiceTerminalError(f"下载服务已退出（退出码 {proc.returncode}）。请查看上方的终端提示。")


def start(session=None):
    cancel = LaunchCancellation(session) if session is not None else None
    if cancel is not None and cancel.is_set():
        return
    ready = ports()
    if len(ready) == 2:
        print("端口已就绪，继续使用已有服务，未操作容器。")
        return
    if ready:
        raise ValueError("只有一个服务端口被占用，请先检查已有服务")
    try:
        state = prepare(cancel=cancel)
    except RuntimeError:
        if cancel is not None and cancel.is_set():
            return
        raise
    # Manual and GUI launches share the same lock, including before ports appear.
    manual = session is None
    if manual:
        session = ROOT / "service-runtime" / ("launch-" + uuid.uuid4().hex)
        session.touch(exist_ok=False)
    try:
        with locked_session(session) as stream:
            if stream is None:
                return
            data = owned_container(state)
            if data["State"]["Running"] or ports():
                return
            call("start", data["Id"])
            print("请在终端中完成登录；首次登录请输入 Apple ID 后按回车。", flush=True)
            data = owned_container(state)
            json.dump([data["Id"], data["State"]["StartedAt"]], stream)
            stream.flush()
        try:
            if sys.stdin.isatty() and sys.stdout.isatty():
                attach_with_terminal(session, data["Id"], cancelled=lambda: not session.exists())
            else:
                call("attach", data["Id"], capture=False)
        except KeyboardInterrupt:
            # The calling Terminal itself holds the lifetime lease.
            release_session(session)
        except ServiceTerminalError:
            with locked_session(session) as stream:
                if stream is not None:
                    raise
    finally:
        if manual:
            session.unlink(missing_ok=True)


def stop(instance=None):
    state = read_state()
    if state is None:
        print("没有本工作台的独立容器记录，未操作其他容器。")
        return
    data = owned_container(state)
    if data is not None and data["State"]["Running"]:
        if instance is not None and instance != [data["Id"], data["State"]["StartedAt"]]:
            return False
        call("stop", "--time", "10", data["Id"] if instance else state["name"])
        print("本工作台独立容器已停止；账号数据保留，其他容器未操作。")
        return True
    return False


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--session", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.plan:
        print(json.dumps(plan(), ensure_ascii=False, indent=2))
    elif args.stop:
        stop()
    elif args.setup:
        prepare()
    elif args.session:
        if not re.fullmatch(r"launch-[0-9a-f]{32}", args.session):
            parser.error("invalid launch session")
        path = ROOT / "service-runtime" / args.session
        with terminal_session(path) as active:
            if not active:
                return
            try:
                start_from_terminal(path)
            finally:
                # Preserve a running instance receipt if Terminal detached early.
                with locked_session(path) as stream:
                    if stream is not None:
                        receipt = stream.read()
                        data = owned_container(read_state()) if receipt else None
                        if not data or not data["State"]["Running"] or json.loads(receipt) != [
                                data["Id"], data["State"]["StartedAt"]]:
                            path.unlink()
                path.with_suffix(".command").unlink(missing_ok=True)
    else:
        start_from_terminal()


def start_from_terminal(session=None):
    try:
        start(session)
    except ServiceTerminalError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
