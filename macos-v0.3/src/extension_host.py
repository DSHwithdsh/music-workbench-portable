"""macOS optional components. Executable bytes are pinned in the host, never extracted.

Only a user-enabled component starts a process. The process is a fault boundary,
not a security sandbox. Unreviewed third-party packages are not supported.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import types
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen
from mac_runtime import launch_executable
import uuid
import zipfile

import app_updater
from mac_vault import KeychainUnavailable, ScopedVault
from music_core import ROOT, Settings, atomic_json


NAVIDROME_SHA256 = "12fc1612502f52786206e97d258b5d903e06698ff6d34bf4d65c163208e2f80a"
NAVIDROME = dict(id="navidrome", version="1.2.0", platform="macos-arm64", api=1,
                  modules=["nd_api", "nd_files", "nd_release", "nd_service", "nd_deploy", "nd_manage",
                           "nd_trees", "nd_sftp", "nd_remote", "nd_sync", "nd_ai", "nd_mix", "nd_engine", "nd_worker"],
                  permissions=["archive:flac", "vault:profile", "library:read",
                               "target:create", "navidrome:connect", "playlist:write", "sync:confirm",
                               "server:user-launchagent", "assistant:pair", "ai:metadata-opt-in"])
MAX_PACKAGE = 512 * 1024
MAX_FRAME = 4 * 1024 * 1024
NAME = "mw-ext-{id}-{version}-{platform}.zip".format(**NAVIDROME)
TAG = f"v{app_updater.APP_VERSION}+macos"


def read_limit(path, limit=MAX_PACKAGE):
    with path.open("rb") as f:
        data = f.read(limit+1)
    if not data or len(data) > limit:
        raise ValueError("文件为空或超过限制")
    return data


def check_package(data):
    if len(data) > MAX_PACKAGE or hashlib.sha256(data).hexdigest() != NAVIDROME_SHA256:
        raise ValueError("扩展包与此版本内置的 SHA-256 不符，未安装")
    names = ["manifest.json", *(m+".py" for m in NAVIDROME["modules"])]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if z.namelist() != names or any(i.compress_type != zipfile.ZIP_STORED or
                                        i.file_size > MAX_PACKAGE or i.flag_bits & 1 for i in z.infolist()):
            raise ValueError("扩展包结构不合法")
        if json.loads(z.read("manifest.json")) != NAVIDROME:
            raise ValueError("扩展接口、系统或权限清单不匹配")
        return {m: compile(z.read(m+".py"), "navidrome/"+m+".py", "exec", dont_inherit=True)
                for m in NAVIDROME["modules"]}


def download_package():
    from mac_update import fetch
    escaped = quote(TAG, safe="")
    api = f"https://api.github.com/repos/{app_updater.REPOSITORY}/releases/tags/{escaped}"
    try:
        with urlopen(Request(api, headers={"User-Agent": "MusicWorkbench"}), timeout=12) as r:
            if r.geturl() != api:
                raise ValueError("组件来源不符")
            release = json.loads(r.read(1024**2))
    except HTTPError as e:
        if e.code == 404:
            raise ValueError("未找到对应的 Mac 发布页。可选择配套的本地扩展 ZIP。") from None
        raise
    if (not isinstance(release, dict) or release.get("tag_name") != TAG
            or release.get("prerelease") is not False or release.get("draft") is not False
            or not app_updater._mac_release(release)):
        raise ValueError("未找到相符的 Mac 正式版")

    def get(name, limit):
        items = [a for a in release["assets"] if isinstance(a, dict) and a.get("name") == name]
        if len(items) != 1:
            raise ValueError("缺少唯一的扩展文件或校验文件")
        item = items[0]
        url = item.get("browser_download_url")
        if (item.get("state") != "uploaded" or type(item.get("size")) is not int
                or not 0 < item["size"] <= limit
                or url not in (f"{app_updater.RELEASES}/download/{escaped}/{name}",
                               f"{app_updater.RELEASES}/download/{TAG}/{name}")):
            raise ValueError("官方仓库附件不完整")
        with fetch(url) as r:
            data = r.read(limit+1)
        if (len(data) != item["size"] or
                "sha256:"+hashlib.sha256(data).hexdigest() != item.get("digest")):
            raise ValueError("扩展文件与 GitHub 摘要不一致")
        return data

    if get(NAME+".sha256", 4096).decode("utf-8-sig").split() != [NAVIDROME_SHA256, NAME]:
        raise ValueError("扩展 SHA-256 核验未通过")
    data = get(NAME, MAX_PACKAGE)
    check_package(data)
    return data


def folder(path, create=False):
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("组件存储目录不能是链接")
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    return path


def identifier(key):
    if type(key) is not str or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("无效的连接标识")
    return key


class Store:
    def __init__(self, root=ROOT):
        self.root = Path(root).resolve()
        self.base = self.root/"data"/"extensions"/NAVIDROME["id"]
        self.package = self.base/"package.zip"
        self.enabled = self.base/"enabled.json"
        self.state = self.base/"state"
        self.auto = self.state/"automatic.json"
        self.vault = ScopedVault(NAVIDROME["id"], self.root)
        self.lock = threading.RLock()

    def prepare(self, create=False):
        path = self.root
        for name in self.base.relative_to(self.root).parts:
            path = folder(path/name, create)
        folder(self.state)
        for file in (self.enabled, self.package, self.auto):
            if file.is_symlink():
                raise ValueError("组件配置不能为链接")

    def active(self):
        if not self.enabled.is_file() or not self.package.is_file():
            return False
        self.prepare()
        return json.loads(read_limit(self.enabled, 1024)).get("digest") == NAVIDROME_SHA256

    def install(self, data):
        check_package(data)
        with self.lock:
            self.prepare(True)
            if self.active() and hashlib.sha256(read_limit(self.package)).hexdigest() == NAVIDROME_SHA256:
                raise ValueError("请先停用组件")
            temp = self.base/(uuid.uuid4().hex+".tmp")
            try:
                with temp.open("xb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                check_package(read_limit(temp))
                previous = self.base/(uuid.uuid4().hex+".old")
                existed = self.package.is_file()
                if existed:
                    with previous.open("xb") as old:
                        old.write(read_limit(self.package))
                        old.flush()
                        os.fsync(old.fileno())
                try:
                    os.replace(temp,self.package)
                except BaseException:
                    previous.unlink(missing_ok=True)
                    raise
                try:
                    check_package(read_limit(self.package))
                    self.enabled.unlink(missing_ok=True)
                except BaseException:
                    if existed:
                        os.replace(previous,self.package)
                    else:
                        self.package.unlink(missing_ok=True)
                    raise
                previous.unlink(missing_ok=True)
            finally:
                temp.unlink(missing_ok=True)

    def enable(self):
        with self.lock:
            self.prepare()
            check_package(read_limit(self.package))
            folder(self.state, True)
            atomic_json(self.enabled, dict(digest=NAVIDROME_SHA256))

    def disable(self, uninstall=False):
        with self.lock:
            self.prepare()
            self.enabled.unlink(missing_ok=True)
            if uninstall:
                self.package.unlink(missing_ok=True)

    def profile_dir(self, key, create=False):
        folder(self.state, create)
        return folder(self.state/identifier(key), create)

    def route(self):
        if not self.active() or not self.auto.is_file():
            return ""
        try:
            key = self.vault.open("0"*32, "automatic", json.loads(read_limit(self.auto, 4096)))
            if key and (self.profile_dir(key)/"connection.json").is_file():
                return key
        except (OSError, ValueError, TypeError):
            # A broken setting or a different Mac account cannot silently
            # select a new destination. Other profiles can still open.
            return ""
        return ""

    def set_route(self, key):
        if key:
            identifier(key)
        atomic_json(self.auto, self.vault.seal("0"*32, "automatic", key))

    def on_archive(self, local):
        """Capture the destination at task start, never pick a different destination later."""
        if not self.active() or not self.auto.is_file():
            return None
        # The UI and worker have separate lifetimes. One-time approval for
        # the worker does not authorize an unattended read in the UI process.
        # Do not prompt or fall back to another destination during a download.
        self.vault.unlock_existing(interactive=False)
        key = self.route()
        if not key:
            return None

        def publish(records):
            entries = [{"source": str(r["path"]), "sha": r["sha256"]} for r in records
                       if Path(r["path"]).suffix.casefold() == ".flac"]
            if not entries:
                return "本次没有 FLAC 成品，未发送到 Navidrome"
            with self.lock:
                if not self.active() or not (self.profile_dir(key)/"connection.json").is_file():
                    return "原目标已停用，未发送到 Navidrome"
                box = folder(self.profile_dir(key)/"inbox", True)
                for start in range(0, len(entries), 100):
                    event = uuid.uuid4().hex
                    packet = dict(schema=1, profile=key, local=str(local), entries=entries[start:start+100])
                    atomic_json(box/(event+".json"), self.vault.seal(key, "archive/"+event, packet),
                                exclusive=True)
            return f"已提交 {len(entries)} 首 FLAC 到 Navidrome 扩展队列"
        return publish


class Worker:
    """IPC never invokes Tk. Feed replies back via the main window's event loop."""
    def __init__(self, store, executable=None, *, authorize_keychain=False):
        if not store.active():
            raise ValueError("组件尚未启用")
        self.events = queue.Queue()
        self._out = queue.Queue(128)
        self._closed = False
        frozen = getattr(sys, "frozen", False) or executable is not None
        # Keep pipes private and never forward Apple, Docker or GitHub tokens.
        env = {k: os.environ[k] for k in ("HOME", "USER", "TMPDIR", "LANG", "LC_CTYPE") if k in os.environ}
        env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin", MUSIC_WORKBENCH_ROOT=str(store.root))
        if frozen:
            command = [str(executable or launch_executable())]
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        else:
            command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("mac_entry.py"))]
            env["MUSIC_WORKBENCH_FFMPEG"] = str(Settings().ffmpeg)
        self.proc = subprocess.Popen([*command, "--extension-worker"], cwd=store.root, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.writer = threading.Thread(target=self._write, daemon=True)
        self.reader.start()
        self.writer.start()
        self.send("hello", authorize_keychain=authorize_keychain)

    def send(self, op, **params):
        if self._closed or self.proc.poll() is not None:
            raise RuntimeError("扩展进程已停止，请重新启用")
        msg_id = uuid.uuid4().hex
        data = json.dumps(dict(id=msg_id, op=op, args=params), ensure_ascii=False).encode()+b"\n"
        if len(data) > MAX_FRAME:
            raise ValueError("选择过多，请分批发送")
        try:
            self._out.put_nowait(data)
        except queue.Full:
            raise RuntimeError("扩展繁忙，请稍后再试") from None
        return msg_id

    def _write(self):
        try:
            with self.proc.stdin as stream:
                while True:
                    msg = self._out.get()
                    if msg is None or self._closed:
                        return
                    stream.write(msg)
                    stream.flush()
                    del msg
        except OSError:
            pass

    def _read(self):
        try:
            with self.proc.stdout as stream:
                while True:
                    raw = stream.readline(MAX_FRAME+1)
                    if not raw or len(raw) > MAX_FRAME:
                        break
                    message = json.loads(raw)
                    if not isinstance(message, dict):
                        break
                    self.events.put(message)
        except (ValueError, OSError):
            pass
        finally:
            if not self._closed:
                self.events.put(dict(op="stopped", error="扩展进程已停止，队列已保留。请检查是否重复打开工作台。"))

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._out.put_nowait(None)
        except queue.Full:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            import signal
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait(timeout=3)
        self.reader.join(1)
        self.writer.join(1)


def _pipe(read):
    stream = sys.stdin if read else sys.stdout
    if stream is not None:
        return stream.buffer
    return os.fdopen(os.dup(0 if read else 1), "rb" if read else "wb")


def unlock_profiles(store, hello):
    # Skip all Keychain work for a fresh installation. The application never
    # silently creates a replacement key when an existing one is unavailable.
    existing = store.auto.is_file() or any(
        re.fullmatch("[0-9a-f]{32}", p.name) and not p.is_symlink() and (p/"connection.json").is_file()
        for p in store.state.iterdir())
    if not existing:
        return ""
    try:
        store.vault.unlock_existing(interactive=hello.get("args", {}).get("authorize_keychain") is True)
    except KeychainUnavailable as error:
        if error.status == -25300:
            return "missing"
        if error.status in (-25308, -25293, -128):
            return "authorization"
        return "unavailable"
    return ""


def run_worker():
    import fcntl
    os.umask(0o077)
    store = Store()
    if not store.active():
        return
    stream, output = _pipe(True), _pipe(False)
    hello = json.loads(stream.readline(MAX_FRAME+1))
    if hello.get("op") != "hello":
        return
    lock = store.state/"worker.lock"
    with os.fdopen(os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+b") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # No import from the install directory. Check the exact bytes we execute.
        modules = check_package(read_limit(store.package))
        blocked = unlock_profiles(store, hello)
        if blocked:
            # No connection, queue or automatic route is opened until the user
            # can unlock the original key. Only a reason code crosses the pipe.
            value = dict(profiles=[], auto="", unavailable={}, keychain=blocked)
            packet = dict(op="hello", id=hello["id"], value=value, error="")
            output.write(json.dumps(packet).encode("ascii")+b"\n")
            output.flush()
            return
        for name, code in modules.items():
            module = types.ModuleType(name)
            sys.modules[name] = module
            exec(code, vars(module))
        module.run(stream, output, hello, store, Settings().ffmpeg, MAX_FRAME)
