"""Windows optional components. Verify host-pinned or trusted release bytes without extraction.

Only a user-enabled component starts a process. The process is a fault boundary,
not a security sandbox. Unreviewed third-party packages are not supported.
"""
import base64
from collections import Counter
from contextlib import ExitStack, contextmanager, suppress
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
from urllib.request import Request
import uuid
import zipfile

import app_updater
from credentials_store import _crypt
from music_core import ROOT, Settings, atomic_json


NAVIDROME_SHA256 = "0e20d9e84ae9d307150b2e8219374724f31318dd2e8093955996ca4ee1c27998"
NAVIDROME = dict(id="navidrome", version="1.2.1", platform="windows-x64", api=1,
                  modules=["nd_api", "nd_files", "nd_release", "nd_service", "nd_deploy", "nd_manage",
                           "nd_trees", "nd_sftp", "nd_remote", "nd_sync", "nd_ai", "nd_mix", "nd_engine", "nd_worker"],
                  permissions=["archive:flac", "vault:profile", "library:read",
                               "target:create", "navidrome:connect", "playlist:write", "sync:confirm",
                               "server:local-uac", "assistant:pair", "ai:metadata-opt-in"])
ALLOWED_PERMISSIONS = frozenset(NAVIDROME["permissions"])
MIN_VERSION = (1, 2, 0)
STANDALONE_TAG_RE = re.compile(r"^ext-navidrome-v(\d+\.\d+\.\d+)\+windows$")
MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_PACKAGE = 512 * 1024
MAX_FRAME = 4 * 1024 * 1024
NAME = "mw-ext-{id}-{version}-{platform}.zip".format(**NAVIDROME)
TAG = f"v{app_updater.APP_VERSION}+windows"


def read_limit(path, limit=MAX_PACKAGE):
    with path.open("rb") as f:
        data = f.read(limit+1)
    if not data or len(data) > limit:
        raise ValueError("文件为空或超过限制")
    return data


def parse_version(text: str) -> tuple[int, int, int]:
    if isinstance(text, str) and re.fullmatch(r"\d+\.\d+\.\d+", text):
        try:
            major, minor, patch = map(int, text.split("."))
            return major, minor, patch
        except ValueError:
            pass
    raise ValueError("扩展版本号无效")


def check_package(data, expected_digest=None, *, expected_version=None):
    digest = expected_digest or NAVIDROME_SHA256
    if (len(data) > MAX_PACKAGE or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or hashlib.sha256(data).hexdigest() != digest):
        raise ValueError("扩展包与预期的 SHA-256 不符，未安装")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if not names or names[0] != "manifest.json" or any(
                i.compress_type != zipfile.ZIP_STORED or i.file_size > MAX_PACKAGE or i.flag_bits & 1
                for i in z.infolist()):
            raise ValueError("扩展包结构不合法")
        manifest = json.loads(z.read("manifest.json"))
        if (not isinstance(manifest, dict) or manifest.keys() != NAVIDROME.keys()
                or manifest["id"] != NAVIDROME["id"] or manifest["platform"] != NAVIDROME["platform"]
                or type(manifest["api"]) is not int or manifest["api"] != 1):
            raise ValueError("扩展接口、系统或权限清单不匹配")
        if (parse_version(manifest["version"]) < MIN_VERSION
                or expected_version is not None and manifest["version"] != expected_version):
            raise ValueError("扩展版本不匹配")
        permissions = manifest["permissions"]
        if (not isinstance(permissions, list) or not all(isinstance(p, str) for p in permissions)
                or not set(permissions) <= ALLOWED_PERMISSIONS):
            raise ValueError("扩展权限清单不匹配")
        modules = manifest["modules"]
        if (not isinstance(modules, list) or "nd_worker" not in modules
                or not all(isinstance(m, str) and MODULE_NAME_RE.fullmatch(m) for m in modules)
                or len(set(modules)) != len(modules)
                or names != ["manifest.json", *(m+".py" for m in modules)]):
            raise ValueError("扩展模块清单不匹配")
        return {m: compile(z.read(m+".py"), "navidrome/"+m+".py", "exec", dont_inherit=True)
                for m in modules}


