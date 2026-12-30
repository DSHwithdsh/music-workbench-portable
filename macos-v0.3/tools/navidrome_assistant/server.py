"""Separately installed, unprivileged MusicWorkbench Navidrome helper."""

import argparse
import errno
import fcntl
import sys
import unicodedata
import base64
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"extensions/navidrome"))
import nd_service

VERSION = "1.0.0"
PEM = serialization.Encoding.PEM
LOCK = threading.RLock()
MAX_BLOCK = 256 * 1024


class Denied(Exception):
    pass


def require(ok):
    if not ok:
        raise Denied("Operation not permitted")


def standard_user():
    return sys.platform == "darwin" and os.geteuid() != 0


def safe(path, *, directory=False):
    path = Path(path)
    require(path.is_absolute() and path.resolve(strict=True) == path)
    require(not any(node.is_symlink() for node in (path, *path.parents)))
    if directory:
        require(path.is_dir() and path.parent != path)
    else:
        require(path.is_file() and path.stat().st_nlink == 1)
    return path


def private(folder):
    folder.mkdir(mode=0o700, exist_ok=False)
    safe(folder, directory=True)
    folder.chmod(0o700)
    private_home(folder)


def private_home(home):
    st = safe(home, directory=True).stat()
    require(st.st_uid == os.getuid() and st.st_mode & 0o077 == 0)
    return home


def library_root(cfg):
    root = safe(cfg["root"], directory=True)
    st = root.stat()
    require(st.st_dev == cfg["device"] and st.st_ino == cfg["inode"])
    return root


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def read(path):
    safe(path)
    require(path.stat().st_size <= 1024**2)
    return json.loads(path.read_bytes())


def save(path, data):
    tmp = path.with_name(".pending-" + secrets.token_hex(12))
    with tmp.open("xb") as f:
        f.write(encode(data))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def certificate(role, name, issuer=None, secret=None):
    key = Ed25519PrivateKey.generate()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    authority, ca = issuer if issuer else (subject, key)
    now = datetime.now(timezone.utc)
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(authority)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365 if role == "client" else 1825))
        .add_extension(
            x509.BasicConstraints(ca=role == "issuer", path_length=0 if role == "issuer" else None),
            critical=True,
        )
    )
    if role != "issuer":
        purpose = ExtendedKeyUsageOID.CLIENT_AUTH if role == "client" else ExtendedKeyUsageOID.SERVER_AUTH
        builder = builder.add_extension(x509.ExtendedKeyUsage([purpose]), critical=False)
    cert = builder.sign(ca, algorithm=None)
    encryption = (
        serialization.BestAvailableEncryption(secret.encode()) if secret else serialization.NoEncryption()
    )
    return cert, key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, encryption)


def fingerprint(cert):
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def init(home, music, library, flags, *, log=None):
    require(standard_user())
    root = safe(music, directory=True)
    require(not home.is_relative_to(root) and not root.is_relative_to(home))
    require(re.fullmatch(r"[0-9]{1,12}", library))
    require(not root.is_mount() and not root.is_relative_to(nd_service.ROOT))
    require(not home.is_relative_to(nd_service.ROOT))
    cfg = dict(version=1, root=str(root), device=root.stat().st_dev, inode=root.stat().st_ino, library=library, flags=sorted(set(flags) | {"status", "audit"}))
    require(set(cfg["flags"]) <= {"status", "audit", "upload", "logs", "restart", "backup"})
    if {"backup", "restart"}.intersection(flags):
        current = nd_service.owned()
        require(Path(current["music"]) == root and current["music_id"] == root.stat().st_ino)
        cfg["deployment"] = current["id"]
    if "logs" in flags:
        require(log and not safe(log).is_relative_to(root))
        cfg["log"] = str(log)
    private(home)
    for name in ("devices", "backups"):
        (home / name).mkdir(mode=0o700)
    for role in ("issuer", "server"):
        cert, key = certificate(role, "MusicWorkbench " + role)
        (home / (role + ".crt")).write_bytes(cert.public_bytes(PEM))
        (home / (role + ".key")).write_bytes(key)
    (home / "audit.key").write_bytes(secrets.token_bytes(32))
    save(home / "config.json", cfg)
    audit(home, "init")


