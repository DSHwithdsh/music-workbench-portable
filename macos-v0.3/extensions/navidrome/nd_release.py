"""Verify only the official Navidrome Darwin arm64 release. Never extract a tar tree."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
import time
from urllib.request import Request, urlopen

import mac_update
from nd_api import Access

BASE = "0.65.0"
OLDER = "0.64.2"
REPO = "navidrome/navidrome"
API = "https://api.github.com/repos/" + REPO + "/releases"
PINS = {
    BASE: ("f3a4adaa00c983876dff05eca9565a2cf603d067a80d8d5f01fe96af269c8243", 24948598),
    OLDER: ("8b0a7798001453719ad50c12f7025a6044546c4a3568efe51feb296681f29956", 23317421),
}


def number(version):
    if not isinstance(version, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", version
    ):
        raise Access("仅支持稳定版服务器版本号")
    return tuple(map(int, version.split(".")))


def name(version):
    number(version)
    return f"navidrome_{version}_darwin_arm64.tar.gz"


def details(version, sha, size):
    if (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)
            or type(size) is not int or not 1024**2 <= size <= 128 * 1024**2):
        raise Access("官方安装包大小或 SHA-256 不完整")
    filename = name(version)
    return dict(version=version, sha=sha, size=size, name=filename,
                url=f"https://github.com/{REPO}/releases/download/v{version}/{filename}")


def asset(row, filename, url):
    matches = [a for a in row.get("assets", []) if isinstance(a, dict) and a.get("name") == filename]
    if len(matches) != 1:
        raise Access("未找到唯一的官方 Apple Silicon 版附件")
    item = matches[0]
    if (item.get("state") != "uploaded" or item.get("browser_download_url") != url
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(item.get("digest")))
            or type(item.get("size")) is not int):
        raise Access("官方附件的地址或摘要不完整")
    return item["digest"][7:], item["size"]


def release(version=None):
    if version is not None:
        number(version)
        if version in PINS:
            return details(version, *PINS[version])
    api = API + ("/tags/v" + version if version else "/latest")
    with urlopen(Request(api, headers={"User-Agent": "MusicWorkbench-macOS"}), timeout=15) as r:
        if r.geturl() != api:
            raise Access("服务器端发布源不匹配")
        row = json.loads(r.read(1024**2))
    if (not isinstance(row, dict) or row.get("prerelease") is not False or row.get("draft") is not False
            or not isinstance(row.get("assets"), list) or not str(row.get("tag_name", "")).startswith("v")):
        raise Access("未找到 Navidrome 官方正式版")
    tag = row["tag_name"][1:]
    if version and tag != version:
        raise Access("目标版本与官方版本不符")
    filename = name(tag)
    base = f"https://github.com/{REPO}/releases/download/v{tag}/"
    entry = details(tag, *asset(row, filename, base + filename))
    if tag in PINS and entry != details(tag, *PINS[tag]):
        raise Access("官方安装包的摘要已改变")
    manifest = "navidrome_checksums.txt"
    sha, size = asset(row, manifest, base + manifest)
    if not 0 < size <= 512 * 1024:
        raise Access("官方校验文件大小不符")
    with mac_update.fetch(base + manifest) as source:
        data = source.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
        raise Access("官方校验文件与 GitHub 摘要不符")
    lines = [line.split() for line in data.decode("utf-8").splitlines()]
    if [x for x in lines if len(x) == 2 and x[1] == filename] != [[entry["sha"], filename]]:
        raise Access("安装包与官方校验文件不符")
    return entry


def verify(path, entry):
    path = Path(path)
    if path.name != entry["name"] or path.is_symlink() or not path.is_file():
        raise Access("请选择官方原名的 tar.gz 文件")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size != entry["size"]:
            raise Access("安装包大小不符")
        data = f.read(entry["size"] + 1)
    if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha"]:
        raise Access("安装包 SHA-256 不符，未执行")
    return data


def fetch(entry, destination, cancelled, progress):
    target = Path(destination) / entry["name"]
    if entry != details(entry["version"], entry["sha"], entry["size"]):
        raise Access("安装包来源不匹配")
    deadline = time.monotonic() + 600
    with target.open("xb") as f:
        try:
            with mac_update.fetch(entry["url"]) as source:
                previous = -1
                while True:
                    if cancelled():
                        raise InterruptedError("下载已取消")
                    if time.monotonic() > deadline:
                        raise TimeoutError("服务器安装包下载超时")
                    buf = source.read(min(512 * 1024, 1 + entry["size"] - f.tell()))
                    if not buf:
                        break
                    f.write(buf)
                    if f.tell() > entry["size"]:
                        raise Access("下载超过声明长度")
                    pct = f.tell() * 100 // entry["size"]
                    if previous != pct:
                        progress(pct)
                        previous = pct
            f.flush()
            verify(target, entry)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
    return target


def unpack(path, entry, destination):
    """No archive path, owner, permissions or links are applied to the filesystem."""
    data = verify(path, entry)
    contents = None
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            total = 0
            for i, member in enumerate(archive):
                total += member.size
                if i > 64 or total > 256 * 1024**2 or not member.isfile() or member.size < 0:
                    raise Access("安装包包含不支持的内容")
                if member.name in ("navidrome", "./navidrome"):
                    if contents is not None or not 1024**2 <= member.size <= 192 * 1024**2:
                        raise Access("服务器程序数量或大小异常")
                    with archive.extractfile(member) as f:
                        contents = f.read(member.size + 1)
                    if len(contents) != member.size:
                        raise Access("服务器程序不完整")
    except (tarfile.TarError, EOFError) as exc:
        raise Access("无法读取服务器安装包") from exc
    if not contents:
        raise Access("未找到服务器程序")
    with Path(destination).open("xb") as f:
        f.write(contents)
        f.flush()
        os.fchmod(f.fileno(), 0o700)
        os.fsync(f.fileno())
    for args in (("/usr/bin/lipo", destination, "-verify_arch", "arm64"),
                 ("/usr/bin/codesign", "--verify", "--strict", destination)):
        if subprocess.run(args, capture_output=True, timeout=30).returncode:
            raise Access("服务器程序架构或本地签名校验失败")
    return hashlib.sha256(contents).hexdigest()