def download_package():
    import windows_update
    escaped = quote(TAG, safe="")
    api = f"https://api.github.com/repos/{app_updater.REPOSITORY}/releases/tags/{escaped}"
    try:
        with windows_update.urlopen(Request(api, headers={"User-Agent": "MusicWorkbench"}), timeout=12) as r:
            if r.geturl() != api:
                raise ValueError("组件来源不符")
            release = json.loads(r.read(1024**2))
    except HTTPError as e:
        if e.code == 404:
            raise ValueError("未找到对应的 Windows 发布页。可选择配套的本地扩展 ZIP。") from None
        raise
    if (not isinstance(release, dict) or release.get("tag_name") != TAG
            or release.get("prerelease") is not False or release.get("draft") is not False
            or not app_updater._windows_release(release)):
        raise ValueError("未找到相符的 Windows 正式版")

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
        with windows_update.urlopen(Request(url, headers={"User-Agent": "MusicWorkbench"}), timeout=18) as r:
            if not windows_update.trusted(r.geturl()):
                raise ValueError("附件下载地址不可信")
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


def _verified_asset(release, tag, name, limit):
    import windows_update
    items = [a for a in release["assets"] if isinstance(a, dict) and a.get("name") == name]
    if len(items) != 1:
        raise ValueError("缺少唯一的扩展文件或校验文件")
    item = items[0]
    url = item.get("browser_download_url")
    if (item.get("state") != "uploaded" or type(item.get("size")) is not int
            or not 0 < item["size"] <= limit
            or url not in (f"{app_updater.RELEASES}/download/{quote(tag, safe='')}/{name}",
                           f"{app_updater.RELEASES}/download/{tag}/{name}")):
        raise ValueError("官方仓库附件不完整")
    with windows_update.urlopen(Request(url, headers={"User-Agent": "MusicWorkbench"}), timeout=18) as r:
        if not windows_update.trusted(r.geturl()):
            raise ValueError("附件下载地址不可信")
        data = r.read(limit+1)
    if len(data) != item["size"] or "sha256:"+hashlib.sha256(data).hexdigest() != item.get("digest"):
        raise ValueError("扩展文件与 GitHub 摘要不一致")
    return data


def _latest_release_candidate(min_version):
    import windows_update
    floor = parse_version(min_version)
    api = f"https://api.github.com/repos/{app_updater.REPOSITORY}/releases?per_page=20"
    with windows_update.urlopen(Request(api, headers={"User-Agent": "MusicWorkbench"}), timeout=12) as r:
        if r.geturl() != api:
            raise ValueError("组件来源不符")
        releases = json.loads(r.read(2 * 1024**2))
    if not isinstance(releases, list):
        raise ValueError("组件发布列表无效")

    best = None
    best_key = None
    for release in releases:
        if (not isinstance(release, dict) or release.get("draft") is not False
                or release.get("prerelease") is not False or not isinstance(release.get("assets"), list)):
            continue
        tag = release.get("tag_name")
        if not isinstance(tag, str):
            continue
        standalone = STANDALONE_TAG_RE.fullmatch(tag)
        if not standalone and not (tag == TAG and app_updater._windows_release(release)):
            continue
        counts = Counter(a["name"] for a in release["assets"]
                         if isinstance(a, dict) and isinstance(a.get("name"), str))
        for name, count in counts.items():
            match = re.fullmatch(r"mw-ext-navidrome-(\d+\.\d+\.\d+)-windows-x64\.zip", name)
            if not match or count != 1 or counts[name+".sha256"] != 1:
                continue
            ver = match[1]
            if standalone and ver != standalone[1]:
                continue
            key = (parse_version(ver), bool(standalone))
            if key[0] >= floor and (best_key is None or key > best_key):
                best_key = key
                best = dict(version=ver, tag=tag, release=release, name=name)
    return best


def check_component_update(installed_version=None):
    cur = installed_version or NAVIDROME["version"]
    cand = _latest_release_candidate(cur)
    if cand and parse_version(cand["version"]) > parse_version(cur):
        return dict(available=True, version=cand["version"], current=cur, tag=cand["tag"],
                    notes=str(cand["release"].get("body") or "")[:400])
    return dict(available=False, version=cur, current=cur, tag="", notes="")


def download_latest_package(min_version=None):
    cand = _latest_release_candidate(min_version or NAVIDROME["version"])
    if cand is None:
        raise ValueError("未找到可用的 Navidrome 组件正式包。")
    release, tag, name, ver = cand["release"], cand["tag"], cand["name"], cand["version"]
    sidecar = _verified_asset(release, tag, name+".sha256", 4096).decode("utf-8-sig").split()
    if len(sidecar) != 2 or sidecar[1] != name or not re.fullmatch(r"[a-f0-9]{64}", sidecar[0]):
        raise ValueError("扩展 SHA-256 核验未通过")
    sha = sidecar[0]
    data = _verified_asset(release, tag, name, MAX_PACKAGE)
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("扩展 SHA-256 核验未通过")
    check_package(data, sha, expected_version=ver)
    return dict(data=data, version=ver, digest=sha, tag=tag)