def hash_file(path):
    with safe(path).open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


@contextmanager
def state_write(home):
    """Serialize invite, serve and revoke across separate command invocations."""
    with LOCK:
        path = home / "state.lock"
        if os.path.lexists(path):
            safe(path)
        with os.fdopen(os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600), "a+b") as handle:
            if not handle.tell():
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield  # Closing a file releases its lock even after an exception.


def chain(key, body):
    return hmac.new(key, encode(body), "sha256").hexdigest()


def history(home):
    with state_write(home):
        return read_chain(home)


def read_chain(home):
    key = safe(home / "audit.key").read_bytes()
    previous = ""
    recent = []
    path = home / "operations.jsonl"
    if path.exists():
        with safe(path).open("rb") as f:
            for raw in f:
                require(0 < len(raw) <= 2048)
                row = json.loads(raw)
                digest = row.pop("hash")
                require(row["prev"] == previous and hmac.compare_digest(chain(key, row), digest))
                previous = digest
                recent.append({k: row[k] for k in ("time", "action", "device", "result")})
                recent = recent[-50:]
    head = home / "audit-head"
    require((not previous and not head.exists()) or read(head)["hash"] == previous)
    return previous, recent


def audit(home, action, device="local", result="ok"):
    with state_write(home):
        append_audit(home, action, device, result)


def append_audit(home, action, device="local", result="ok"):
    previous, _ = read_chain(home)
    row = dict(time=int(time.time()), action=action, device=device[:12], result=result, prev=previous)
    row["hash"] = chain(safe(home / "audit.key").read_bytes(), row)
    target = home / "operations.jsonl"
    if target.exists():
        safe(target)
    with target.open("ab") as f:
        f.write(encode(row) + b"\n")
        f.flush()
        os.fsync(f.fileno())
    save(home / "audit-head", {"hash": row["hash"]})


def invitation(home):
    code = secrets.token_hex(8)
    with state_write(home):
        append_audit(home, "invite")
        save(
            home / "invite",
            dict(hash=hashlib.sha256(code.encode()).hexdigest(), expires=int(time.time()) + 300, tries=0),
        )
    return dict(
        code=code, pin=fingerprint(x509.load_pem_x509_certificate(safe(home / "server.crt").read_bytes()))
    )


def pair(home, params):
    code = params["code"]
    require(isinstance(code, str) and len(code) <= 64)
    label = params["device"]
    require(isinstance(label, str) and re.fullmatch(r"[\w .-]{1,48}", label))
    with state_write(home):
        path = home / "invite"
        state = read(path)
        state["tries"] += 1
        save(path, state)
        require(
            state["expires"] > time.time()
            and state["tries"] <= 5
            and hmac.compare_digest(state["hash"], hashlib.sha256(code.encode()).hexdigest())
        )
        path.unlink()
        secret = secrets.token_urlsafe(32)
        ca = x509.load_pem_x509_certificate(safe(home / "issuer.crt").read_bytes())
        key = serialization.load_pem_private_key(safe(home / "issuer.key").read_bytes(), None)
        cert, private_key = certificate("client", secrets.token_hex(16), (ca.subject, key), secret)
        client = fingerprint(cert)
        device = home / "devices" / client
        append_audit(home, "pair", client)
        save(device, dict(device=label, paired=int(time.time())))
        # The client receives its encrypted key once over the already pinned TLS channel.
        return dict(
            certificate=cert.public_bytes(PEM).decode(),
            pem=private_key.decode(),
            password=secret,
            id=client,
            version=VERSION,
        )


def revoke(home, device):
    require(re.fullmatch("[a-f0-9]{64}", device))
    with state_write(home):
        safe(home / "devices" / device).unlink()
        append_audit(home, "revoke", device)


