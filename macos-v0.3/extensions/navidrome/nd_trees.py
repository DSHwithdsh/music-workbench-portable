"""Bound media trees and recoverable no-replace publication for macOS volumes and SFTP."""

import hashlib
import os
from pathlib import Path
import re
import stat
import unicodedata
import uuid

from music_core import rename_new
from nd_api import Access
from nd_files import Conflict, canonical, check_stop, _relative, _linked, selected_root


def key(name):
    return unicodedata.normalize("NFC", name).casefold()


def valid(name, *, internal=False):
    if not isinstance(name, str) or "\\" in name or any(p in ("", ".", "..") for p in name.split("/")):
        raise Access("文件相对路径无效")
    mapped = name
    if internal:
        # Only internal callers construct these names. Validate every remaining segment.
        parts = name.split("/")
        if parts[0] == ".mw-trash":
            parts[0] = "trash"
        for i, part in enumerate(parts):
            if re.fullmatch(r"\.mw(-sync)?-[a-f0-9]{32}\.(id|part)", part) or part == ".ndignore":
                parts[i] = part[1:]
        mapped = "/".join(parts)
    _relative(mapped)
    return name


def included(name):
    name = name.lower()
    return name.endswith((".flac", ".lrc", ".ttml")) or name.rsplit("/", 1)[-1] in {
        f"{p}.{s}" for p in ("cover", "folder", "front") for s in ("jpg", "jpeg", "png", "webp")
    }


def index(tree, *, tokens=()):
    result = {}
    for name, size, stamp in tree.files(tokens):
        if not included(name):
            continue
        valid(name)
        k = key(name)
        if k in result:
            raise Conflict("同一目录存在大小写或 Unicode 等价文件，请先清理重名")
        result[k] = (name, size, stamp)
        if len(result) > 150000:
            raise Access("本次超过 15 万个可同步文件，请缩小范围")
    return result


class Tree:
    def __init__(self, stop):
        self.stop = stop
        self.bytes_read = self.bytes_written = 0

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def materialize(self, name, out=None, *, force=False):
        h = hashlib.sha256()
        for chunk in self.read(name):
            if not force:
                check_stop(self.stop)
            if out is not None:
                out.write(chunk)
            self.bytes_read += len(chunk)
            h.update(chunk)
        return h.hexdigest()

    def digest(self, name):
        return self.materialize(name)

    def small(self, name, limit=64):
        data = bytearray()
        for chunk in self.read(name):
            if len(data) + len(chunk) > limit:
                raise Access("目录标记无效")
            data.extend(chunk)
        return bytes(data)

    def expect(self, name, sha):
        props = self.info(name)
        if (sha is None and props is not None) or (
            sha is not None and (props is None or self.digest(name) != sha)
        ):
            raise Conflict("预览后目标发生变化，已停止，请重新比较")

    def stage(self, name, source, sha):
        """Private non-media name in same directory. Never publish unchecked data."""
        part = name.rpartition("/")[0]
        stage = (part + "/" if part else "") + ".mw-" + uuid.uuid4().hex + ".part"

        def chunks():
            with Path(source).open("rb") as f:
                while buf := f.read(1024 * 1024):
                    check_stop(self.stop)
                    self.bytes_written += len(buf)
                    yield buf

        self.write(stage, chunks())
        try:
            if self.digest(stage) != sha:
                raise Conflict("暂存后的 SHA-256 不同")
            return stage
        except BaseException:
            self.discard(stage)
            raise

    def publish(self, name, source, sha):
        part = self.stage(name, source, sha)
        try:
            check_stop(self.stop)
            self.move(part, name)
        except BaseException:
            self.discard(part)
            raise