def folder(path, create=False):
    if path.is_symlink() or path.is_junction() or path.resolve() != path:
        raise ValueError("组件存储目录不能是链接")
    if create:
        path.mkdir(exist_ok=True)
    return path


def identifier(key):
    if type(key) is not str or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("无效的连接标识")
    return key


class ScopedVault:
    """Bind each encrypted record to this component, profile, purpose and record ID."""
    def __init__(self, component):
        self.prefix = b"MusicWorkbench:1:"+component.encode("ascii")+b":"

    def seal(self, key, purpose, value):
        entropy = self.prefix+identifier(key).encode()+b":"+purpose.encode("ascii")
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        return base64.b64encode(_crypt(raw, encrypt=True, entropy_bytes=entropy)).decode("ascii")

    def open(self, key, purpose, value):
        entropy = self.prefix+identifier(key).encode()+b":"+purpose.encode("ascii")
        data = base64.b64decode(value, validate=True)
        return json.loads(_crypt(data, encrypt=False, entropy_bytes=entropy))


@contextmanager
def _replace_file(path, data, limit):
    """Keep a same-directory backup until all files in the install have been verified."""
    temp = path.with_name(uuid.uuid4().hex+".tmp")
    backup = temp.with_suffix(".old")
    existed = path.is_file()
    try:
        with temp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if existed:
            with backup.open("xb") as old:
                old.write(read_limit(path, limit))
                old.flush()
                os.fsync(old.fileno())
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
        raise
    try:
        yield
    except BaseException:
        if existed:
            os.replace(backup, path)
        else:
            path.unlink(missing_ok=True)
        raise
    else:
        # Cleanup after commit must not trigger a partial rollback of the other file.
        if existed:
            with suppress(OSError):
                backup.unlink(missing_ok=True)


class Store:
    def __init__(self, root=ROOT):
        self.root = Path(root).resolve()
        self.base = self.root/"data"/"extensions"/NAVIDROME["id"]
        self.package = self.base/"package.zip"
        self.trust = self.base/"trust.json"
        self.enabled = self.base/"enabled.json"
        self.state = self.base/"state"
        self.auto = self.state/"automatic.json"
        self.vault = ScopedVault(NAVIDROME["id"])
        self.lock = threading.RLock()

    def prepare(self, create=False):
        path = self.root
        for name in self.base.relative_to(self.root).parts:
            path = folder(path/name, create)
        folder(self.state)
        for file in (self.enabled, self.package, self.trust, self.auto):
            if file.is_symlink() or file.is_junction():
                raise ValueError("组件配置不能为链接")

    def _read_trust(self):
        return self.vault.open("0"*32, "package-trust", json.loads(read_limit(self.trust, 4096)))

    def expected(self) -> tuple[str, str]:
        try:
            if self.trust.is_file() and not self.trust.is_symlink() and not self.trust.is_junction():
                self.prepare()
                record = self._read_trust()
                if isinstance(record, dict):
                    version, digest = record.get("version"), record.get("digest")
                    if (parse_version(version) >= parse_version(NAVIDROME["version"])
                            and isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest)):
                        return version, digest
        except (OSError, ValueError, TypeError, RecursionError):
            pass
        return NAVIDROME["version"], NAVIDROME_SHA256

    def installed_version(self) -> str:
        return self.expected()[0]

    def active(self):
        if not self.enabled.is_file() or not self.package.is_file():
            return False
        self.prepare()
        return json.loads(read_limit(self.enabled, 1024)).get("digest") == self.expected()[1]

    def install(self, data, *, version=None, digest=None):
        if (version is None) != (digest is None):
            raise ValueError("扩展版本和摘要必须同时提供")
        with self.lock:
            target_ver, target_digest = self.expected()
            if version is not None:
                if parse_version(version) < parse_version(target_ver):
                    raise ValueError("不允许降级安装旧版扩展")
                if not digest:
                    raise ValueError("扩展摘要无效")
                target_ver, target_digest = version, digest
            check_package(data, target_digest, expected_version=target_ver)
            self.prepare(True)
            if (version is None and self.active()
                    and hashlib.sha256(read_limit(self.package)).hexdigest() == target_digest):
                raise ValueError("请先停用组件")
            with ExitStack() as transaction:
                transaction.enter_context(_replace_file(self.package, data, MAX_PACKAGE))
                if version is not None:
                    record = dict(version=target_ver, digest=target_digest)
                    sealed = self.vault.seal("0"*32, "package-trust", record)
                    transaction.enter_context(_replace_file(self.trust, json.dumps(sealed).encode(), 4096))
                    if self._read_trust() != record:
                        raise ValueError("扩展信任记录校验失败")
                check_package(read_limit(self.package), target_digest, expected_version=target_ver)
                self.enabled.unlink(missing_ok=True)

    def enable(self):
        with self.lock:
            self.prepare()
            ver, digest = self.expected()
            check_package(read_limit(self.package), digest, expected_version=ver)
            folder(self.state, True)
            atomic_json(self.enabled, dict(digest=digest, version=ver))

    def disable(self, uninstall=False):
        with self.lock:
            self.prepare()
            self.enabled.unlink(missing_ok=True)
            if uninstall:
                self.package.unlink(missing_ok=True)
                self.trust.unlink(missing_ok=True)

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
            # A broken setting or a different Windows account cannot silently
            # select a new destination. Other profiles can still open.
            return ""
        return ""

    def set_route(self, key):
        if key:
            identifier(key)
        atomic_json(self.auto, self.vault.seal("0"*32, "automatic", key))

    def on_archive(self, local):
        """Capture the destination at task start, never pick a different destination later."""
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