def equivalent(folder, item):
    normalized = unicodedata.normalize("NFC", item).casefold()
    with os.scandir(folder) as entries:
        return any(unicodedata.normalize("NFC", entry.name).casefold() == normalized for entry in entries)


def destination(root, name, create=False):
    require(isinstance(name, str) and len(name) <= 480 and not re.search(r'[\x00-\x1f<>:"\\|?*]', name))
    parts = name.split("/")
    require(len(parts) <= 15)
    for item in parts:
        require(
            item
            and not item.startswith(".")
            and not item.endswith((" ", "."))
            and len(item.encode()) <= 240
            and not re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", item)
        )
    require(
        parts[-1].lower().endswith((".flac", ".lrc", ".ttml"))
        or re.fullmatch(r"(?i)(?:cover|folder|front)\.(?:jpe?g|png|webp)", parts[-1])
    )
    path = safe(root, directory=True)
    for item in parts[:-1]:
        child = path / item
        if not os.path.lexists(child):
            require(not equivalent(path, item))
        if create:
            child.mkdir(exist_ok=True, mode=0o750)
        path = safe(child, directory=True)
        require(path.stat().st_dev == Path(root).stat().st_dev)
    dest = path / parts[-1]
    require(not os.path.lexists(dest) and not equivalent(path, parts[-1]))
    return dest


def log_summary(cfg):
    # Never return arbitrary strings from server logs, even if a token has an unexpected name.
    path = safe(cfg["log"])
    with path.open("rb") as file:
        file.seek(max(0, path.stat().st_size - 256 * 1024))
        lines = file.read(256 * 1024).decode("utf8", errors="ignore").splitlines()
    rows = []
    for line in lines[-500:]:
        level = re.search(r"(?i)\b(error|fatal|warn(?:ing)?|info|debug)\b", line)
        if level:
            scope = re.search(
                r"(?i)\b(scanner|scan|backup|ffmpeg|database|sqlite|http|login|startup|transcode)\b", line
            )
            stamp = re.search(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d", line)
            rows.append(
                [stamp[0] if stamp else "", level[0].upper(), scope[0].lower() if scope else "server"]
            )
    return rows[-50:]


def maintain(cfg, action):
    # The deployed job and this library's identity must still match the exact
    # instance selected locally during setup. No command or path from a caller.
    require(action in ("backup", "restart") and action in cfg["flags"])
    record = nd_service.owned()
    require(cfg["deployment"] == record["id"] and Path(record["music"]) == library_root(cfg))
    snapshot = nd_service.apply(action, record["port"], expected_id=cfg["deployment"])
    if action == "restart":
        return dict(restarted=True)
    db, = snapshot.glob("*.db")
    return dict(sha256=hash_file(db), size=db.stat().st_size)


def rename_exclusive(source, target):
    import ctypes
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(os.fsencode(source), os.fsencode(target), 0x4):  # RENAME_EXCL
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), target)


def publish(source, target, digest):
    try:
        rename_exclusive(source, target)
        return
    except OSError as exc:
        if exc.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
            raise

    # Physical exFAT volumes can lack RENAME_EXCL. As in music_core.rename_new,
    # write only through a newly created descriptor. Uploads also need a second
    # digest check before the server can report success and request a scan.
    require(source.parent == target.parent)
    require(shutil.disk_usage(source.parent).free >= source.stat().st_size + 64 * 1024**2)
    parent = os.open(source.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        def relative_open(name, flags):
            return os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)

        def still_owned(out):
            actual = os.stat(target.name, dir_fd=parent, follow_symlinks=False)
            return os.path.samestat(actual, os.fstat(out.fileno()))

        with (open(source.name, "rb", opener=relative_open) as src,
              open(target.name, "x+b", opener=relative_open) as out):
            try:
                shutil.copyfileobj(src, out, MAX_BLOCK)
                out.flush()
                os.fsync(out.fileno())
                out.seek(0)
                require(hashlib.file_digest(out, "sha256").hexdigest() == digest and still_owned(out))
            except BaseException:
                # FSKit can assign a new file number after the first write.
                with suppress(FileNotFoundError):
                    if still_owned(out):
                        os.unlink(target.name, dir_fd=parent)
                raise
    finally:
        os.close(parent)


