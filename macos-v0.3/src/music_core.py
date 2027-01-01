"""Local AMDL + fre:ac pipeline. verified native transcoding and downloads."""
from __future__ import annotations

import concurrent.futures
from contextlib import suppress
import dataclasses
import errno
import hashlib
import json
import os
import re
import selectors
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import cache_manager
import freac_engine as engine
from mac_files import remove_entry, remove_private_tree, same_path_spelling

from mac_runtime import ROOT, tool, freac, process_env
CONFIG = ROOT / "settings.json"
AUDIO_EXTENSIONS = {".m4a", ".flac", ".wav", ".aiff", ".aif", ".alac", ".mp3", ".aac", ".ogg", ".opus", ".wma", ".wv", ".ape"}
LOSSLESS = {"alac", "flac", "wavpack", "ape"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


SERVICE_OPTION_LABELS = {
    "auto_open_service_on_startup": "启动应用时自动打开解密服务",
    "auto_open_service_before_download": "下载前自动打开解密服务（端口就绪后自动开始下载）",
    "auto_close_service_after_download": "下载完成后自动关闭本应用启动的独立解密服务",
}
SERVICE_OPTIONS = SERVICE_OPTION_LABELS
FOLDER_LAYOUT_LABELS = {
    "artist_album": "简洁：艺人 / 专辑",
    "flat_album": "单层：艺人 - 专辑",
    "flat": "扁平：直接放在输出目录",
    "legacy_task": "旧版任务目录",
}
AUTOMATION_OPTIONS = {
    "skip_existing_downloads": "跳过曲库中已校验的下载",
    "auto_tag_after_download": "自动补全标签和封面（仅填空白，保留已有标签和封面）",
    "auto_embed_lyrics_after_download": "自动嵌入歌词",
    "auto_organize_after_download": "按模板整理成品",
}
# The stop button text follows the stage the pipeline reports, never the phase wording.
STOP_LABELS = {"download": "当前链接完成后停止", "convert": "完成当前曲目后停止"}
# Displayed status → table tags. Colours come from these tags only; no substring matching.
# "canceled"/"pending" name the state, the trailing tag is the one the theme already repaints.
STATUS_TAGS = {
    "完成": ("ok",),
    "失败": ("failed",),
    "已取消": ("canceled", "skipped"),
    "待归档": ("pending", "review"),
    "已跳过": ("skipped",),
    "已验证并跳过": ("skipped",),
}
# One subprocess may run for 30 minutes before it is terminated and reported as failed.
DEFAULT_PROCESS_TIMEOUT = 1800


def status_tags(status):
    """Return the table tags for a displayed status; unknown states stay untinted."""
    return STATUS_TAGS.get(status, (str(status),))


def visible_result(result, library):
    """Keep temporary audio in the report, but never expose it as a finished row."""
    output = result.get("output")
    if output:
        try:
            path = Path(output)
            staging = Path(library).resolve() / ".staging"
            if path.is_relative_to(staging) or path.resolve().is_relative_to(staging):
                status = result.get("status")
                return dict(result, output="", status=status if status in ("失败", "已取消") else "待归档")
        except (OSError, RuntimeError, TypeError, ValueError):
            return dict(result, output="", status="需检查")
    return result


def process_timeout(settings):
    for value in (os.environ.get("MUSIC_WORKBENCH_PROCESS_TIMEOUT"), getattr(settings, "process_timeout", None),
                  DEFAULT_PROCESS_TIMEOUT):
        try:
            if value is not None and int(value) > 0:
                return int(value)
        except (TypeError, ValueError):
            continue
    return DEFAULT_PROCESS_TIMEOUT


class ProcessInterrupted(RuntimeError):
    """A subprocess ended because of its deadline or a confirmed force stop."""


class TaskCanceled(ProcessInterrupted):
    """A user stop, distinct from a deadline or a broken source file."""


@dataclasses.dataclass
class Settings:
    amdl_root: str = str(ROOT / "tools/amdl")
    freac: str = str(freac())
    aac_encoder: str = "fdkaac"
    output: str = str(Path.home() / "Music/MusicWorkbench")
    workers: int = 4
    storefront: str = "us"
    musictag: str = ""
    auto_open_service_on_startup: bool = False
    auto_open_service_before_download: bool = False
    auto_close_service_after_download: bool = False
    skip_existing_downloads: bool = True
    auto_tag_after_download: bool = False
    auto_embed_lyrics_after_download: bool = False
    auto_organize_after_download: bool = False
    organize_template: str = "{album_artist}/{album}/{track:02d} - {title}"
    process_timeout: int = DEFAULT_PROCESS_TIMEOUT

    transcode_presets: list[dict] = dataclasses.field(default_factory=list)
    active_transcode_preset: str = "aac_256"
    dsp_sample_rate: str = "original"
    dsp_bit_depth: str = "original"
    dsp_loudness: str = "none"
    folder_layout: str = "artist_album"
    transcode_output: str = ""
    cache_max_mb: int = 256
    log_max_mb: int = 64
    tag_backup_max_mb: int = 512
    cache_max_age_days: int = 30

    def __post_init__(self):
        for key in ("cache_max_mb", "log_max_mb", "tag_backup_max_mb", "cache_max_age_days"):
            value = getattr(self, key)
            if type(value) is not int or value < 1 or (key == "cache_max_mb" and value not in cache_manager.LIMITS):
                setattr(self, key, self.__dataclass_fields__[key].default)
        self.transcode_output = self.transcode_output.strip()
        if self.transcode_output and not Path(self.transcode_output).is_absolute():
            self.transcode_output = str((ROOT / self.transcode_output).resolve())
        try:
            self.process_timeout = max(60, int(self.process_timeout))
        except (TypeError, ValueError):
            self.process_timeout = DEFAULT_PROCESS_TIMEOUT
        if self.aac_encoder not in {"fdkaac", "coreaudio"}:
            raise ValueError("AAC 编码器须为 coreaudio 或 fdkaac")
        if self.folder_layout not in FOLDER_LAYOUT_LABELS:
            self.folder_layout = "artist_album"
        self.active_transcode_preset = engine.resolve_profile(self.active_transcode_preset, self.transcode_presets).id
        engine.DspOptions.from_settings(self)
        for key in (*SERVICE_OPTIONS, *AUTOMATION_OPTIONS):
            value = str(getattr(self, key)).strip().lower()
            setattr(self, key, value in ("true", "1", "yes", "on"))

    @property
    def downloader(self):
        return Path(self.amdl_root) / "downloader"

    @property
    def ffmpeg(self):
        return tool("ffmpeg")

    @property
    def service_script(self):
        return ROOT / "打开独立解密服务.command"

    @property
    def effective_transcode_output(self) -> Path:
        return Path(self.transcode_output) if self.transcode_output.strip() else Path(self.output)

    @classmethod
    def load(cls):
        if not CONFIG.exists():
            return cls()
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        # Tool locations are internal. Never follow paths from old settings.
        data.pop("freac", None)
        data.pop("amdl_root", None)
        for key in ("output", "musictag", "transcode_output"):
            if data.get(key) and not Path(data[key]).is_absolute():
                data[key] = str(ROOT / data[key])
        return cls(**{f.name: data[f.name] for f in dataclasses.fields(cls) if f.name in data})

    def save(self):
        data = dataclasses.asdict(self)
        data.pop("freac", None)
        data.pop("amdl_root", None)
        for key in ("output", "musictag", "transcode_output"):
            if not data.get(key):
                continue
            path = Path(data[key]).resolve()
            if path.is_relative_to(ROOT):
                data[key] = path.relative_to(ROOT).as_posix()
        atomic_json(CONFIG, data)

    def check(self, download=False):
        if not 1 <= int(self.workers) <= 10:
            raise ValueError("并行曲目数必须在 1–10 之间")
        if download and not re.fullmatch(r"[a-z]{2}", self.storefront):
            raise ValueError("商店地区须为两位小写字母，例如 us、cn、jp")
        for name, path in [("fre:ac", Path(self.freac)), ("FFmpeg", self.ffmpeg)]:
            if not path.is_file():
                raise ValueError(f"找不到 {name}：{path}")
        if download:
            if not self.downloader.is_file():
                raise ValueError(f"找不到 AMDL 下载引擎：{self.downloader}")
            if not (self.downloader.parent / "config.yaml").is_file():
                raise ValueError("AMDL 引擎旁缺少 config.yaml")
        if not str(self.output).strip() or not Path(self.output).is_absolute():
            raise ValueError("请选择音乐库的绝对路径")
        if not download and self.transcode_output:
            path = self.effective_transcode_output
            if not path.is_absolute() or (path.exists() and not path.is_dir()):
                raise ValueError(f"请选择有效的转码输出目录：{path}")


def _darwin_rename_exclusive(source, destination):
    import ctypes
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(os.fsencode(source), os.fsencode(destination), 0x4):  # RENAME_EXCL
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), destination)