def _job(proc):
    """Windows x64 Job Object. The last handle dies with the application."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, Win64. Third field = LimitFlags.
    limits = (ctypes.c_uint32 * 36)()
    limits[4] = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (not kernel.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            or not kernel.AssignProcessToJobObject(handle, int(proc._handle))):
        code = ctypes.get_last_error()
        kernel.CloseHandle(handle)
        raise ctypes.WinError(code)
    return lambda: kernel.CloseHandle(handle)


class Worker:
    """IPC never invokes Tk. Feed replies back via the main window's event loop."""
    def __init__(self, store, executable=None):
        if not store.active():
            raise ValueError("组件尚未启用")
        self.events = queue.Queue()
        self._out = queue.Queue(128)
        self._closed = False
        frozen = getattr(sys, "frozen", False) or executable is not None
        env = {k: v for k, v in os.environ.items()
               if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LOCALAPPDATA", "USERPROFILE",
                                "PROGRAMDATA", "APPDATA", "SYSTEMDRIVE")}
        env["PATH"] = str(Path(env["SYSTEMROOT"])/"System32")
        env["MUSIC_WORKBENCH_ROOT"] = str(store.root)
        if frozen:
            command = [str(executable or sys.executable)]
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        else:
            command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("portable_entry.py"))]
            if os.environ.get("PYTHONPATH"):
                env["PYTHONPATH"] = os.environ["PYTHONPATH"]
        self.proc = subprocess.Popen([*command, "--extension-worker"], cwd=store.root, env=env,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            self._release = _job(self.proc)
        except Exception:
            self.proc.kill()
            self.proc.wait()
            raise
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.writer = threading.Thread(target=self._write, daemon=True)
        self.reader.start()
        self.writer.start()
        self.send("hello")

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
            self.proc.kill()
            self.proc.wait(timeout=3)
        finally:
            self._release()
        self.reader.join(1)
        self.writer.join(1)


def _pipe(read):
    stream = sys.stdin if read else sys.stdout
    if stream is not None:
        return stream.buffer
    # PyInstaller --windowed sets sys.std* to None. Inherit only our anonymous pipes.
    import _winapi
    import msvcrt
    handle = _winapi.GetStdHandle(_winapi.STD_INPUT_HANDLE if read else _winapi.STD_OUTPUT_HANDLE)
    fd = msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_RDONLY if read else os.O_WRONLY))
    return os.fdopen(fd, "rb" if read else "wb", buffering=0)


def run_service_setup(args):
    # Only this build's exact pinned bytes can cross the UAC boundary.
    if not getattr(sys, "frozen", False) or sys.platform != "win32":
        return 30
    store = Store(Path(sys.executable).parent)
    if not store.active():
        return 30
    modules = check_package(read_limit(store.package))
    for name in ("nd_release", "nd_service"):
        module = types.ModuleType(name)
        sys.modules[name] = module
        exec(modules[name], vars(module))
    return module.elevated(args)


def run_worker():
    import msvcrt
    store = Store()
    if not store.active():
        return
    stream, output = _pipe(True), _pipe(False)
    hello = json.loads(stream.readline(MAX_FRAME+1))
    if hello.get("op") != "hello":
        return
    lock = store.state/"worker.lock"
    if lock.is_symlink() or lock.is_junction():
        raise ValueError()
    with lock.open("a+b") as guard:
        guard.seek(0)
        msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        # No import from the install directory. Check the exact bytes we execute.
        ver, digest = store.expected()
        modules = check_package(read_limit(store.package), digest, expected_version=ver)
        for name, code in modules.items():
            module = types.ModuleType(name)
            sys.modules[name] = module
            exec(code, vars(module))
        sys.modules["nd_worker"].run(stream, output, hello, store, Settings().ffmpeg, MAX_FRAME)
