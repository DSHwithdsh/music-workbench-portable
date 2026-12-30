"""macOS OpenSSH SFTP v3. Binary subsystem only, no remote shell or password prompt."""

import os
import hashlib
from pathlib import Path
import re
import stat
import struct
import subprocess
import threading
import time

from nd_api import Access, Offline
from nd_files import canonical, check_stop
from nd_trees import Tree, valid, included


def number(n):
    return struct.pack(">I", n)


def blob(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return number(len(s)) + s


class Packet:
    def __init__(self, data):
        self.data = data
        self.at = 0

    def read(self, n):
        self.at += n
        if self.at > len(self.data):
            raise Access("SFTP 响应不完整")
        return self.data[self.at - n : self.at]

    def int(self, n=4):
        return int.from_bytes(self.read(n), "big")

    def string(self):
        return self.read(self.int())

    def attrs(self):
        flags = self.int()
        size = self.int(8) if flags & 1 else None
        if flags & 2:
            self.read(8)
        mode = self.int() if flags & 4 else 0
        if flags & 8:
            self.read(4)
            stamp = self.int()
        else:
            stamp = None
        if flags & 0x80000000:
            for _ in range(self.int()):
                self.string()
                self.string()
        if flags & ~0x8000000F or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            raise Access("SFTP 中存在链接、特殊文件或不完整属性")
        return mode, size, stamp


def settings(host, port, user, folder, identity, hosts):
    if (
        not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,251}", host)
        or type(port) is not int
        or not 1 <= port <= 65535
        or not re.fullmatch(r"[A-Za-z_0-9][A-Za-z_0-9.-]{0,63}", user)
    ):
        raise ValueError("请检查 SFTP 主机、端口与用户名")
    if not folder.startswith("/") or not folder.strip("/") or folder.startswith("//"):
        raise ValueError("请填写 SFTP 绝对路径，不能使用根目录")
    valid(folder[1:].rstrip("/"))
    result = dict(host=host.lower(), user=user, port=port, folder=folder.rstrip("/"))
    for label, value in (("identity", identity), ("hosts", hosts)):
        path = Path(value)
        if (
            not path.is_absolute()
            or path.is_relative_to("/Volumes")
            or not path.is_file()
            or re.search(r'["%$\r\n]', str(path))
            or path.stat().st_size > 4 * 1024**2
        ):
            raise ValueError("请指定本机专用密钥和已核对的 known_hosts 文件")
        path = canonical(path)
        st = path.stat()
        if st.st_uid != os.getuid() or st.st_nlink != 1 or st.st_mode & (0o077 if label == "identity" else 0o022):
            raise Access("请使用自己的本机密钥和已核对的主机清单。私钥仅允许当前用户访问。")
        result[label] = str(path)
        result[label + "_hash"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def command(cfg):
    fields = {k: cfg[k] for k in ("host", "port", "user", "folder", "identity", "hosts")}
    if settings(**fields) != cfg:
        raise Access("SFTP 密钥或已信任主机记录已变化，请重新绑定")
    ssh = Path("/usr/bin/ssh")
    if not ssh.is_file():
        raise Access("找不到 macOS 系统 OpenSSH 客户端")
    return [
        str(ssh),
        "-T",
        "-F",
        "none",
        "-oBatchMode=yes",
        "-oIdentitiesOnly=yes",
        "-oIdentityAgent=none",
        "-oUseKeychain=no",
        "-oStrictHostKeyChecking=yes",
        "-oUpdateHostKeys=no",
        "-oGlobalKnownHostsFile=none",
        "-oUserKnownHostsFile=" + chr(34) + Path(cfg["hosts"]).as_posix() + chr(34),
        "-oForwardAgent=no",
        "-oClearAllForwardings=yes",
        "-oConnectTimeout=10",
        "-oServerAliveInterval=7",
        "-oServerAliveCountMax=2",
        "-oPreferredAuthentications=publickey",
        "-oPermitLocalCommand=no",
        "-i",
        cfg["identity"],
        "-p",
        str(cfg["port"]),
        "-s",
        cfg["user"] + "@" + cfg["host"],
        "sftp",
    ]


class SFTP(Tree):
    def __init__(self, cfg, stop):
        super().__init__(stop)
        self.root = cfg["folder"]
        self.seq = 0
        self.deadline = 0
        self.done = threading.Event()
        self.proc = subprocess.Popen(
            command(cfg),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "SSH_ASKPASS_REQUIRE": "never"},
        )
        threading.Thread(target=self.watch, daemon=True).start()
        try:
            pkt = self.exchange(bytes([1]) + number(3))
            if pkt.int(1) != 2 or pkt.int() != 3:
                raise Access("需要 SFTP v3 协议")
            canonical_path = self.request(16, blob(self.root), 104)
            if canonical_path.int() != 1 or canonical_path.string() != self.root.encode():
                raise Access("SFTP 曲库不是规范路径，请避免别名或软链接")
            current = ""
            for item in self.root[1:].split("/"):
                current += "/" + item
                if not stat.S_ISDIR(self.attributes(current)[0]):
                    raise Access("SFTP 路径不是目录")
        except BaseException:
            self.close()
            raise

    def watch(self):
        while not self.done.wait(0.25):
            if self.deadline and time.monotonic() > self.deadline:
                self.proc.kill()
                return

    def close(self):
        self.done.set()
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(5)
        self.proc.stdout.close()

    def exchange(self, data):
        self.deadline = time.monotonic() + 25
        try:
            self.proc.stdin.write(blob(data))
            self.proc.stdin.flush()
            size = int.from_bytes(self.proc.stdout.read(4), "big")
            if not 5 <= size <= 1024 * 1024:
                raise Offline("无法建立 SFTP 会话，请核对主机指纹、公钥授权与连接")
            reply = self.proc.stdout.read(size)
            if len(reply) != size:
                raise Offline("SFTP 会话意外中断")
            return Packet(reply)
        except OSError:
            raise Offline("SFTP 会话中断，请检查网络和主机信任记录") from None
        finally:
            self.deadline = 0

    def request(self, op, payload, expected=101, *, eof=False):
        self.seq += 1
        packet = self.exchange(bytes([op]) + number(self.seq) + payload)
        tag = packet.int(1)
        if packet.int() != self.seq:
            raise Access("SFTP 请求序号不匹配")
        if tag == 101:
            status = packet.int()
            if status == 2:
                raise FileNotFoundError()
            if status == 1 and eof:
                return None
            if status == 3:
                raise Access("SFTP 授权不允许此操作")
            if status != 0:
                raise Access(f"SFTP 操作未完成（{status}），请确认目录和服务器支持")
        if tag != expected:
            raise Access("SFTP 响应类型不匹配")
        return packet

    def attributes(self, path):
        return self.request(7, blob(path), 105).attrs()

    def path(self, name, create=False):
        current = self.root
        pieces = valid(name, internal=True).split("/")
        for item in pieces[:-1]:
            current += "/" + item
            try:
                mode = self.attributes(current)[0]
            except FileNotFoundError:
                if not create:
                    raise
                self.request(14, blob(current) + number(0))
                mode = self.attributes(current)[0]
            if not stat.S_ISDIR(mode):
                raise Access("SFTP 父目录无效")
        return current + "/" + pieces[-1]

    def files(self, tokens=()):
        todo = [""]
        while todo:
            prefix = todo.pop()
            path = self.path(prefix + "placeholder").rsplit("/", 1)[0]
            handle = self.request(11, blob(path), 102).string()
            try:
                while True:
                    check_stop(self.stop)
                    batch = self.request(12, blob(handle), 104, eof=True)
                    if batch is None:
                        break
                    count = batch.int()
                    if not 0 < count < 8192:
                        raise Access("SFTP 列表响应异常")
                    for _ in range(count):
                        leaf = batch.string().decode("utf-8")
                        batch.string()
                        mode, size, stamp = batch.attrs()
                        if leaf.startswith("."):
                            if leaf == ".ndignore" or (
                                re.fullmatch(r"\.mw(-sync)?-[a-f0-9]{32}\.id", leaf)
                                and (prefix or leaf not in tokens)
                            ):
                                raise Access("SFTP 目录被忽略或已绑定到其他同步")
                            continue
                        if "/" in leaf or "\\" in leaf:
                            raise Access("SFTP 文件名无效")
                        name = valid(prefix + leaf)
                        if stat.S_ISDIR(mode):
                            todo.append(name + "/")
                        elif included(name):
                            if size is None or stamp is None:
                                raise Access("缺少 SFTP 文件大小或时间")
                            yield name, size, stamp
            finally:
                self.request(4, blob(handle))

    def info(self, name):
        try:
            mode, size, stamp = self.attributes(self.path(name))
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(mode) or size is None or stamp is None:
            raise Access("SFTP 文件属性不完整")
        return size, stamp

    def read(self, name):
        before = self.info(name)
        if not before:
            raise FileNotFoundError()
        handle = self.request(3, blob(self.path(name)) + number(1) + number(0), 102).string()
        try:
            at = 0
            while at < before[0]:
                request = blob(handle) + struct.pack(">QI", at, min(32768, before[0] - at))
                data = self.request(5, request, 103).string()
                if not data or len(data) > min(32768, before[0] - at):
                    raise Access("SFTP 文件长度已改变")
                yield data
                at += len(data)
        finally:
            self.request(4, blob(handle))
        if self.info(name) != before:
            raise Access("下载期间 SFTP 文件已改变")

    def write(self, name, chunks):
        path = self.path(name, True)
        # WRITE|CREAT|EXCL. No truncation or server shell command.
        handle = self.request(3, blob(path) + number(42) + number(0), 102).string()
        try:
            try:
                at = 0
                for block in chunks:
                    for i in range(0, len(block), 32768):
                        data = block[i : i + 32768]
                        self.request(6, blob(handle) + struct.pack(">Q", at) + blob(data))
                        at += len(data)
            finally:
                self.request(4, blob(handle))
        except BaseException:
            if name.endswith(".part"):
                self.discard(name)
            raise

    def move(self, source, dest):
        if not self.info(source) or self.info(dest) is not None:
            raise Access("SFTP 源文件消失或目标已存在")
        # Standard SSH_FXP_RENAME refuses existing targets. No posix-rename.
        self.request(18, blob(self.path(source)) + blob(self.path(dest, True)))

    def discard(self, name):
        if not re.fullmatch(r"\.mw-[a-f0-9]{32}\.part", name.split("/")[-1]):
            raise Access("只能清理本次暂存文件")
        if self.info(name) is not None:
            self.request(13, blob(self.path(name)))

    def remove_marker(self, name, value):
        if not re.fullmatch(r"\.mw(-sync)?-[a-f0-9]{32}\.id", name) or self.small(name) != value:
            raise Access("SFTP 目录标记有变化，请检查后重试")
        self.request(13, blob(self.path(name)))

    def cleanup_probe(self, rel, sha):
        if not re.fullmatch(r"(MWCheck[a-f0-9]{32})/\1\.flac", rel) or self.digest(rel) != sha:
            raise Access("SFTP 测试文件已变化，停止清理")
        self.request(13, blob(self.path(rel)))
        self.request(15, blob(self.path(rel).rsplit("/", 1)[0]))