def upload(home, cfg, headers, stream, device):
    root = library_root(cfg)
    name = base64.b64decode(headers["X-Path64"], validate=True).decode()
    size = int(headers["X-Size"])
    sha = headers["X-SHA256"]
    require(0 < size <= 4 * 1024**3 and re.fullmatch("[a-f0-9]{64}", sha))
    require(int(headers["Content-Length"]) == size + 32 * ((size + MAX_BLOCK - 1) // MAX_BLOCK))
    require(shutil.disk_usage(root).free >= size + 64 * 1024**2)
    dest = destination(root, name, True)
    tmp = dest.with_name(".mw-" + secrets.token_hex(16) + ".part")
    check = hashlib.sha256()
    with tmp.open("xb") as out:
        try:
            remaining = size
            while remaining:
                wanted = min(MAX_BLOCK, remaining)
                chunk_hash = stream.read(32)
                chunk = stream.read(wanted)
                require(
                    len(chunk) == wanted and hmac.compare_digest(chunk_hash, hashlib.sha256(chunk).digest())
                )
                if remaining == size and name.lower().endswith(".flac"):
                    require(chunk[:4] == b"fLaC")
                check.update(chunk)
                out.write(chunk)
                remaining -= wanted
            out.flush()
            os.fsync(out.fileno())
            out.close()
            require(check.hexdigest() == sha and hash_file(tmp) == sha)
            require(destination(root, name) == dest)
            with state_write(home):
                safe(home / "devices" / device)
                require(library_root(cfg) == root)
                publish(tmp, dest, sha)
        finally:
            out.close()
            tmp.unlink(missing_ok=True)
    return dict(bytes=size, sha256=sha)


class Handler(BaseHTTPRequestHandler):
    server_version = "MusicWorkbenchHelper"
    sys_version = ""

    def log_message(self, *_):
        pass

    def reply(self, code, data):
        payload = encode(data)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        home = self.server.home
        try:
            private_home(home)
            require(self.headers.get_all("Transfer-Encoding") is None)
            require(len(self.headers.get_all("Content-Length", [])) == 1)
            length = int(self.headers["Content-Length"])
            require(0 < length and (self.path == "/v1/upload" or length <= 4096))
            params = json.loads(self.rfile.read(length)) if self.path != "/v1/upload" else None
            cfg = self.server.cfg
            require(self.headers.get("X-Library") == cfg["library"])
            if self.path == "/v1/pair":
                result = pair(home, params)
            else:
                cert = self.connection.getpeercert(binary_form=True)
                require(cert)
                device = hashlib.sha256(cert).hexdigest()
                require(self.path.startswith("/v1/"))
                action = self.path[4:]
                require(
                    action in cfg["flags"]
                    or action == "forget"
                    or (action == "preflight" and "upload" in cfg["flags"])
                )
                safe(home / "devices" / device)
                if action not in ("upload", "preflight"):
                    require(params == {})
                if action == "preflight":
                    try:
                        destination(library_root(cfg), params["path"])
                    except FileNotFoundError:
                        pass  # upload revalidates each newly created directory under the lock
                    result = {"available": True}
                elif action == "status":
                    disk = shutil.disk_usage(library_root(cfg))
                    result = dict(free=disk.free, total=disk.total, flags=cfg["flags"], version=VERSION)
                elif action == "audit":
                    result = {"history": history(home)[1]}
                elif action == "logs":
                    result = {"logs": log_summary(cfg)}
                elif action == "forget":
                    revoke(home, device)
                    result = {"revoked": True}
                else:
                    with self.server.operation:
                        safe(home / "devices" / device)
                        audit(home, action, device, "begin")
                        try:
                            if action in ("backup", "restart"):
                                result = maintain(cfg, action)
                            elif action == "upload":
                                result = upload(home, cfg, self.headers, self.rfile, device)
                            else:
                                raise Denied()
                        except Exception:
                            audit(home, action, device, "failed")
                            raise
                        audit(home, action, device)
        except Exception:
            self.reply(403, dict(error="refused"))
            return
        self.reply(200, result)


class Server(ThreadingHTTPServer):
    request_queue_size = 8
    daemon_threads = False
    allow_reuse_address = False

    def __init__(self, home, address, port):
        require(standard_user())
        ip = ipaddress.IPv4Address(address)
        require(
            ip.is_loopback
            or any(
                ip in ipaddress.IPv4Network(cidr)
                for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
            )
        )
        require(0 <= port <= 65535)
        self.home = private_home(home)
        self.cfg = read(home / "config.json")
        require(self.cfg["version"] == 1)
        library_root(self.cfg)
        self.operation = threading.Lock()
        self.capacity = threading.BoundedSemaphore(8)
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        self.ctx.load_cert_chain(safe(home / "server.crt"), safe(home / "server.key"))
        self.ctx.load_verify_locations(safe(home / "issuer.crt"))
        # Only a short-lived invitation can use /pair. All other paths also
        # require a valid, explicitly registered and non-revoked client cert.
        self.ctx.verify_mode = ssl.CERT_OPTIONAL
        audit(home, "serve")
        super().__init__((address, port), Handler)

    def process_request(self, request, client_address):
        if not self.capacity.acquire(False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.capacity.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(15)
            with self.ctx.wrap_socket(request, server_side=True) as secure:
                secure.settimeout(45)
                self.finish_request(secure, client_address)
        except (OSError, ssl.SSLError, ValueError):
            pass
        finally:
            request.close()
            self.capacity.release()


def main():
    os.umask(0o077)
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="MusicWorkbench Navidrome 可选服务器助手")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--state", type=Path, default=Path.home() / ".mw-navidrome-assistant")
    choices = parser.add_subparsers(dest="cmd", required=True)
    create = choices.add_parser("init", help="按普通用户身份初始化独立的助手目录")
    create.add_argument("--music", type=Path, required=True)
    create.add_argument("--library", required=True)
    create.add_argument(
        "--allow", choices=("backup", "restart", "upload", "logs"), action="append", default=[]
    )
    create.add_argument("--log", type=Path)
    serve = choices.add_parser("serve")
    serve.add_argument("--listen", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8453)
    choices.add_parser("invite", help="生成限时配对码和证书指纹")
    choices.add_parser("devices")
    choices.add_parser("audit")
    choices.add_parser("revoke").add_argument("device")
    opts = parser.parse_args()
    if not standard_user():
        raise SystemExit("请用普通用户运行，助手拒绝 root 身份。")
    home = opts.state.absolute()
    if opts.cmd == "init":
        init(home, opts.music, opts.library, opts.allow, log=opts.log)
        print("初始化成功。执行 invite 生成一次性配对码，然后执行 serve。")
        return
    private_home(home)
    if opts.cmd == "invite":
        result = invitation(home)
        print("SHA-256", result["pin"], "\n配对码（五分钟内有效）", result["code"])
    if opts.cmd == "devices":
        for f in (home / "devices").iterdir():
            if re.fullmatch("[a-f0-9]{64}", f.name):
                print(f.name, read(f)["device"])
    if opts.cmd == "revoke":
        revoke(home, opts.device)
        print("设备已撤销")
    if opts.cmd == "audit":
        for row in history(home)[1]:
            print(json.dumps(row))
    if opts.cmd == "serve":
        with Server(home, opts.listen, opts.port) as srv:
            print("本地监听", srv.server_address, flush=True)
            try:
                srv.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    try:
        main()
    except (Denied, ValueError, OSError, subprocess.SubprocessError):
        raise SystemExit("操作失败，请检查授权、目录、端口及助手的审计记录。") from None
