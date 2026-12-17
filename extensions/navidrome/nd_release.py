"""Official Navidrome stable releases, verified before any elevation."""

import ctypes
import json
from pathlib import Path
import re
from urllib.request import Request

import windows_update

Access = ValueError
BASE = "0.65.0"
OLDER = "0.64.2"
REPO = "navidrome/navidrome"
API = "https://api.github.com/repos/" + REPO + "/releases"
PINS = {
    BASE: ("06936edfd69ab0cf9f2d806678d1dffcdebc111fa75ba8716003f889bc8aa31a", 133390848),
    OLDER: ("e5eb032ef37ffe62100bd5e374e3d044321e05d36bab65d9785b3598d6a04bd4", 131622912),
}


def number(version):
    if not isinstance(version, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", version
    ):
        raise Access("仅支持稳定版服务器版本号")
    return tuple(map(int, version.split(".")))


def name(version):
    number(version)
    return f"navidrome_{version}_windows_amd64_installer.msi"


def details(version, sha, size):
    if (
        not re.fullmatch(r"[0-9a-f]{64}", sha)
        or type(size) is not int
        or not 1024**2 <= size <= 512 * 1024**2
    ):
        raise Access("官方安装器大小或 SHA-256 不完整")
    filename = name(version)
    return dict(
        version=version,
        sha=sha,
        size=size,
        name=filename,
        url=f"https://github.com/{REPO}/releases/download/v{version}/{filename}",
    )


def release(version=None):
    if version in PINS:
        return details(version, *PINS[version])
    if version:
        number(version)
    api = API + ("/tags/v" + version if version else "/latest")
    with windows_update.urlopen(
        Request(api, headers={"User-Agent": "MusicWorkbench-Windows"}), timeout=15
    ) as r:
        if r.geturl() != api:
            raise Access("服务器端发布源不匹配")
        row = json.loads(r.read(1024**2))
    if (
        not isinstance(row, dict)
        or row.get("prerelease") is not False
        or row.get("draft") is not False
        or not str(row.get("tag_name", "")).startswith("v")
    ):
        raise Access("未找到 Navidrome 官方正式版本")
    tag = row["tag_name"][1:]
    if version and tag != version:
        raise Access("目标版本与官方版本不符")
    filename = name(tag)
    items = [a for a in row.get("assets", []) if isinstance(a, dict) and a.get("name") == filename]
    if len(items) != 1 or not str(items[0].get("digest", "")).startswith("sha256:"):
        raise Access("未找到带 SHA-256 的官方 Windows x64 安装器")
    item = items[0]
    entry = details(tag, item["digest"][7:], item.get("size"))
    if (
        item.get("state") != "uploaded"
        or item.get("browser_download_url") != entry["url"]
        or (tag in PINS and entry != details(tag, *PINS[tag]))
    ):
        raise Access("官方安装器地址或发布摘要已改变")
    return entry


def fetch(entry, destination, cancelled, progress):
    target = Path(destination) / entry["name"]
    try:
        with target.open("xb") as f:
            with windows_update.urlopen(
                Request(entry["url"], headers={"User-Agent": "MusicWorkbench-Windows"}), timeout=30
            ) as source:
                if not windows_update.trusted(source.geturl()):
                    raise Access("安装包下载地址不可信")
                previous = -1
                while True:
                    if cancelled():
                        raise InterruptedError("用户已取消下载")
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
        verify(target, entry)
        return target
    except FileExistsError:
        raise
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def verify(path, entry):
    if path.stat().st_size != entry["size"] or windows_update.digest(path) != entry["sha"]:
        raise Access("安装器 SHA-256 或长度不匹配，未执行")


def inspect_msi(path, version):
    """Read tables through msi.dll in read-only mode. Never run custom actions to inspect a file."""
    api = ctypes.WinDLL("msi")
    handle = ctypes.c_ulong
    db = handle()

    def check(code):
        if code:
            raise Access("无法读取 Windows 安装包信息")

    check(api.MsiOpenDatabaseW(str(path), None, ctypes.byref(db)))

    def rows(query, count):
        view = handle()
        check(api.MsiDatabaseOpenViewW(db, query, ctypes.byref(view)))
        result = []
        try:
            check(api.MsiViewExecute(view, 0))
            while True:
                record = handle()
                code = api.MsiViewFetch(view, ctypes.byref(record))
                if code == 259:
                    break
                check(code)
                try:
                    values = []
                    for idx in range(1, count + 1):
                        data = ctypes.create_unicode_buffer(2048)
                        size = handle(len(data))
                        check(api.MsiRecordGetStringW(record, idx, data, ctypes.byref(size)))
                        values.append(data.value)
                    result.append(values)
                finally:
                    api.MsiCloseHandle(record)
        finally:
            api.MsiCloseHandle(view)
        return result

    try:
        values = dict(rows("SELECT `Property`, `Value` FROM `Property`", 2))
        service = rows("SELECT `Name`, `Arguments` FROM `ServiceInstall`", 2)
        ini = rows("SELECT `FileName`, `Section`, `Key`, `Action` FROM `IniFile`", 4)
        files = rows("SELECT `FileName` FROM `File`", 1)
    finally:
        api.MsiCloseHandle(db)
    product = values.get("ProductCode", "")
    if (
        values.get("ProductName") != "Navidrome"
        or values.get("ProductVersion") != version
        or values.get("UpgradeCode", "").lower() != "{2f154974-1443-41b6-b808-b8be530291b3}"
        or not re.fullmatch(r"\{[A-Fa-f0-9-]{36}\}", product)
        or not {"ND_PORT", "ND_DATAFOLDER", "ND_MUSICFOLDER"}.issubset(values)
        or service
        != [
            [
                "Navidrome",
                'service execute --configfile "[MSI_INSTALLATIONDIRECTORY]navidrome.ini" --logfile "[ND_DATAFOLDER]\\navidrome.log"',
            ]
        ]
        or not {"Navidrome.exe", "ffmpeg.exe", "ffprobe.exe"}.issubset({x[0] for x in files})
        or {tuple(x) for x in ini}
        != {
            ("navidrome.ini", "default", key, "1")
            for key in ("Port", "MusicFolder", "DataFolder", "FFmpegPath")
        }
    ):
        raise Access("上游 MSI 的服务或配置结构发生变化，请等待兼容更新")
    return product
