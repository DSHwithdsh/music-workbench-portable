"""Download an official Mac release and prepare a same-volume app replacement."""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import hashlib
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import time

import app_updater as feed


class Cancelled(Exception):
    pass


def check(cancel):
    if cancel.is_set():
        raise Cancelled()


@dataclass(frozen=True)
class Package:
    version: str
    name: str
    url: str
    checksum: str
    size: int
    digest: str


def package(entry, current):
    selected = feed._mac_release(entry)
    if not selected:
        raise ValueError("找不到有效的 Mac 安装包")
    key, tag, url = selected
    if not tag.endswith("+macos") or key <= feed.parse_version(current):
        raise ValueError("只允许安装更高版本的 Mac 正式版")
    name = url.rsplit("/", 1)[1]
    assets = {}
    for item in entry["assets"]:
        if not isinstance(item, dict) or item.get("name") not in (name, name + ".sha256"):
            continue
        if item["name"] in assets or item.get("state") != "uploaded":
            raise ValueError("安装附件重复或尚未上传完成")
        assets[item["name"]] = item
    dmg = assets[name]
    digest = dmg.get("digest")
    size = dmg.get("size")
    if (not isinstance(digest, str) or not re.fullmatch("sha256:[a-f0-9]{64}", digest)
            or type(size) is not int or not 0 < size <= 2**31):
        raise ValueError("GitHub 缺少有效的 SHA-256 或文件大小，请稍后重试")
    return Package(tag[1:-6], name, url, assets[name + ".sha256"]["browser_download_url"], size, digest[7:])


class AssetRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc not in (
                "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"):
            raise ValueError("下载跳转到了非 GitHub 地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    return build_opener(AssetRedirect()).open(Request(url, headers={"User-Agent": "MusicWorkbench"}), timeout=15)


def download(pkg, folder, cancel, progress):
    # Compare the release digest and the named sidecar before requesting the large file.
    check(cancel)
    with fetch(pkg.checksum) as response:
        data = response.read(4097)
    if len(data) > 4096 or data.decode("utf-8-sig").split() != [pkg.digest, pkg.name]:
        raise ValueError("校验文件与 GitHub 摘要不一致，已停止更新")
    check(cancel)
    path = folder / pkg.name
    digest = hashlib.sha256()
    count = 0
    deadline = time.monotonic() + 1800
    with fetch(pkg.url) as response, path.open("xb") as output:
        while True:
            check(cancel)
            if time.monotonic() > deadline:
                raise TimeoutError("下载时间过长，请重试")
            chunk = response.read1(256 * 1024)
            if not chunk:
                break
            count += len(chunk)
            if count > pkg.size:
                raise ValueError("下载文件超过预期大小")
            output.write(chunk)
            digest.update(chunk)
            progress(count, pkg.size)
    check(cancel)
    if count != pkg.size or digest.hexdigest() != pkg.digest:
        raise ValueError("下载不完整或 SHA-256 不匹配，已停止更新")
    return path


def run(*args):
    subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=180)


@contextmanager
def mounted(image, folder):
    mount = folder / "volume"
    mount.mkdir()
    run("/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-mountpoint", mount, image)
    try:
        yield mount / "MusicWorkbench.app"
    finally:
        for attempt in range(6):
            try:
                run("/usr/bin/hdiutil", "detach", mount)
                break
            except subprocess.CalledProcessError:
                if not mount.is_mount():
                    break
                if attempt == 5:
                    raise
                time.sleep(1)


def validate(app, version):
    if app.is_symlink() or not app.is_dir() or any(p.is_symlink() for p in app.rglob("*")):
        raise ValueError("安装包包含意外链接或缺少应用")
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if (info.get("CFBundleIdentifier") != "io.github.dshwithdsh.musicworkbench"
            or info.get("CFBundleShortVersionString") != version
            or info.get("CFBundleExecutable") != "MusicWorkbench"
            or info.get("MusicWorkbenchBuildChannel")
            or not (app / "Contents/Resources/WorkbenchRuntime.dmg").is_file()):
        raise ValueError("应用标识、版本或运行库不匹配")
    run("/usr/bin/lipo", app / "Contents/MacOS/MusicWorkbench", "-verify_arch", "arm64")
    run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)


def prepare(app, pkg, cancel, progress):
    if (app.suffix != ".app" or not (app / "Contents/MacOS/UpdateHelper").is_file()
            or not os.access(app.parent, os.W_OK) or "AppTranslocation" in app.parts):
        raise ValueError("请将应用复制到可写的应用程序目录，再从那里启动更新")
    validate(app, feed.APP_VERSION)
    with tempfile.TemporaryDirectory(prefix="mwb-download-") as directory:
        folder = Path(directory)
        image = download(pkg, folder, cancel, progress)
        progress(pkg.size, pkg.size)
        stage = Path(tempfile.mkdtemp(prefix=".mwb-update-", dir=app.parent))
        try:
            with mounted(image, folder) as source:
                check(cancel)
                validate(source, pkg.version)
                run("/usr/bin/ditto", source, stage / "MusicWorkbench.app")
            check(cancel)
            validate(stage / "MusicWorkbench.app", pkg.version)
            check(cancel)
            try:
                run(app / "Contents/MacOS/UpdateHelper", "--check", app, stage)
            except (OSError, subprocess.SubprocessError) as error:
                raise ValueError("无法核对应用文件。请保留原件，检查应用包内是否有额外文件。") from error
            check(cancel)
            return stage
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