def _darwin_copy_file(src, dst):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    check = libc.copyfile
    check.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32)
    copy = libc.fcopyfile
    copy.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
    # Request an ACL or extended attributes (including Finder metadata) only when present.
    acl, stat_info, xattrs, data, check_only = 1, 2, 4, 8, 1 << 16
    metadata = check(os.fsencode(src.name), None, None, check_only | acl | xattrs)
    if metadata < 0 or copy(src.fileno(), dst.fileno(), None, data | stat_info | metadata):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), dst.name)


def _unlink_if_owned(path, owned, *, failure=None):
    try:
        actual = os.lstat(path)
        if not os.path.samestat(actual, owned):
            if failure is not None:
                failure.add_note(f"保留身份不同的目标文件 {path}；打开文件 "
                                 f"dev={owned.st_dev} ino={owned.st_ino} size={owned.st_size}，路径 "
                                 f"dev={actual.st_dev} ino={actual.st_ino} size={actual.st_size}")
            return False
        remove_entry(path, expected=owned)
    except FileNotFoundError:
        pass
    return True


def _copy_new_on_volume(source, destination, before):
    if not stat.S_ISREG(before.st_mode):
        raise OSError(errno.ENOTSUP, "此卷仅支持移动普通文件", source)
    if before.st_dev != os.stat(Path(destination).parent).st_dev:
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), destination)
    owned = None
    try:
        with open(source, "rb", buffering=0) as src:
            if not os.path.samestat(os.fstat(src.fileno()), before):
                raise OSError(errno.EBUSY, "源文件已更换", source)
            # On exFAT, write only through the descriptor this process exclusively created.
            # A competing rename must never redirect our writes to somebody else's file.
            with open(destination, "xb", buffering=0) as dst:
                try:
                    _darwin_copy_file(src, dst)
                    os.fsync(dst.fileno())
                except BaseException as error:
                    # FSKit can renumber an exFAT file when a dirty first cluster is committed.
                    # Check the live descriptor before closing it. A full disk can also reject fsync.
                    if os.name != "nt":
                        if not _unlink_if_owned(destination, os.fstat(dst.fileno())):
                            try:
                                os.fsync(dst.fileno())
                            except OSError as sync_error:
                                error.add_note(f"同步未完成的文件时出错：{sync_error}")
                            _unlink_if_owned(destination, os.fstat(dst.fileno()), failure=error)
                    else:
                        owned = os.fstat(dst.fileno())
                    raise
                else:
                    owned = os.fstat(dst.fileno())
        current = os.lstat(source)
        if (not os.path.samestat(current, before) or current.st_mtime_ns != before.st_mtime_ns
                or current.st_size != before.st_size or owned.st_size != before.st_size):
            raise OSError(errno.EBUSY, "文件在移动期间发生变化", source)
        if not os.path.samestat(os.lstat(destination), owned):
            raise FileExistsError(errno.EEXIST, "目标文件已更换", destination)
        remove_entry(source, expected=before)
        return owned
    except BaseException as error:
        if owned is not None:
            _unlink_if_owned(destination, owned, failure=error)
        raise


def rename_new(source, destination):
    """Publish a same-volume file exclusively and return its published identity."""
    identity = os.lstat(source)
    if sys.platform == "darwin":
        try:
            _darwin_rename_exclusive(source, destination)
        except OSError as exc:
            if exc.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS):
                raise
            return _copy_new_on_volume(source, destination, identity)
    elif os.name == "nt":
        os.rename(source, destination)
    else:
        os.link(source, destination)
        try:
            os.unlink(source)
        except OSError:
            _unlink_if_owned(destination, identity)
            raise
    return identity