class Local(Tree):
    def __init__(self, root, stop):
        super().__init__(stop)
        self.root = selected_root(root)
        self.identity = self.root.stat()
        if not self.root.is_dir() or self.root.is_mount():
            raise Access("请使用独立的曲库子目录，不支持整盘同步")

    def check(self):
        if selected_root(self.root) != self.root or (
            self.identity.st_ino and not os.path.samestat(self.identity, self.root.stat())
        ):
            raise Access("目录已更换或断开，请重新验证")

    def path(self, name, create=False):
        self.check()
        path = self.root
        for piece in valid(name, internal=True).split("/"):
            candidate = path / piece
            if _linked(candidate):
                raise Access("同步路径包含链接，已停止")
            if create and not os.path.lexists(candidate):
                if any(key(x.name) == key(piece) for x in os.scandir(path)):
                    raise Conflict("存在 Unicode 等价名称，未覆盖")
                if candidate != self.root / name:
                    candidate.mkdir()
            if _linked(candidate) or (os.path.lexists(candidate) and candidate.lstat().st_dev != self.identity.st_dev):
                raise Access("同步路径已变化或跨越了其他挂载点")
            path = candidate
        if not path.is_relative_to(self.root):
            raise Access("文件不在同步目录下")
        return path

    @staticmethod
    def file(st):
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise Access("同步文件含链接、多重硬链接或特殊文件")
        return st.st_size, st.st_mtime_ns

    def files(self, tokens=()):
        self.check()
        todo = [(self.root, "")]
        while todo:
            folder, prefix = todo.pop()
            check_stop(self.stop)
            if _linked(Path(folder)) or canonical(folder).stat().st_dev != self.identity.st_dev:
                raise Access("同步目录已改变")
            with os.scandir(folder) as rows:
                for item in rows:
                    check_stop(self.stop)
                    leaf = item.name
                    if leaf.startswith("."):
                        if re.fullmatch(r"\.mw(-sync)?-[a-f0-9]{32}\.id", leaf) and (
                            prefix or leaf not in tokens
                        ):
                            raise Access("同步范围中存在其他连接的目录标记，请选择不重叠的独立目录")
                        if leaf == ".ndignore":
                            raise Access("同步范围包含被服务器忽略的目录，请另选独立曲库")
                        continue
                    st = item.stat(follow_symlinks=False)
                    if stat.S_ISLNK(st.st_mode) or st.st_dev != self.identity.st_dev:
                        raise Access("发现链接或嵌套挂载点，已中止比较")
                    name = prefix + leaf
                    if stat.S_ISDIR(st.st_mode):
                        todo.append((item.path, name + "/"))
                    elif included(leaf):
                        if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
                            raise Access("同步文件含链接或特殊文件")
                        yield name, st.st_size, st.st_mtime_ns

    def info(self, name):
        try:
            return self.file(self.path(name).lstat())
        except FileNotFoundError:
            return None

    def read(self, name):
        path = self.path(name)
        initial = path.lstat()
        self.file(initial)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            if not os.path.samestat(initial, os.fstat(f.fileno())):
                raise Conflict("打开时文件已改变")
            before = self.file(os.fstat(f.fileno()))
            while data := f.read(1024 * 1024):
                yield data
            if self.file(os.fstat(f.fileno())) != before or self.info(name) != before or not os.path.samestat(initial, path.lstat()):
                raise Conflict("读取期间文件已改变")

    def write(self, name, chunks):
        path = self.path(name, True)
        with path.open("xb") as f:
            try:
                for data in chunks:
                    f.write(data)
                f.flush()
                os.fsync(f.fileno())
            except BaseException:
                f.close()
                if name.endswith(".part"):
                    self.discard(name)
                raise

    def move(self, source, dest):
        if self.info(source) is None:
            raise Conflict("待移动文件不存在")
        src = self.path(source)
        out = self.path(dest, True)
        if os.path.lexists(out):
            raise Conflict("目标已存在，禁止覆盖")
        # The same exclusive publication primitive as the main library handles
        # Darwin APFS, exFAT, and SMB servers lacking RENAME_EXCL support.
        rename_new(src, out)

    def discard(self, name):
        if not re.fullmatch(r"\.mw-[a-f0-9]{32}\.part", name.split("/")[-1]):
            raise Access("只能清理本次生成的暂存文件")
        if self.info(name) is not None:
            self.path(name).unlink()

    def remove_marker(self, name, value):
        if not re.fullmatch(r"\.mw(-sync)?-[a-f0-9]{32}\.id", name) or self.small(name) != value:
            raise Access("无法核对绑定标记")
        self.path(name).unlink()
