"""Local AMDL + fre:ac pipeline. verified native transcoding and downloads."""
from __future__ import annotations

import concurrent.futures
from contextlib import contextmanager, suppress
import dataclasses
import hashlib
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import tempfile
import time
import uuid
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import cache_manager
import freac_engine as engine

ROOT = Path(os.environ.get("MUSIC_WORKBENCH_ROOT", str(Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent))).resolve()
CONFIG = ROOT / "settings.json"
AMDL_DIR = ROOT / "tools/amdl"
FREAC_EXE = ROOT / "tools/freac/freaccmd.exe"
AUDIO_EXTENSIONS = {".m4a", ".flac", ".wav", ".aiff", ".aif", ".alac", ".mp3", ".aac", ".ogg", ".opus", ".wma", ".wv", ".ape"}
LOSSLESS = {"alac", "flac", "wavpack", "ape"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@contextmanager
def freac_launch_path(executable):
    """Give fre:ac 1.1.7 an ANSI-safe DLL path without changing audio paths."""
    exe = Path(executable)
    if sys.platform != "win32" or exe.name.lower() != "freaccmd.exe":
        yield exe
        return
    def representable(path):
        return str(path).encode("mbcs", "replace").decode("mbcs", "replace") == str(path)

    if representable(exe):
        yield exe
        return

    # GetShortPathName can return the original name on volumes without 8.3
    # aliases. Use a per-launch junction in a private temporary directory.
    import _winapi
    with tempfile.TemporaryDirectory(prefix="mwb-codec-") as tmp:
        alias = Path(tmp) / "freac"
        try:
            if not representable(alias):
                raise OSError("临时目录无法用当前系统代码页表示")
            _winapi.CreateJunction(str(exe.parent.resolve(strict=True)), str(alias))
        except OSError as exc:
            raise OSError("无法为 fre:ac 创建兼容路径，请将工具放在仅含英文的本地目录") from exc
        try:
            yield alias / exe.name
        finally:
            # Remove the junction itself, never traverse the installed directory.
            alias.rmdir()


def ffmpeg_subprocess_kwargs(ffmpeg_path) -> dict:
    directory = Path(ffmpeg_path).resolve().parent
    bundle = getattr(sys, "_MEIPASS", None)
    bundle = Path(bundle).resolve() if bundle else None
    env = os.environ.copy()
    search = [str(directory)]
    for entry in env.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        path = Path(os.path.abspath(entry.strip('"')))
        if path == directory or (bundle and path.is_relative_to(bundle)):
            continue
        if any(part.casefold() == "_internal" for part in path.parts):
            continue
        search.append(entry)
    env["PATH"] = os.pathsep.join(search)
    return dict(cwd=str(directory), creationflags=NO_WINDOW, env=env)


SERVICE_OPTION_LABELS = {
    "auto_open_service_on_startup": "启动应用时自动打开解密服务",
    "auto_open_service_before_download": "下载前自动打开解密服务（端口就绪后自动开始下载）",
    "auto_close_service_after_download": "下载完成后自动关闭本应用启动的独立解密服务",
    "remember_service_credentials": "本地加密保存解密服务登录信息（更新时保留）",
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


class TaskCanceled(RuntimeError):
    """Cancellation requested before publication."""


def process_timeout(settings):
    for raw in (os.environ.get("MUSIC_WORKBENCH_PROCESS_TIMEOUT"), getattr(settings, "process_timeout", None)):
        try:
            if 0 < int(raw) <= 2**31 - 1:
                return int(raw)
        except (ValueError, TypeError, OverflowError):
            continue
    return 1800


@dataclasses.dataclass
class Settings:
    output: str = str(ROOT / "Music")
    workers: int = 4
    storefront: str = "us"
    musictag: str = ""
    auto_open_service_on_startup: bool = False
    auto_open_service_before_download: bool = False
    auto_close_service_after_download: bool = False
    remember_service_credentials: bool = True
    process_timeout: int = 1800
    skip_existing_downloads: bool = True
    auto_tag_after_download: bool = False
    auto_embed_lyrics_after_download: bool = False
    auto_organize_after_download: bool = False
    organize_template: str = "{album_artist}/{album}/{track:02d} - {title}"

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
        if self.folder_layout not in FOLDER_LAYOUT_LABELS:
            self.folder_layout = "artist_album"
        self.active_transcode_preset = engine.resolve_profile(self.active_transcode_preset, self.transcode_presets).id
        engine.DspOptions.from_settings(self)
        for key in (*SERVICE_OPTIONS, *AUTOMATION_OPTIONS):
            value = str(getattr(self, key)).strip().lower()
            setattr(self, key, value in ("true", "1", "yes", "on"))

    @property
    def freac(self):
        return str(FREAC_EXE)

    @property
    def downloader(self):
        return AMDL_DIR / "GUI-downloader/_internal/src/core/downloader.exe"

    @property
    def freac_ffmpeg(self):
        return FREAC_EXE.parent / "codecs/cmdline/ffmpeg.exe"

    @property
    def ffmpeg(self):
        full = AMDL_DIR / "wsl1/deps-win/ffmpeg.exe"
        return full if full.is_file() else self.freac_ffmpeg

    @property
    def service_script(self):
        return AMDL_DIR / "1.Run decryptor.bat"

    @property
    def effective_transcode_output(self) -> Path:
        return Path(self.transcode_output) if self.transcode_output.strip() else Path(self.output)

    @classmethod
    def load(cls):
        if not CONFIG.exists():
            return cls()
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        for key in ("output", "musictag"):
            if data.get(key) and not Path(data[key]).is_absolute():
                data[key] = str(ROOT / data[key])
        return cls(**{f.name: data[f.name] for f in dataclasses.fields(cls) if f.name in data})

    def save(self):
        data = dataclasses.asdict(self)
        for key in ("output", "musictag", "transcode_output"):
            if not data[key]:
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


def rename_new(source, dest):
    if os.name == "nt":
        os.rename(source, dest)  # Windows rename fails if the destination exists.
    else:
        os.link(source, dest)
        try:
            source.unlink()
        except OSError:
            dest.unlink()
            raise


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


def _sidecar_digests(source, target, *, legacy=False):
    digests = {}
    for suffix in (".lrc", ".txt"):
        src, dst = source.with_suffix(suffix), target.with_suffix(suffix)
        if not src.is_file():
            continue
        if os.path.lexists(dst):
            # Old receipts predate sidecar tracking. A failed copy left a prefix.
            if not legacy or dst.is_symlink() or not dst.is_file() or dst.stat().st_size > src.stat().st_size:
                continue
            with src.open("rb") as reader:
                if reader.read(dst.stat().st_size) != dst.read_bytes():
                    continue  # Unrelated, pre-existing lyrics are not ours to replace.
        digests[suffix] = file_hash(src)
    return digests


def _verify_sidecars(source, target, digests):
    for suffix in (".lrc", ".txt"):
        if suffix not in digests:
            continue
        src, dst = source.with_suffix(suffix), target.with_suffix(suffix)
        expected = digests[suffix]
        if dst.is_symlink():
            raise FileExistsError(f"歌词目标为链接，未覆盖：{dst}")
        previous = file_hash(dst) if dst.exists() else None
        if previous == expected:
            continue
        temp = dst.with_name(".amdl-sidecar-" + uuid.uuid4().hex)
        try:
            with src.open("rb") as reader, temp.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
            if file_hash(temp) != expected:
                raise ValueError(f"歌词复制校验失败或源文件已变化：{src}")
            if previous is None:
                rename_new(temp, dst)  # Atomic, without replacing a late arrival.
            elif dst.is_symlink() or file_hash(dst) != previous:
                raise FileExistsError(f"歌词文件在校验期间发生变化，未覆盖：{dst}")
            else:
                os.replace(temp, dst)
        finally:
            temp.unlink(missing_ok=True)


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
            with self.lock:
                with self.log_path.open("a", encoding="utf-8") as handle:
                    handle.write(f"[{datetime.now():%H:%M:%S}] {line}\n")
            self.emit("log", line)

    def run_process(self, args, cwd=None, stream=False):
        """Never interrupt an active encoder; stop is observed between files."""
        with freac_launch_path(args[0]) as exe:
            if exe != Path(args[0]):
                return self._run_process([exe, *args[1:]], exe.parent, stream)
            return self._run_process(args, cwd, stream)

    def _run_process(self, args, cwd, stream):
        if Path(args[0]).stem.lower() == "ffmpeg":
            kwargs = ffmpeg_subprocess_kwargs(args[0])
        else:
            env = os.environ.copy()
            env["PATH"] = str(self.settings.ffmpeg.parent) + os.pathsep + env.get("PATH", "")
            kwargs = dict(cwd=cwd, env=env, creationflags=NO_WINDOW)
        proc = subprocess.Popen([str(x) for x in args], **kwargs,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT)
        # Windows anonymous pipes cannot be polled with select(). Only the
        # reader blocks on the pipe; all log callbacks stay on the task thread.
        output = queue.SimpleQueue()
        def read():
            try:
                with proc.stdout:
                    for block in iter(lambda: proc.stdout.read1(65536), b""):
                        output.put(block)
            except OSError as exc:
                output.put(exc)
            finally:
                output.put(None)

        deadline = time.monotonic() + self.process_timeout
        chunks, pending = [], b""
        reader = threading.Thread(target=read, daemon=True)
        try:
            reader.start()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise queue.Empty
                block = output.get(timeout=remaining)
                if block is None:
                    break
                if isinstance(block, OSError):
                    raise block
                chunks.append(block)
                if stream:
                    lines = re.split(br"[\r\n]", pending + block)
                    pending = lines.pop()
                    for line in lines:
                        if line:
                            self.log(line.decode("utf-8", errors="replace"))
            if pending:
                self.log(pending.decode("utf-8", errors="replace"))
            code = proc.wait(timeout=max(0, deadline - time.monotonic()))
            return code, b"".join(chunks).decode("utf-8", errors="replace")
        except (queue.Empty, subprocess.TimeoutExpired):
            raise TimeoutError(f"处理超时（{self.process_timeout} 秒），已终止进程") from None
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if reader.ident is None:
                proc.stdout.close()
            else:
                reader.join(timeout=1)

    def probe(self, path):
        _, output = self.run_process([self.settings.ffmpeg, "-hide_banner", "-nostdin", "-i", Path(path).resolve()])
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
                                         "-xerror", "-err_detect", "explode", "-i", Path(path).resolve(),
                                         "-map", "0:a:0", "-vn", "-sn", "-dn", "-f", "null", "-"])
        # Cover art is excluded; a real decode error must never be published.
        if code:
            raise ValueError("音频完整性校验失败：" + redact(output[-1200:]))

    def pcm_hash(self, path):
        code, output = self.run_process([self.settings.ffmpeg, "-nostdin", "-v", "error", "-xerror",
                                         "-i", Path(path).resolve(), "-map", "0:a:0", "-c:a", "pcm_s32le",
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

    def title_target(self, target, source, segment):
        # Concurrent tracks and repeated CUE titles must never share an output.
        owner = (Path(source).resolve(), segment.start_sec if segment else None)
        with self.lock:
            candidate = target
            number = 1
            while True:
                other = self.output_owners.get(candidate)
                receipt = candidate.with_name(candidate.name + ".amdl.json")
                if other is None and candidate.is_file() and receipt.is_file() and not receipt.is_symlink():
                    with suppress(OSError, ValueError, KeyError, TypeError, IndexError):
                        record = json.loads(receipt.read_text(encoding="utf-8"))
                        spec = record["spec"]
                        other = (Path(record["source"]["path"]), spec["interval"][0] if "interval" in spec else None)
                if other is None or owner == other:
                    self.output_owners[candidate] = owner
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
        spec = {"version": 2, "encoder": profile.format, "bitrate": profile.bitrate,
                "compression": profile.compression, "vbr_quality": profile.vbr_quality, "dsp": dataclasses.asdict(dsp)}
        if segment:
            spec.update(interval=[segment.start_sec, segment.end_sec], cue=cue_spec)
        if target.is_symlink() or receipt.is_symlink() or (not target.exists() and receipt.exists()):
            raise FileExistsError(f"目标或校验记录存在冲突，未覆盖：{target}")
        if target.exists():
            if not receipt.is_file():
                raise FileExistsError(f"目标已存在且无本工具记录，未覆盖：{target}")
            old = json.loads(receipt.read_text(encoding="utf-8"))
            compatible = [spec]
            # The legacy 128 kb/s per-channel AAC encoder made 128 kb/s mono.
            legacy_match = profile.id == "flac" or (profile.id == "aac_256" and info.layout in ("stereo", "2 channels"))
            if legacy_match and not segment and dsp == engine.DspOptions() and profile == engine.resolve_profile(profile.id):
                legacy = "FLAC level 6" if profile.format == "flac" else "AAC-LC 128kbps/channel"
                compatible.append({"version": 1, "encoder": profile.format, "profile": legacy})
            if old.get("source") != identity or old.get("spec") not in compatible or old.get("sha256") != file_hash(target):
                raise FileExistsError(f"已有成品或源文件发生变化，未覆盖；请换输出目录或移走旧文件：{target}")
            self.validate_audio(target)
            if not segment:
                if "sidecars" not in old:
                    old["sidecars"] = _sidecar_digests(source, target, legacy=True)
                    atomic_json(receipt, old)
                _verify_sidecars(source, target, old["sidecars"])
            return Result(str(source), preset, "已验证并跳过", str(target), target.name + old.get("metadata_note", ""))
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
            published = staged.stat()
            rename_new(staged, target)
            try:
                atomic_json(receipt, record, exclusive=True)
            except Exception:
                if (not target.is_symlink() and target.is_file() and os.path.samestat(published, target.stat())
                        and file_hash(target) == record["sha256"]):
                    target.unlink()
                raise
            if not segment:
                _verify_sidecars(source, target, record["sidecars"])
            return Result(str(source), preset, "完成", str(target),
                          f"{target.name} · {encoded.rate} Hz / {encoded.layout}；音频已校验" + (note or ""))
        finally:
            shutil.rmtree(stage_dir)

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
                    if record.get("url") in wanted and record.get("verified") and record["status"] == "完成":
                        receipts.setdefault(record["url"], record["verified"])
            except (ValueError, OSError, AttributeError, KeyError, TypeError):
                continue
        def matches_file(entry):
            path = Path(entry["path"]).resolve()
            return (path.is_relative_to(library) and not path.is_relative_to(library / ".staging")
                    and path.suffix.lower() in AUDIO_EXTENSIONS and path.is_file()
                    and file_hash(path, cancel=self.stop) == entry["sha256"])

        for item in items:
            if self.stop.is_set():
                return []
            url = item["url"]
            verified = []
            if not item.get("retry"):
                try:
                    receipt = receipts.get(url, [])
                    if isinstance(receipt, list) and receipt and all(map(matches_file, receipt)):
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
                files = [p for p in scan_folder(folder, output_root) if p.is_relative_to(folder) and p.resolve() == p]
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
                    shutil.rmtree(work_dir)
                except OSError as exc:
                    self.log(f"成品已归档，暂存目录清理失败：{exc}")
            else:
                for current, _, _ in os.walk(work_dir, topdown=False):
                    with suppress(OSError):
                        Path(current).rmdir()
                if work_dir.exists():
                    self.log(f"未完成的下载保留于：{work_dir}")

    def notify_archived(self, record):
        """Only completed downloads can publish. An extension failure never fails local work."""
        if not self.on_archived or record.get("status") != "完成" or not record.get("verified"):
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
        from music_tags import TagWriter, proposed_changes, read_track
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
                    if not settings.auto_embed_lyrics_after_download:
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
                result.status, result.detail = "失败", f"下载后处理失败：{redact(str(exc))}"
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
                          and not (directory / name).is_junction()
                          and (directory / name).resolve() != output
                          and not (directory == output and (name.casefold() in generated or name.startswith("custom_")))]
        for name in names:
            path = directory / name
            if not name.startswith(".") and path.suffix.lower() in AUDIO_EXTENSIONS and not path.is_symlink() and path.is_file():
                files.append(path)
    return sorted(files)