def atomic_json(path: Path, data, *, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        (rename_new if exclusive else os.replace)(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def redact(text):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "[已隐藏令牌]", text)
    if re.search(r"(?i)(?:authorization|media[-_ ]user[-_ ]token|password|passwd|bearer)\s*[:= ]", text):
        return "[含认证信息的日志行已隐藏]"
    return text


def service_status():
    result = {}
    for port in (10020, 20020):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                result[port] = True
        except OSError:
            result[port] = False
    return result


def parse_links(text):
    text = re.sub(r"\[[^\]]*\]\((https://music\.apple\.com/[^\s)]+)\)", r"\1", text)
    links = []
    for value in text.split():
        value = value.strip("\ufeff\"'<>，,；;")
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.netloc.lower() != "music.apple.com":
            raise ValueError(f"请输入完整的 https://music.apple.com/ 链接：{value}")
        if not re.search(r"/(album|playlist|song)/", parts.path):
            raise ValueError("目前支持专辑、歌单和单曲链接；艺人页请使用原 AMDL")
        if value not in links:
            links.append(value)
    if not links:
        raise ValueError("请先粘贴至少一个 Apple Music 链接")
    return links


def download_command(settings, url, folder):
    args = [str(settings.downloader), "-codec-preference", "alac",
            "-alac-save-folder", str(folder), "-storefront", settings.storefront]
    parsed = urlsplit(url)
    if "i" in parse_qs(parsed.query) or "/song/" in parsed.path:
        args.append("-song")
    return args + [url]


def download_item(value):
    item = {"url": value} if isinstance(value, str) else dict(value)
    parts = urlsplit(item["url"])
    song = parse_qs(parts.query).get("i", [""])[0]
    if "/song/" in parts.path:
        song = parts.path.rstrip("/").rsplit("/", 1)[-1]
    item.setdefault("kind", "song" if song else "playlist" if "/playlist/" in parts.path else "album")
    item.setdefault("adamId", song)
    return item


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def find_library_duplicates(items, library_index):
    """Return candidate paths by URL. Require all numbered tracks for an album."""
    matches = {}
    by_id, by_name, by_album = {}, {}, {}
    for t in library_index:
        if t.get("adamId"):
            by_id.setdefault(str(t["adamId"]), []).append(t["path"])
        artist, title = normalized(t.get("artist")), normalized(t.get("title"))
        by_name.setdefault((artist, title), []).append(t["path"])
        album_artist = normalized(t.get("album_artist")) or artist
        for name in {normalized(t.get("album")), normalized(Path(t["path"]).parent.name)}:
            by_album.setdefault((album_artist, name), []).append(t)
    for value in items:
        item = download_item(value)
        artist, title = normalized(item.get("artist")), normalized(item.get("title"))
        if item["kind"] == "song":
            paths = by_id.get(str(item["adamId"])) or (by_name.get((artist, title)) if artist and title else [])
            if paths:
                matches[item["url"]] = list(paths)
        elif item["kind"] == "album" and artist and item.get("trackCount"):
            tracks = by_album.get((artist, normalized(item.get("album") or title)), [])
            numbered = {str(t.get("track")): t["path"] for t in tracks if str(t.get("disc") or "1") == "1"}
            numbers = [str(i + 1) for i in range(int(item["trackCount"]))]
            if numbers and all(n in numbered for n in numbers):
                matches[item["url"]] = [numbered[n] for n in numbers]
    return matches


ERROR_LINE = re.compile(r"Invalid CKC|decryptFragment: EOF|More than one device|\b(?:failed|error)\s*[:=]|"
                        r"\bFailed to\b|\b(?:failed|error)\s+[1-9]\d*|^\s*(?:error|failed)\s*$", re.I)


def parse_download_line(line):
    info = {}
    if line.startswith("AMDL_PROGRESS::"):
        try:
            data = json.loads(line.partition("::")[2])
            if not isinstance(data, dict):
                return {}
        except ValueError:
            return {}
        data = {str(k).lower().replace("_", ""): v for k, v in data.items()}
        state = str(data.get("status", "")).strip().casefold()
        event = data.get("type")
        if event in ("track_complete", "track_skip", "track_error"):
            state = {"track_complete": "complete", "track_skip": "skip", "track_error": "error"}[event]
        if state in ("error", "failed", "failure"):
            info.update(status="失败", detail=str(data.get("message") or data.get("reason") or state))
        elif state in ("skip", "skipped", "complete", "completed", "success", "done"):
            info.update(status="已跳过" if state.startswith("skip") else "完成", progress=100)
        for field, keys in {"title": ("name", "trackname", "title"), "adamId": ("adamid", "trackid", "songid"),
                            "number": ("tracknum", "tracknumber"), "quality": ("streamgroup", "codec", "quality")}.items():
            for key in keys:
                if data.get(key):
                    info[field] = str(data[key])
                    break
        line = " ".join(str(data.get(k, "")) for k in ("status", "message", "error", "streamgroup", "codec", "quality"))
        if data.get("error"):
            info.update(status="失败", detail=str(data["error"]))
        percent = data.get("percent", data.get("progress", data.get("percentage")))
        if percent is None and isinstance(data.get("downloadedbytes"), (float, int)) and isinstance(data.get("totalbytes"), (float, int)) and data["totalbytes"] > 0:
            percent = data["downloadedbytes"] * 100 / data["totalbytes"]
        if percent is not None:
            line += " " + str(percent).rstrip("%") + "%"
        if data.get("bitdepth") and data.get("samplerate"):
            try:
                rate = float(data["samplerate"])
                info["quality"] = f'{data.get("codec", "ALAC")} {data["bitdepth"]}-bit/{rate / 1000 if rate > 1000 else rate:g}kHz'
            except (ValueError, TypeError):
                pass
        group = re.search(r"audio-(alac|flac)-[\w-]*?(\d{4,6})-(\d{1,2})\b", str(data.get("streamgroup", "")), re.I)
        if group:
            info["quality"] = f"{group[1].upper()} {group[3]}-bit/{int(group[2]) / 1000:g}kHz"
        if "status" in info:
            return info
    percent = re.search(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*%", line)
    if percent:
        info["progress"] = min(100, int(float(percent[1])))
    quality = re.search(r"\b(?:ALAC|FLAC)\s+\d+[- ]?bit\s*[/· ]\s*[\d.]+\s*kHz|\bAAC(?:[- ]LC)?\s*\d+\s*k(?:bps)?|(?:Hi[- ]Res\s+)?Lossless", line, re.I)
    if quality and not ("quality" in info and "-bit/" in info["quality"]):
        info["quality"] = quality.group().strip()
    if ERROR_LINE.search(line):
        info.update(status="失败", detail=line.strip())
    elif re.search(r"\b(?:skipped|already (?:exists|downloaded))\b|已跳过", line, re.I):
        info.update(status="已跳过", progress=100)
    elif re.search(r"\b(?:completed|download complete|finished downloading)\b|下载完成", line, re.I):
        info.update(status="完成", progress=100)
    return info


def failed_download_urls(rows):
    return list(dict.fromkeys(r["url"] for r in rows if r["status"] == "失败" and r.get("url") and not r.get("aggregate")))


def file_hash(path, *, cancel=None):
    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise TaskCanceled("已取消文件校验")

    check_cancel()
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            check_cancel()
            digest.update(block)
    check_cancel()
    return digest.hexdigest()


def _sidecar_prefix(source, candidate):
    """Only a byte-for-byte prefix can be a leftover non-atomic copy."""
    if (source.is_symlink() or candidate.is_symlink() or not source.is_file() or not candidate.is_file()
            or candidate.stat().st_size > source.stat().st_size):
        return False
    with source.open("rb") as original, candidate.open("rb") as existing:
        for chunk in iter(lambda: existing.read(64 * 1024), b""):
            if original.read(len(chunk)) != chunk:
                return False
    return True


def _sidecar_digests(source, target, *, legacy=False):
    digests = {}
    for suffix in (".lrc", ".txt"):
        src, dst = source.with_suffix(suffix), target.with_suffix(suffix)
        if src.is_symlink() or not src.is_file():
            continue
        if os.path.lexists(dst) and (not legacy or not _sidecar_prefix(src, dst)):
            continue
        digests[suffix] = file_hash(src)
    return digests


def _verify_sidecars(source, target, digests, *, retry=False):
    retained = []
    for suffix in (".lrc", ".txt"):
        if suffix not in digests:
            continue
        src, dst = source.with_suffix(suffix), target.with_suffix(suffix)
        expected = digests[suffix]
        if dst.is_symlink() or (dst.exists() and not dst.is_file()):
            raise FileExistsError(f"歌词目标不是普通文件，已保留 {dst}")
        previous = file_hash(dst) if dst.exists() else None
        if previous == expected:
            continue
        if previous is not None and (not retry or not _sidecar_prefix(src, dst)):
            retained.append(suffix)
            continue
        if src.is_symlink() or not src.is_file():
            raise ValueError(f"歌词源文件已变化，请检查 {src}")
        temp = dst.with_name(".amdl-sidecar-" + uuid.uuid4().hex)
        try:
            with src.open("rb") as reader, temp.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            if file_hash(temp) != expected:
                raise ValueError(f"歌词复制校验失败或源文件已变化：{src}")
            if previous is None:
                rename_new(temp, dst)  # Atomic, without replacing a late arrival.
            elif not _sidecar_prefix(temp, dst) or file_hash(dst) != previous:
                raise FileExistsError(f"歌词文件在校验期间发生变化，未覆盖：{dst}")
            else:
                os.replace(temp, dst)
        finally:
            temp.unlink(missing_ok=True)
    return " · 已保留改动的歌词 " + "、".join(retained) if retained else ""


def source_identity(path):
    path = Path(path).resolve()
    stat = path.stat()
    return {"path": str(path), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
            "sha256": file_hash(path)}


@dataclasses.dataclass
class AudioInfo:
    codec: str
    rate: int
    layout: str
    duration: float
    profile: str = ""
    bits: int = 0


@dataclasses.dataclass
class Result:
    source: str
    preset: str
    status: str
    output: str = ""
    detail: str = ""


class Pipeline:
    def __init__(self, settings, emit=None):
        self.settings = settings
        self.emit = emit or (lambda kind, value: None)
        self.stop = threading.Event()
        self.kill = threading.Event()
        self.process_timeout = process_timeout(settings)
        self.results = []
        self.downloads = []
        self.active_download = None
        self.on_archived = None
        self.stream_rows = {}
        self.stream_key = None
        self.lock = threading.Lock()
        self.output_owners = {}
        self.id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        self.log_dir = ROOT / "logs"
        self.log_dir.mkdir(exist_ok=True)
        self.log_path = self.log_dir / (self.id + ".log")
        self.report_path = self.log_dir / (self.id + ".json")

    def log(self, line):
        line = redact(str(line)).strip()
        if self.active_download and line:
            update = parse_download_line(line)
            if update:
                parent = self.active_download
                if parent["kind"] != "song" and update.get("adamId", "").isdigit():
                    country = urlsplit(parent["url"]).path.split("/")[1]
                    self.stream_key = f'https://music.apple.com/{country}/song/id/{update["adamId"]}'
                elif parent["kind"] != "song" and update.get("number", "").isdigit():
                    self.stream_key = parent["url"].split("#")[0] + "#mw-track-" + update["number"]
                key = self.stream_key or parent["url"]
                row = self.stream_rows.setdefault(key, {"url": key, "title": parent.get("title") or key,
                                                         "status": "下载中", "progress": 0})
                if row["status"] == "失败":
                    update.pop("status", None)
                if update.get("quality") in ("ALAC", "FLAC", "AAC") and row.get("quality", "").startswith(update["quality"] + " "):
                    update.pop("quality")
                row.update(update)
                self.emit("queue_item", dict(row))
        if line:
            try:
                with self.lock, self.log_path.open("a", encoding="utf-8") as handle:
                    handle.write(f"[{datetime.now():%H:%M:%S}] {line}\n")
            except OSError:
                if not getattr(self, "log_write_failed", False):
                    self.log_write_failed = True
                    self.emit("log", "日志文件写入失败，任务将继续运行。")
            self.emit("log", line)

    @staticmethod
    def _terminate(proc):
        # This child owns a new session, so only helpers for this invocation receive signals.
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        # A helper may own stdout after the group leader exits. Wait for both
        # EOF and the leader before deciding whether the grace period sufficed.
        # communicate uses the same pipe, but we never consume buffered output
        # through its file object elsewhere; remaining bytes are disposable here.
        try:
            proc.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)

    def force_stop(self):
        """End the running subprocess now; unfinished files stay in the task staging folder."""
        self.stop.set()
        self.kill.set()
        # Each worker observes this event. The UI thread never waits for a child.

    def run_process(self, args, cwd=None, stream=False, *, timeout=None):
        """Drain output while enforcing the deadline, even if the child closes stdout early."""
        if self.kill.is_set():
            raise TaskCanceled("已强制终止当前任务")
        limit = self.process_timeout if timeout is None else timeout
        deadline = time.monotonic() + limit if limit else None
        chunks, pending = [], bytearray()
        with subprocess.Popen([str(x) for x in args], cwd=cwd, env=process_env(self.settings.ffmpeg),
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, start_new_session=True) as proc, selectors.DefaultSelector() as selector:
            try:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while selector.get_map() or proc.poll() is None:
                    if self.kill.is_set():
                        raise TaskCanceled("已强制终止当前任务")
                    remaining = deadline - time.monotonic() if deadline is not None else 0.2
                    if remaining <= 0:
                        raise ProcessInterrupted(f"处理超时（{limit:g} 秒），已终止进程")
                    wait = min(0.2, remaining)
                    if not selector.get_map():
                        with suppress(subprocess.TimeoutExpired):
                            proc.wait(timeout=wait)  # stdout closed before the child exited
                        continue
                    if not selector.select(wait):
                        continue
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        selector.unregister(proc.stdout)
                        continue
                    chunks.append(chunk)
                    if stream:
                        pending.extend(chunk)
                        lines = re.split(br"[\r\n]", pending)
                        pending = bytearray(lines.pop())
                        for line in lines:
                            if line:
                                self.log(line.decode("utf-8", errors="replace"))
                if stream and pending:
                    self.log(pending.decode("utf-8", errors="replace"))
                return proc.wait(), b"".join(chunks).decode("utf-8", errors="replace")
            except BaseException:
                self._terminate(proc)
                raise

    def probe(self, path):
        _, output = self.run_process([self.settings.ffmpeg, "-hide_banner", "-nostdin", "-i", path])
        # Match only stream descriptions, never titles or other metadata.
        audio = re.search(r"^\s*Stream #\S+.*?: Audio: (\w+)(?: \(([^)]*)\))?.*?, (\d+) Hz, ([^,\r\n]+)", output, re.M)
        duration = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", output)
        if not audio or not duration:
            raise ValueError(f"无法识别完整音频：{Path(path).name}")
        seconds = int(duration[1]) * 3600 + int(duration[2]) * 60 + float(duration[3])
        if seconds <= 0:
            raise ValueError("音频时长为零")
        stream = output[audio.start():].splitlines()[0]
        depth = re.search(r"\((\d+) bit\)", stream) or re.search(r", (?:s|u|pcm_s)(8|16|24|32|64)", stream)
        return AudioInfo(audio[1], int(audio[3]), audio[4].strip(), seconds, audio[2] or "", int(depth[1]) if depth else 0)

    def validate_audio(self, path):
        code, output = self.run_process([self.settings.ffmpeg, "-hide_banner", "-nostdin", "-v", "error",
                                         "-xerror", "-err_detect", "explode", "-i", path,
                                         "-map", "0:a:0", "-vn", "-sn", "-dn", "-f", "null", "-"])
        # Cover art is excluded; a real decode error must never be published.
        if code:
            raise ValueError("音频完整性校验失败：" + redact(output[-1200:]))

    def pcm_hash(self, path):
        code, output = self.run_process([self.settings.ffmpeg, "-nostdin", "-v", "error", "-xerror",
                                         "-i", path, "-map", "0:a:0", "-c:a", "pcm_s32le",
                                         "-f", "hash", "-hash", "sha256", "-"])
        match = re.search(r"SHA256=([a-fA-F0-9]{64})", output)
        if code or not match:
            raise ValueError("PCM 校验失败：" + redact(output[-800:]))
        return match[1]

    def record(self, result):
        with self.lock:
            self.results.append(result)
        self.emit("result", visible_result(dataclasses.asdict(result), self.settings.output))
        self.log(f"{result.status} | {result.preset.upper()} | {Path(result.source).name} | {result.detail}")

    def prepare_source(self, source):
        info = self.probe(source)
        lossy = info.codec not in LOSSLESS and not info.codec.startswith("pcm_")
        if info.codec == "wavpack":
            # WavPack's HYBRID_FLAG marks a potentially lossy primary stream.
            with source.open("rb") as handle:
                header = handle.read(32)
            if header.startswith(b"wvpk") and int.from_bytes(header[24:28], "little") & 8:
                lossy = True
        if lossy:
            raise ValueError(f"输入为有损 {info.codec}，已跳过，避免有损转无损或再次有损编码")
        identity = source_identity(source)
        self.validate_audio(source)
        return info, identity

    @staticmethod
    def _receipt_owner(path):
        receipt = path.with_name(path.name + ".amdl.json")
        with suppress(OSError, ValueError, KeyError, TypeError, IndexError):
            if (not path.is_symlink() and path.is_file() and not receipt.is_symlink()
                    and receipt.is_file() and receipt.stat().st_size <= 1024 * 1024):
                record = json.loads(receipt.read_text(encoding="utf-8"))
                spec = record["spec"]
                return Path(record["source"]["path"]), spec["interval"][0] if "interval" in spec else None
        return None

    def title_target(self, target, source, segment):
        # Concurrent tracks and repeated CUE titles must never share an output.
        owner = (Path(source).resolve(), segment.start_sec if segment else None)
        def belongs_to_input(other):
            return other is not None and owner[1] == other[1] and same_path_spelling(owner[0], other[0])

        with self.lock:
            # 0.3.6 used the original file stem or a numbered CUE title. Only
            # reuse the old path for this input. encode still validates the
            # complete source identity, settings, file hash and decodability.
            if not os.path.lexists(target):
                legacy = Path(source).stem
                if segment:
                    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", segment.title)[:150].rstrip(". ")
                    legacy = f"{segment.number:02} - {title or 'Track'}"
                previous = target.with_name(legacy + target.suffix)
                if previous != target and belongs_to_input(self._receipt_owner(previous)):
                    target = previous
            candidate = target
            number = 1
            while True:
                key = unicodedata.normalize("NFC", str(candidate)).casefold()
                other = self.output_owners.get(key) or self._receipt_owner(candidate)
                if other is None or belongs_to_input(other):
                    self.output_owners[key] = owner
                    return candidate
                number += 1
                candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")

    def encode(self, source, target, profile, dsp, prepared, *, segment=None, metadata=None, cue_spec=None,
               result_id=None, source_pcm=None):
        """Verify an existing receipt or publish a fully decoded, tagged staging file."""
        info, identity = prepared
        preset = result_id or profile.id
        target = self.title_target(target, source, segment)
        receipt = target.with_name(target.name + ".amdl.json")
        if target.is_symlink() or receipt.is_symlink() or (receipt.exists() and not target.exists()):
            raise FileExistsError(f"目标或校验记录存在冲突，未覆盖：{target}")
        spec = {"version": 2, "encoder": profile.format, "bitrate": profile.bitrate,
                "compression": profile.compression, "vbr_quality": profile.vbr_quality, "dsp": dataclasses.asdict(dsp)}
        if profile.format == "aac":
            # AAC-LC allows 6144 bits per channel per 1024 samples. FFmpeg
            # silently caps higher requests at our error-only log level.
            rate = info.rate if dsp.sample_rate == "original" else int(dsp.sample_rate)
            channels = 1 if info.layout in ("mono", "1 channels") else 2
            if profile.bitrate * 1000 > 6 * min(rate, 96000) * channels:
                raise ValueError(f"{rate} Hz、{channels} 声道无法达到 AAC {profile.bitrate} kb/s，请降低码率或提高输出采样率")
            spec["aac_encoder"] = self.settings.aac_encoder
        if segment:
            spec.update(interval=[segment.start_sec, segment.end_sec], cue=cue_spec)
        if target.exists():
            if not receipt.is_file():
                raise FileExistsError(f"目标已存在且无本工具记录，未覆盖：{target}")
            old = json.loads(receipt.read_text(encoding="utf-8"))
            compatible = [spec]
            # v0.2 used 128 kb/s per channel. Its mono files therefore differ from the 256 kb/s preset.
            legacy_match = profile.id == "flac" or (profile.id == "aac_256" and info.layout in ("stereo", "2 channels"))
            if legacy_match and not segment and dsp == engine.DspOptions() and profile == engine.resolve_profile(profile.id):
                kind = profile.format
                legacy = {"encoder": kind, "profile": "FLAC level 6" if kind == "flac" else "AAC-LC 128kbps/channel"}
                compatible.append(dict(legacy, version=1))
                compatible.append(dict(legacy, version=2, implementation="flac" if kind == "flac" else self.settings.aac_encoder))
            previous = old.get("source")
            same_source = (isinstance(previous, dict) and isinstance(previous.get("path"), str)
                           and same_path_spelling(previous["path"], identity["path"])
                           and {**previous, "path": identity["path"]} == identity)
            if not same_source or old.get("spec") not in compatible or old.get("sha256") != file_hash(target):
                raise FileExistsError(f"已有成品或源文件发生变化，未覆盖；请换输出目录或移走旧文件：{target}")
            self.validate_audio(target)
            sidecar_note = ""
            if not segment:
                if "sidecars" not in old:
                    old["sidecars"] = _sidecar_digests(source, target, legacy=True)
                    atomic_json(receipt, old)
                sidecar_note = _verify_sidecars(source, target, old["sidecars"], retry=True)
            return Result(str(source), preset, "已验证并跳过", str(target),
                          target.name + old.get("metadata_note", "") + sidecar_note)
        target.parent.mkdir(parents=True, exist_ok=True)
        stage_dir = target.parent / (".amdl-stage-" + uuid.uuid4().hex)
        stage_dir.mkdir()
        staged = stage_dir / target.name
        try:
            gain = engine.render(self, source, staged, profile, dsp, info, segment,
                                 cue_tags=cue_spec["tags"] if cue_spec else None)
            fields, covers = metadata if metadata is not None else engine.read_metadata(source, self)
            note = engine.write_metadata(staged, fields, covers, gain=gain,
                                         reset_gain=segment is not None or dsp.loudness != "none")
            self.validate_audio(staged)
            encoded = self.probe(staged)
            codec_ok = encoded.codec.startswith("pcm_") if profile.format == "wav" else encoded.codec == profile.format
            if not codec_ok or (profile.format == "aac" and encoded.profile != "LC"):
                raise ValueError(f"编码器输出格式不符：{encoded.codec} {encoded.profile}")
            duration = segment.end_sec - segment.start_sec if segment else info.duration
            if abs(duration - encoded.duration) > max(0.25, 4096 / info.rate):
                raise ValueError("转码前后时长不符")
            layouts = {"1 channels": "mono", "2 channels": "stereo"}
            if layouts.get(encoded.layout, encoded.layout) != layouts.get(info.layout, info.layout):
                raise ValueError(f"转码前后声道不符：{info.layout} → {encoded.layout}")
            if dsp.sample_rate != "original" and encoded.rate != int(dsp.sample_rate):
                raise ValueError(f"输出采样率不符：{encoded.rate} Hz")
            if profile.lossless and dsp.bit_depth != "original" and encoded.bits != int(dsp.bit_depth):
                raise ValueError(f"输出位深不符：{encoded.bits} bit")
            if source_pcm and (encoded.rate != info.rate or self.pcm_hash(staged) != source_pcm):
                raise ValueError("无损成品解码后的 PCM 与源文件不一致")
            if source_identity(source) != identity:
                raise ValueError("转码期间源文件发生变化，结果未提交")
            record = {"source": identity, "spec": spec, "audio": dataclasses.asdict(encoded),
                      "sha256": file_hash(staged), "created": datetime.now().isoformat()}
            if note:
                record["metadata_note"] = note
            if not segment:
                record["sidecars"] = _sidecar_digests(source, target)
            published = rename_new(staged, target)
            try:
                atomic_json(receipt, record, exclusive=True)
            except Exception:
                # A competing writer may have edited the same inode in place.
                if not target.is_symlink() and target.is_file() and file_hash(target) == record["sha256"]:
                    _unlink_if_owned(target, published)
                raise
            sidecar_note = "" if segment else _verify_sidecars(source, target, record["sidecars"])
            return Result(str(source), preset, "完成", str(target),
                          f"{target.name} · {encoded.rate} Hz / {encoded.layout}；音频已校验" + (note or "") + sidecar_note)
        finally:
            remove_private_tree(stage_dir)

    def convert_one(self, source, relative, presets, dsp=None, *, download_stage=None):
        plans = []
        for preset in presets:
            profile = engine.resolve_profile(preset, self.settings.transcode_presets)
            label = preset if isinstance(preset, str) else profile.id
            plans.append((profile, label, engine.resolve_dsp(dsp, profile)))
        if self.stop.is_set():
            for _, label, _ in plans:
                result = Result(str(source), label, "已取消", detail="未开始")
                self.record(result)
            return result
        self.log(f"校验源音频：{source}")
        try:
            prepared = self.prepare_source(source)
            if download_stage is not None and prepared[0].codec != "alac":
                raise ValueError(f"实际编码为 {prepared[0].codec}，未得到 ALAC 无损")
            metadata = engine.read_metadata(source, self)
        except Exception as exc:
            for _, label, _ in plans:
                result = Result(str(source), label, "已取消" if isinstance(exc, TaskCanceled) else "失败", detail=redact(str(exc)))
                self.record(result)
            return result
        pcm = None
        for profile, label, options in plans:
            try:
                unchanged = (profile.lossless and options.sample_rate == options.bit_depth == "original"
                             and options.loudness != "ebu_r128")
                if unchanged and pcm is None:
                    pcm = self.pcm_hash(source)
                if download_stage is None:
                    from music_organizer import transcode_name
                    title = next(iter(metadata[0].get("title") or []), "")
                    name = transcode_name(title, source, profile.extension)
                    target = self.settings.effective_transcode_output / profile.folder / relative.parent / name
                else:
                    # Retain unique source names until post-download tagging finishes.
                    target = download_stage / profile.folder / relative.with_suffix(profile.extension)
                result = self.encode(source, target, profile, options, prepared, metadata=metadata,
                                     result_id=label, source_pcm=pcm if unchanged else None)
            except Exception as exc:
                result = Result(str(source), label, "已取消" if isinstance(exc, TaskCanceled) else "失败", detail=redact(str(exc)))
            self.record(result)
        return result

    def transcode(self, source, preset, dsp=None):
        """Convert a single file and return its recorded Result, including failures/skips."""
        source = Path(source).resolve()
        return self.convert_one(source, Path(source.name), (preset,), dsp)

    def convert(self, files, source_root, presets, dsp=None, *, download_stage=None):
        self.emit("stage", "convert")
        if not presets:
            raise ValueError("请选择至少一种有效的输出格式")
        profiles = [engine.resolve_profile(p, self.settings.transcode_presets) for p in presets]
        source_root = Path(source_root).resolve()
        files = sorted({Path(p).resolve() for p in files})
        if not files:
            raise ValueError("没有找到可处理的音频文件")
        planned = []
        targets = set()
        for source in files:
            relative = source.relative_to(source_root)
            for profile in profiles:
                key = (profile.folder.casefold(), str(relative.with_suffix(profile.extension)).casefold())
                if key in targets:
                    raise ValueError(f"不同输入会产生同名成品，请分开处理：{relative}")
                targets.add(key)
            planned.append((source, relative))
        self.emit("total", len(self.results) + len(planned) * len(presets))
        with concurrent.futures.ThreadPoolExecutor(max_workers=int(self.settings.workers)) as pool:
            futures = [pool.submit(self.convert_one, s, r, presets, dsp, download_stage=download_stage) for s, r in planned]
            for future in concurrent.futures.as_completed(futures):
                future.result()

    def wait_for_service(self, timeout=240, service_alive=None):
        message = "已自动打开解密服务，正在等待登录及 10020/20020 端口就绪…"
        self.log(message)
        self.emit("stage", "download")
        self.emit("phase", message)
        deadline = time.monotonic() + timeout
        while not self.stop.is_set():
            ready = all(service_status().values())
            if self.stop.is_set():
                return False
            if ready:
                return True
            alive = service_alive is None or service_alive()
            if self.stop.is_set():
                return False
            if not alive:
                raise RuntimeError("解密服务窗口已退出，未检测到 10020/20020 端口就绪；请查看服务窗口提示并重新登录")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"等待解密服务超时（{timeout} 秒），请检查登录及 10020/20020 端口")
            self.stop.wait(min(1, remaining))
        return False

    def prepare_downloads(self, items):
        from music_library import scan_music_library
        items = [download_item(value) for value in items]
        if not self.settings.skip_existing_downloads:
            return items
        library = Path(self.settings.output).resolve()
        candidates = find_library_duplicates(items, scan_music_library(library, cancel=self.stop))
        pending = []
        # Exact URL receipts also cover playlists and files with no catalog ID tag.
        receipts = {}
        wanted = {item["url"] for item in items}
        for report in sorted(self.log_dir.glob("*.json"), reverse=True):
            if self.stop.is_set():
                return []
            try:
                for record in json.loads(report.read_text(encoding="utf-8")).get("downloads", []):
                    if record.get("url") in wanted and record.get("verified") and record.get("status") == "完成":
                        receipts.setdefault(record["url"], record["verified"])
            except (ValueError, OSError, AttributeError, TypeError):
                continue
        def verified_output(entry):
            raw = Path(entry["path"])
            if not raw.is_absolute() or raw.is_symlink():
                return False
            path = raw.resolve(strict=True)
            return (path.is_relative_to(library)
                    and not any(part.startswith(".") for part in path.relative_to(library).parts)
                    and path.suffix.lower() in AUDIO_EXTENSIONS and path.is_file()
                    and file_hash(path, cancel=self.stop) == entry["sha256"])

        for item in items:
            url = item["url"]
            verified = []
            if self.stop.is_set():
                return []
            if not item.get("retry"):
                try:
                    receipt = receipts.get(url, [])
                    if isinstance(receipt, list) and receipt and all(map(verified_output, receipt)):
                        verified = [r["path"] for r in receipt]
                except (KeyError, TypeError, OSError, ValueError):
                    pass
                if not verified:
                    for path in candidates.get(url, []):
                        if self.stop.is_set():
                            return []
                        try:
                            self.validate_audio(path)
                            verified.append(path)
                            if item["kind"] == "song":
                                break
                        except (ValueError, OSError):
                            if item["kind"] != "song":
                                verified = []
                                break
            if verified:
                self.downloads.append(dict(url=url, status="已跳过", audio_files=len(verified), folder=str(Path(verified[0]).parent)))
                output = verified[0] if item["kind"] == "song" else str(Path(verified[0]).parent)
                self.emit("queue_item", dict(item, status="已跳过", progress=100, detail=verified[0], output=output,
                                             archived_files=verified))
                self.log(f"已跳过曲库中校验通过的音频：{verified[0]}")
            else:
                pending.append(item)
        return pending

    def record_failed_download(self, item, error):
        detail = redact(str(error))
        self.downloads.append(dict(url=item["url"], status="失败", audio_files=0, alerts=[], detail=detail))
        self.emit("queue_item", dict(item, status="失败", progress=0, output="", detail=detail))

    def record_unstarted_download(self, item):
        self.downloads.append(dict(url=item["url"], status="已取消", audio_files=0, alerts=[]))
        self.emit("queue_item", dict(item, status="已取消", progress=0, output="", detail="已停止，未开始此链接"))

    def download(self, links, presets, *, prepared=False):
        items = links if prepared else self.prepare_downloads(links)
        if not items:
            return
        if self.stop.is_set():
            for item in items:
                self.record_unstarted_download(item)
            return
        self.settings.check(download=True)
        if not all(service_status().values()):
            raise ValueError("解密服务尚未就绪。请打开解密服务，等 10020 和 20020 两个端口均就绪后再开始。")
        output_root = Path(self.settings.output).resolve()
        task_root = output_root / ".staging" / self.id
        if task_root.resolve() != task_root:
            raise ValueError("下载暂存目录包含链接")
        task_root.mkdir(parents=True)
        with cache_manager.download_owner(task_root):
            self._download_items(items, presets, output_root, task_root)
        for directory in (task_root, task_root.parent):
            with suppress(OSError):
                directory.rmdir()

    def _download_items(self, items, presets, output_root, task_root):
        for index, item in enumerate(items, 1):
            if self.stop.is_set():
                self.record_unstarted_download(item)
                continue
            url = item["url"]
            work_dir = task_root / f"{index:03d}"
            folder = work_dir / "download"
            record = dict(url=url, status="失败", folder=str(folder), audio_files=0, alerts=[])
            self.downloads.append(record)
            self.emit("queue_item", dict(item, status="下载中", progress=0, output=""))
            self.emit("stage", "download")
            self.emit("phase", f"下载 {index}/{len(items)}：{url}")
            self.log(f"开始下载 {url}")
            self.stream_rows, self.stream_key = {}, None
            first_result = len(self.results)
            try:
                folder.mkdir(parents=True)
                self.active_download = item
                try:
                    code, output = self.run_process(download_command(self.settings, url, folder),
                                                    cwd=self.settings.downloader.parent, stream=True)
                finally:
                    self.active_download = None
                alerts = [redact(line) for line in output.splitlines() if ERROR_LINE.search(line)]
                alerts.extend(row["detail"] for row in self.stream_rows.values() if row.get("status") == "失败" and row.get("detail"))
                files = [p for p in scan_folder(folder, output_root)
                         if p.is_relative_to(folder) and p.resolve() == p]
                record.update(exit_code=code, alerts=alerts, audio_files=len(files))
                if not files:
                    raise ValueError(alerts[-1] if alerts else f"未产出音频（退出码 {code}）")
                if self.stop.is_set():
                    if code or alerts:
                        raise ValueError(alerts[-1] if alerts else f"下载未完成（退出码 {code}）")
                    raise TaskCanceled("用户已停止后续处理，已下载的文件保留")
                if presets:
                    self.emit("phase", "下载完成，正在校验并转码")
                    self.convert(files, folder, presets, download_stage=work_dir / "encoded")
                else:
                    self.emit("total", len(self.results) + len(files))
                    for source in files:
                        try:
                            info = self.probe(source)
                            if info.codec != "alac":
                                raise ValueError(f"实际编码为 {info.codec}，未得到 ALAC 无损")
                            self.validate_audio(source)
                            self.record(Result(str(source), "alac", "完成", str(source), f"ALAC {info.rate} Hz"))
                        except (ValueError, OSError) as exc:
                            self.record(Result(str(source), "alac", "失败", detail=str(exc)))
                results = self.results[first_result:]
                self.after_download(results, folder, presets)
                failed = [r.detail for r in results if r.status not in ("完成", "已验证并跳过", "已取消")]
                canceled = [r.detail for r in results if r.status == "已取消"]
                if code or alerts or failed:
                    raise ValueError(next(iter(alerts or failed), f"下载未完成（退出码 {code}）"))
                if canceled or (not results and self.stop.is_set()):
                    raise TaskCanceled(next(iter(canceled), "已停止后续处理"))
                if not results:
                    raise ValueError("未产生经校验的成品")
                record["verified"] = [{"path": r.output, "sha256": file_hash(r.output)} for r in results]
                record["folder"] = str(Path(results[0].output).parent)
                record["status"] = "已跳过" if self.stream_rows.get(url, {}).get("status") == "已跳过" else "完成"
            except Exception as exc:
                if isinstance(exc, TaskCanceled):
                    record['status'] = '已取消'
                record["alerts"].append(redact(str(exc)))
                self.log(f"下载任务{record['status']}：{url} · {record['alerts'][-1]}")
            self.notify_archived(record)
            row = dict(self.stream_rows.get(url, item), status=record["status"], detail="；".join(record["alerts"]))
            if record["status"] in ("完成", "已跳过"):
                row["progress"] = 100
                row["archived_files"] = [entry["path"] for entry in record["verified"]]
                row["output"] = record["verified"][0]["path"] if item["kind"] == "song" else record["folder"]
            children = [r for key, r in self.stream_rows.items() if key != url]
            verified_names = {}
            failed_names = set()
            if children:
                from music_tags import mutagen, read_track
                for result in self.results[first_result:]:
                    path = Path(result.source)
                    names = {normalized(path.stem), normalized(re.sub(r"^\d+[. _-]+", "", path.stem))}
                    try:
                        names.add(normalized(read_track(path if path.is_file() else result.output, fingerprint=False)["title"]))
                    except (OSError, ValueError, TypeError, RuntimeError, mutagen.MutagenError):
                        pass
                    if result.status in ("完成", "已验证并跳过"):
                        for name in names:
                            verified_names.setdefault(name, result.output)
                    else:
                        failed_names.update(names)
            for child in children:
                name = normalized(child.get("title"))
                if record['status'] == '已取消' and name not in verified_names and child['status'] not in ('已跳过', '失败'):
                    self.emit('queue_item', dict(child, status='已取消', detail=row['detail']))
                elif record["status"] == "失败" and (name in failed_names or
                        (child["status"] != "已跳过" and name not in verified_names)):
                    self.emit("queue_item", dict(child, status="失败", detail=row["detail"]))
                elif child["status"] != "失败":
                    status = "已跳过" if child["status"] == "已跳过" else "完成"
                    self.emit("queue_item", dict(child, status=status, progress=100,
                                                 output=verified_names.get(name) or row.get("output", "")))
            row["aggregate"] = bool(children)
            self.emit("queue_item", row)
            if record["status"] in ("完成", "已跳过"):
                # This directory was created exclusively for this download.
                try:
                    remove_private_tree(work_dir)
                except OSError as exc:
                    self.log(f"成品已归档，暂存目录清理失败：{exc}")
            else:
                for current, _, _ in os.walk(work_dir, topdown=False):
                    with suppress(OSError):
                        remove_entry(current, directory=True)
                if work_dir.exists():
                    self.log(f"未完成的下载保留于：{work_dir}")

    def notify_archived(self, record):
        """Only completed downloads can publish. An extension failure never fails local work."""
        if self.stop.is_set() or not self.on_archived or record.get("status") != "完成" or not record.get("verified"):
            return
        try:
            detail = self.on_archived([dict(row) for row in record["verified"]])
        except Exception:
            detail = "本地成品已保留。扩展未能记录归档，请在音乐库手动发送。"
        if detail:
            try:
                self.log(detail)
            except OSError:
                pass

    def after_download(self, results, folder, presets):
        from music_organizer import layout_relative, layout_tags, publish_download, transcode_name
        from music_tags import TagWriter, proposed_changes, read_track, lrc_text_error
        from music_matching import Matcher
        from music_catalog import artwork_png
        settings = self.settings
        tagging = settings.auto_tag_after_download or settings.auto_embed_lyrics_after_download
        writer = TagWriter(settings) if tagging else None
        matcher = Matcher(settings.storefront, self.stop) if tagging else None
        for result in results:
            if result.status not in ("完成", "已验证并跳过"):
                continue
            path = Path(result.output)
            tag_backup = None
            try:
                if tagging and not self.stop.is_set():
                    track = read_track(path)
                    match = {}
                    if settings.auto_tag_after_download:
                        candidates = matcher.metadata(track)
                        match["metadata"] = next(iter(candidates), None)
                    if settings.auto_embed_lyrics_after_download and not (track.get("has_lyrics") or track["lyrics"] or track["sidecar_lyrics"]):
                        try:
                            rows = matcher.lyrics(track, candidates if settings.auto_tag_after_download else None)
                            match["lyric"] = next(iter(rows), None)
                        except RuntimeError as exc:
                            self.log(f"已跳过歌词：{exc}")
                    fields, lyrics, kind = proposed_changes(track, match, overwrite=False)
                    if (not settings.auto_embed_lyrics_after_download or track.get("has_lyrics")
                            or track["lyrics"] or (track["sidecar_lyrics"] and lrc_text_error(track["sidecar_lyrics"]))):
                        lyrics = ""
                    meta = match.get("metadata")
                    cover = None
                    if meta and meta.get("ready") and not track["cover"]:
                        cover = artwork_png(meta, settings.ffmpeg, size=600)
                    if fields or cover or lyrics:
                        tag_backup = writer.write(track, fields, lyrics, kind, cover)
                    self.log(f"自动标签：{path.name} · 修改 {len(fields)} 个字段 · 封面 {bool(cover)} · 歌词 {bool(lyrics)}")
                track = layout_tags(path, fallback=not presets)
                relative = layout_relative(path, track, settings.folder_layout,
                    legacy_relative=Path(folder.parent.name) / Path(result.source).relative_to(folder).with_suffix(path.suffix),
                    template=settings.organize_template if settings.auto_organize_after_download else None)
                if presets:
                    relative = relative.with_name(transcode_name(track["title"], path, path.suffix))
                if settings.folder_layout == "legacy_task":
                    relative = Path(self.id) / relative
                if len(presets) > 1 or settings.folder_layout == "legacy_task":
                    profile = path.relative_to(folder.parent / "encoded").parts[0] if presets else "ALAC"
                    relative = Path(profile) / relative
                result.output = str(publish_download(path, settings.output, relative, tag_backup=tag_backup))
                self.log(f"成品已归档：{result.output}")
            except Exception as exc:
                result.status, result.detail = "失败", f"下载后处理失败：{exc}"
                self.log(result.detail)
            self.emit("result_updated", visible_result(dataclasses.asdict(result), settings.output))

    def report_snapshot(self, fatal=""):
        return {"id": self.id, "stopped": self.stop.is_set(), "fatal": redact(fatal),
                "downloads": self.downloads, "results": [dataclasses.asdict(r) for r in self.results]}

    def finish(self, fatal=""):
        report = self.report_snapshot(fatal)
        atomic_json(self.report_path, report)
        return report


def scan_folder(folder, output):
    folder, output = Path(folder).resolve(), Path(output).resolve()
    if not folder.is_dir():
        raise ValueError("输入文件夹不存在")
    files = []
    generated = {p.folder.casefold() for p in engine.BUILTIN_PROFILES.values()}
    for current, directories, names in os.walk(folder, followlinks=False):
        directory = Path(current)
        directories[:] = [name for name in directories
                          if not name.startswith(".") and not (directory / name).is_symlink()
                          and (directory / name).resolve() != output
                          and not (directory == output and (name.casefold() in generated or name.startswith("custom_")))]
        for name in names:
            path = directory / name
            if not name.startswith(".") and path.suffix.lower() in AUDIO_EXTENSIONS and not path.is_symlink() and path.is_file():
                files.append(path)
    return sorted(files)
