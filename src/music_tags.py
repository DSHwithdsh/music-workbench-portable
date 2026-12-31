"""Native MusicTag Studio tag formats, artwork, lyrics and verified transactions."""
from __future__ import annotations

import base64
from collections import defaultdict
from dataclasses import dataclass
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import time
import uuid

from music_core import ROOT, Settings, Pipeline, atomic_json, ffmpeg_subprocess_kwargs, file_hash, rename_new, source_identity
from music_matching import Matcher, lyric_text, is_synced

sys.path.insert(0, str(ROOT / "_vendor"))
try:
    import mutagen
    from mutagen._riff import RiffFile
    from mutagen.apev2 import APETextValue
    from mutagen.flac import FLAC, Picture
    from mutagen.id3 import APIC, COMM, TALB, TCOM, TDRC, TEXT, TIT2, TPE1, TPE2, TCON, TRCK, TPOS, USLT
    from mutagen.mp3 import MP3
    from mutagen.mp4 import MP4, MP4Cover
    from mutagen.oggopus import OggOpus
    from mutagen.wave import WAVE
    from mutagen.wavpack import WavPack
except ImportError as exc:
    raise RuntimeError("标签组件缺失，请保留工作台目录中的 _vendor 文件夹") from exc

SUPPORTED = {".m4a", ".mp4", ".flac", ".mp3", ".opus", ".wv", ".wav"}
# These keys are also the public vocabulary of the matcher and transcoder.
FIELDS = ("title", "artist", "album", "albumartist", "date", "genre", "tracknumber", "discnumber")
MP4_KEYS = {"title": "©nam", "artist": "©ART", "album": "©alb", "albumartist": "aART",
            "date": "©day", "genre": "©gen", "lyrics": "©lyr", "composer": "©wrt", "comment": "©cmt"}
ID3_CLASSES = {"title": TIT2, "artist": TPE1, "album": TALB, "albumartist": TPE2, "date": TDRC,
               "genre": TCON, "tracknumber": TRCK, "discnumber": TPOS, "composer": TCOM, "lyricist": TEXT}
ID3_KEYS = {key: frame.__name__ for key, frame in ID3_CLASSES.items()}
EDIT_FIELDS = ("title", "artist", "album", "album_artist", "track", "track_total", "disc", "disc_total",
               "year", "genre", "lyricist", "composer", "comment")
ALIASES = {"albumartist": "album_artist", "date": "year", "tracknumber": "track", "discnumber": "disc"}
COMMENT_KEYS = {"album_artist": ("ALBUMARTIST", "ALBUM ARTIST", "ALBUM_ARTIST"), "year": ("DATE", "YEAR"),
                "track": ("TRACKNUMBER", "TRACK"), "disc": ("DISCNUMBER", "DISC"),
                "track_total": ("TRACKTOTAL", "TOTALTRACKS"), "disc_total": ("DISCTOTAL", "TOTALDISCS"),
                "lyrics": ("LYRICS", "UNSYNCEDLYRICS")}
APE_KEYS = {**COMMENT_KEYS, "album_artist": ("Album Artist", "ALBUMARTIST", "ALBUM_ARTIST"),
            "year": ("Year", "Date"), "track": ("Track", "Tracknumber"), "disc": ("Disc", "Discnumber")}
MP4_TEXT = {ALIASES.get(key, key): atom for key, atom in MP4_KEYS.items()}
MP4_LYRICIST = "----:com.apple.iTunes:LYRICIST"


def first(value):
    """Display the first populated tag without changing the stored list or its spelling."""
    values = value if isinstance(value, (list, tuple, APETextValue)) else (value,)
    return next((str(part) for part in values if part is not None and str(part).strip()), "")


def sidecar_signature(path):
    return {suffix: file_hash(Path(path).with_suffix(suffix)) if Path(path).with_suffix(suffix).is_file() else None
            for suffix in (".lrc", ".txt")}


def _open_audio(path):
    if Path(path).suffix.lower() not in SUPPORTED:
        raise ValueError("请选择 FLAC、M4A／MP4、MP3、Opus 或 WavPack 音频")
    audio = mutagen.File(path)
    if not isinstance(audio, (MP4, MP3, FLAC, OggOpus, WavPack, WAVE)):
        raise ValueError("无法识别音频格式")
    return audio


def _comment_keys(audio, field):
    keys = APE_KEYS if isinstance(audio, WavPack) else COMMENT_KEYS
    return keys.get(field, (field.upper(),))


def read_audio_fields(audio):
    tags = audio.tags
    fields = dict.fromkeys((*EDIT_FIELDS, "lyrics"), "")
    if tags is None:
        return fields
    if isinstance(audio, MP4):
        for field, atom in MP4_TEXT.items():
            fields[field] = first(tags.get(atom))
        for atom in (MP4_LYRICIST, "----:com.apple.iTunes:lyricist"):
            if tags.get(atom):
                fields["lyricist"] = bytes(tags[atom][0]).decode("utf-8", "replace")
                break
        for field, atom in (("track", "trkn"), ("disc", "disk")):
            number, total = next((pair for pair in tags.get(atom, ()) if any(pair)), (0, 0))
            fields[field], fields[field + "_total"] = str(number or ""), str(total or "")
    elif isinstance(audio, (MP3, WAVE)):
        for key, frame in ID3_KEYS.items():
            if frame in tags:
                fields[ALIASES.get(key, key)] = first(tags[frame].text)
        for field, frame in (("lyrics", "USLT"), ("comment", "COMM")):
            frames = [f for f in tags.getall(frame) if not f.desc]
            if frames:
                fields[field] = first(next((f for f in frames if f.lang == "und"), frames[0]).text)
    else:
        for field in fields:
            for name in _comment_keys(audio, field):
                if name in tags:
                    fields[field] = first(tags[name])
                    if fields[field]:
                        break
    for field in ("track", "disc"):
        number, sep, total = fields[field].partition("/")
        if sep:
            fields[field] = number if number != "0" else ""
            fields[field + "_total"] = fields[field + "_total"] or total
    return fields


def _cover_data(audio):
    tags = audio.tags or {}
    if isinstance(audio, MP4):
        return next((bytes(value) for value in tags.get("covr", ()) if value), None)
    if isinstance(audio, WavPack):
        names = sorted((k for k in tags if k.lower().startswith("cover art (")),
                       key=lambda k: k.lower() != "cover art (front)")
        for name in names:
            data = bytes(tags[name]).partition(b"\0")[2]
            if data:
                return data
        return None
    if isinstance(audio, FLAC):
        pictures = audio.pictures
    elif isinstance(audio, (MP3, WAVE)):
        pictures = tags.getall("APIC") if tags else []
    else:
        pictures = [Picture(base64.b64decode(block)) for block in tags.get("metadata_block_picture", [])]
    for picture in sorted(pictures, key=lambda p: p.type != 3):
        if picture.data:
            return picture.data
    if isinstance(audio, OggOpus):
        for value in tags.get("coverart", ()):
            if value and (data := base64.b64decode(value)):
                return data
    return None


def image_info(data):
    """Read PNG IHDR or JPEG start-of-frame geometry without a runtime image library."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR" and len(data) >= 24:
        width, height = struct.unpack_from(">II", data, 16)
        if width and height:
            return "image/png", width, height
    if data.startswith(b"\xff\xd8"):
        offset = 2
        while offset + 4 <= len(data) and data[offset] == 255:
            offset += 1
            while offset < len(data) and data[offset] == 255:
                offset += 1
            if offset + 3 > len(data):
                break
            marker = data[offset]
            length = int.from_bytes(data[offset + 1:offset + 3], "big")
            if length < 2 or offset + 1 + length > len(data) or marker in (0xda, 0xd9):
                break
            if marker in (0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf) and length >= 8:
                height, width = struct.unpack_from(">HH", data, offset + 4)
                if width and height:
                    return "image/jpeg", width, height
            offset += length + 1
    raise ValueError("请选择有效的 JPEG 或 PNG 封面")


def extract_cover_bytes(path) -> tuple[bytes, str] | None:
    data = _cover_data(_open_audio(path))
    return (data, image_info(data)[0]) if data else None


def read_lrc(path):
    return decode_lrc(Path(path).read_bytes())


def decode_lrc(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030", errors="replace")


@dataclass(frozen=True)
class FolderLyric:
    path: Path | None = None
    text: str = ""
    digest: str = ""
    error: str = ""
    candidates: tuple[Path, ...] = ()

    def verify(self):
        if self.error:
            raise ValueError(self.error)
        if self.path.is_symlink() or self.path.resolve() != self.path or file_hash(self.path) != self.digest:
            raise ValueError("歌词文件已变化，请重新匹配")


def read_folder_lyric(path):
    """Snapshot an indexed candidate. Never follow a replacement link or read unbounded text."""
    try:
        if path.is_symlink() or path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("歌词文件已变化，请重新匹配")
        with path.open("rb") as stream:
            data = stream.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024:
            raise ValueError("歌词文件过大")
        text = decode_lrc(data)
        return FolderLyric(path, text, hashlib.sha256(data).hexdigest(), lrc_text_error(text))
    except (OSError, ValueError) as exc:
        return FolderLyric(error=str(exc))


def match_lrc_folder(tracks, music_root, lyrics_root, stop):
    """Prefer mirrored folders, then an unambiguous filename in the whole tree."""
    root = Path(lyrics_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("歌词文件夹不可用")
    base = Path(music_root).resolve() if music_root else None
    names = defaultdict(list)
    audio_dirs = defaultdict(set)
    for track in tracks:
        audio = Path(track["path"])
        audio_dirs[audio.stem.lower()].add(audio.parent)

    def abort(error):
        raise error  # Partial indexes cannot establish uniqueness.

    for current, dirs, files in os.walk(root, onerror=abort):
        if stop.is_set():
            raise ValueError("已停止匹配歌词")
        parent = Path(current)
        dirs[:] = [d for d in dirs if not (parent / d).is_symlink() and not (parent / d).is_junction()]
        for name in files:
            path = parent / name
            if path.suffix.lower() == ".lrc" and path.stem.lower() in audio_dirs and not path.is_symlink():
                names[path.stem.lower()].append(path)

    choices = {stem: tuple(sorted(paths)) for stem, paths in names.items()}
    matches, cache = {}, {}
    for track in tracks:
        if stop.is_set():
            raise ValueError("已停止匹配歌词")
        audio = Path(track["path"])
        key = audio.stem.lower()
        candidates = choices.get(key, ())
        if base and audio.is_relative_to(base):
            nearby = root / audio.parent.relative_to(base)
            candidates = [p for p in candidates if p.parent == nearby] or candidates
            mirrored = len(candidates) == 1 and candidates[0].parent == nearby
        else:
            mirrored = False
        if not candidates:
            match = FolderLyric(error="缺少同名 LRC")
        elif len(candidates) != 1 or (not mirrored and len(audio_dirs[key]) > 1):
            match = FolderLyric(error="同名冲突", candidates=tuple(candidates))
        else:
            path = candidates[0]
            if path not in cache:
                cache[path] = read_folder_lyric(path)
            match = cache[path]
        matches[track["path"]] = match
    return matches


def read_track(path, fingerprint=True):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("请直接选择真实音频文件")
    path = path.resolve()
    # Compare the snapshot from before reading metadata with the file at commit time.
    # A concurrent edit during parsing or matching must never authorise stale updates.
    identity = source_identity(path) if fingerprint else None
    sidecars = sidecar_signature(path)
    audio = _open_audio(path)
    fields = read_audio_fields(audio)
    has_lyrics = bool(fields["lyrics"])
    if isinstance(audio, (MP3, WAVE)) and audio.tags:
        has_lyrics |= any(frame.text for kind in ("USLT", "SYLT") for frame in audio.tags.getall(kind))
    if isinstance(audio, WAVE):
        # WAVs commonly store these fields in RIFF INFO even when ID3 is absent.
        # Preserve their exact underlying chunks: reading a display value prevents
        # automatic matching from adding a conflicting ID3 frame.
        info_keys = {"INAM": "title", "IART": "artist", "IPRD": "album", "ICRD": "year",
                     "IGNR": "genre", "ITRK": "track", "IPRT": "track", "ICMT": "comment"}
        with path.open("rb") as stream:
            for chunk in RiffFile(stream).root.subchunks():
                if chunk.id != "LIST" or chunk.name != "INFO":
                    continue
                for entry in chunk.subchunks():
                    field = info_keys.get(entry.id)
                    if field and not fields[field]:
                        raw = entry.read().rstrip(b"\0")
                        if raw.strip():
                            fields[field] = raw.decode("utf-8", errors="replace")
    data = _cover_data(audio)
    try:
        mime, width, height = image_info(data) if data else ("", 0, 0)
    except ValueError:
        mime, width, height = "application/octet-stream", 0, 0
    lrc = path.with_suffix(".lrc")
    result = dict(fields, path=str(path), duration=float(audio.info.length), cover=bool(data), has_cover=bool(data),
                  cover_mime=mime, cover_width=width, cover_height=height, cover_size_bytes=len(data or b""),
                  identity=identity, sidecars=sidecars, has_lyrics=has_lyrics,
                  sidecar_lyrics=read_lrc(lrc) if lrc.is_file() else "", tag_title=fields["title"])
    result["title"] = fields["title"] or re.sub(r"^\s*\d+[.\-_ ]+", "", path.stem)
    for alias, field in ALIASES.items():
        result[alias] = fields[field]
        if field in ("track", "disc") and fields[field + "_total"]:
            result[alias] += "/" + fields[field + "_total"]
    return result


def _normalized_edits(fields):
    changes = {}
    for key, value in fields.items():
        field = ALIASES.get(key, key)
        if field not in (*EDIT_FIELDS, "lyrics"):
            raise ValueError("未知标签字段：" + key)
        value = str(value) if value is not None else ""
        if field in ("track", "disc") and "/" in value:
            value, changes[field + "_total"] = value.split("/", 1)
        changes[field] = value
    for field in ("track", "track_total", "disc", "disc_total"):
        value = changes.get(field)
        if value:
            if not re.fullmatch(r"[0-9]+", value) or not 0 < int(value) <= 65535:
                raise ValueError("曲目和碟号须在 1–65535 范围内")
            changes[field] = str(int(value))
    return changes


def _set_fields(audio, changes):
    tags = audio.tags
    old = read_audio_fields(audio)
    changes = {k: v for k, v in changes.items() if old[k] != v}
    if not changes:
        return False
    values = old | changes
    for field in ("track", "disc"):
        total = field + "_total"
        if field not in changes and total not in changes:
            continue
        # A combined legacy number can contain the only copy of the total.
        changes[field], changes[total] = values[field], values[total]
        if isinstance(audio, (MP3, MP4, WAVE)):
            number, count = changes.pop(field), changes.pop(total)
            pair = int(number or 0), int(count or 0)
            if isinstance(audio, MP4):
                atom = "trkn" if field == "track" else "disk"
                tags.pop(atom, None)
                if any(pair):
                    tags[atom] = [pair]
            else:
                frame = ID3_CLASSES[field + "number"]
                tags.delall(frame.__name__)
                if any(pair):
                    text = (number or "0") + ("/" + count if count else "")
                    tags.add(frame(encoding=3, text=[text]))
    for field, value in changes.items():
        if isinstance(audio, MP4):
            atom = MP4_LYRICIST if field == "lyricist" else MP4_TEXT[field]
            tags.pop(atom, None)
            if field == "lyricist":
                tags.pop("----:com.apple.iTunes:lyricist", None)
            if value:
                tags[atom] = [value.encode("utf-8") if field == "lyricist" else value]
        elif isinstance(audio, (MP3, WAVE)):
            legacy = {"album_artist": "albumartist", "year": "date"}.get(field, field)
            frame = {"comment": COMM, "lyrics": USLT}.get(field) or ID3_CLASSES[legacy]
            if frame in (COMM, USLT):
                # Keep translations, iTunSMPB and other described frames. An explicit
                # clear removes only the field currently shown in the editor.
                frames = [f for f in tags.getall(frame.__name__) if not f.desc]
                if not value and frames:
                    del tags[next((f for f in frames if f.lang == "und"), frames[0]).HashKey]
                if value:
                    tags.add(frame(encoding=3, desc="", lang="und", text=value if frame is USLT else [value]))
            else:
                tags.delall(frame.__name__)
                if value:
                    tags.add(frame(encoding=3, text=[value]))
        else:
            keys = _comment_keys(audio, field)
            for key in keys:
                if key in tags:
                    del tags[key]
            if value:
                tags[keys[0]] = value
    return True


def _set_cover(audio, data):
    mime, width, height = image_info(data)
    picture = Picture()
    picture.type, picture.data, picture.mime = 3, data, mime
    picture.width, picture.height = width, height
    if isinstance(audio, MP4):
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(data, imageformat=fmt), *audio.get("covr", [])[1:]]
    elif isinstance(audio, (MP3, WAVE)):
        others = [p for p in audio.tags.getall("APIC") if p.type != 3]
        desc = "Cover"
        while any(p.desc == desc for p in others):
            desc += " (front)"
        audio.tags.setall("APIC", [*others, APIC(encoding=3, mime=mime, type=3, desc=desc, data=data)])
    elif isinstance(audio, FLAC):
        others = [p for p in audio.pictures if p.type != 3]
        audio.clear_pictures()
        audio.add_picture(picture)
        for item in others:
            audio.add_picture(item)
    elif isinstance(audio, WavPack):
        name = b"cover.png" if mime == "image/png" else b"cover.jpg"
        audio["Cover Art (Front)"] = name + b"\0" + data
    else:
        for key in ("coverart", "coverartmime"):
            if key in audio.tags:
                del audio.tags[key]
        others = [block for block in audio.get("metadata_block_picture", [])
                  if Picture(base64.b64decode(block)).type != 3]
        audio["metadata_block_picture"] = [base64.b64encode(picture.write()).decode("ascii"), *others]


def set_tags(path, fields, lyrics="", cover=None):
    """Merge fields on a staging copy. An explicit empty value removes that field."""
    audio = _open_audio(path)
    if audio.tags is None:
        audio.add_tags()
    changes = _normalized_edits(fields)
    if lyrics:
        changes["lyrics"] = lyrics
    changed = _set_fields(audio, changes)
    if cover is not None:
        _set_cover(audio, cover)
        changed = True
    if changed:
        # Clearing one ID3 language can expose a different fallback in the UI.
        remaining_keys = {}
        if isinstance(audio, (MP3, WAVE)):
            for field, frame in (("comment", "COMM"), ("lyrics", "USLT")):
                if changes.get(field) == "":
                    remaining_keys[field] = {f.HashKey for f in audio.tags.getall(frame)}
        audio.save()
        reopened = _open_audio(path)
        saved = read_audio_fields(reopened)
        for field, value in changes.items():
            if field in remaining_keys:
                frame = "COMM" if field == "comment" else "USLT"
                if {f.HashKey for f in (reopened.tags.getall(frame) if reopened.tags else [])} == remaining_keys[field]:
                    continue
                raise ValueError("清空字段时其他语言标签发生变化：" + field)
            if saved[field] != value:
                raise ValueError("该格式无法保存此字段的值：" + field)


def proposed_changes(track, match, overwrite=False, replace_lyrics=False, only_confident=True):
    metadata = match.get("metadata")
    fields = {}
    if metadata and (not only_confident or metadata.get("ready") or metadata.get("accepted")):
        for key in FIELDS:
            before = track.get("tag_title", "") if key == "title" else track.get(key, "")
            after = str(metadata.get(key) or "")
            if after and after != before and (overwrite or not before):
                fields[key] = after
    lyric = match.get("lyric")
    text, kind = lyric_text(lyric)
    if lyric and only_confident and not lyric.get("ready") and not lyric.get("accepted"):
        text = ""
    if (track.get("lyrics") and not replace_lyrics) or text == track.get("lyrics"):
        # Keep the text to allow a missing external LRC to be created, but never replace an existing lyric tag.
        text = track.get("lyrics") or text
    if not replace_lyrics and not track.get("lyrics") and track.get("sidecar_lyrics"):
        text = track["sidecar_lyrics"]
    if text:
        kind = "同步 LRC" if is_synced(text) else "纯文本"
    return fields, text, kind


class TagWriter:
    def __init__(self, settings):
        self.settings = settings
        self.pipeline = Pipeline(settings)
        self.id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        self.backup_root = ROOT / "tag-backups" / self.id
        self._receipt_sources = None

    def receipts(self, path, before, after_hash, after_stat, audio_hash, metadata):
        own = path.with_name(path.name + ".amdl.json")
        candidates = {own} if own.is_file() else set()
        if self._receipt_sources is None:
            self._receipt_sources = {}
            library = Path(self.settings.output).resolve()
            if library.is_dir():
                for folder, dirs, files in os.walk(library):
                    dirs[:] = [d for d in dirs if (not d.startswith(".") or d == ".staging")
                               and not Path(folder, d).is_symlink() and not Path(folder, d).is_junction()]
                    for name in files:
                        if name.startswith(".") or not name.lower().endswith(".amdl.json"):
                            continue
                        receipt = Path(folder, name)
                        if receipt.is_symlink():
                            continue
                        try:
                            data = json.loads(receipt.read_text(encoding="utf-8"))
                            source = data.get("source", {}).get("path")
                            if source and Path(source).is_absolute():
                                self._receipt_sources.setdefault(Path(source).resolve(), set()).add(receipt)
                        except (ValueError, OSError, TypeError, AttributeError):
                            continue
        candidates.update(self._receipt_sources.get(path, set()))
        updates = {}
        identity_after = {"path": str(path), "size": after_stat.st_size, "mtime_ns": after_stat.st_mtime_ns, "sha256": after_hash}
        for receipt in candidates:
            try:
                if receipt.is_symlink() or receipt.resolve() != receipt:
                    continue
                raw = receipt.read_bytes()
                data = json.loads(raw.decode("utf-8"))
                changed = False
                if receipt == own and data.get("sha256") == before["sha256"]:
                    data["sha256"] = after_hash
                    data.setdefault("tag_history", []).append({"id": self.id, "before_sha256": before["sha256"],
                        "audio_sha256": audio_hash, "providers": metadata})
                    changed = True
                source = data.get("source", {})
                if source.get("path") and Path(source["path"]).resolve() == path and source.get("sha256") == before["sha256"]:
                    data["source"] = identity_after
                    changed = True
                if changed:
                    updates[receipt] = (json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"),
                                        hashlib.sha256(raw).hexdigest())
            except (ValueError, OSError, TypeError, AttributeError):
                continue
        return updates

    def write(self, track, fields, lyrics="", kind="", cover=None, replace_lyrics=False, providers=None):
        path = Path(track["path"]).resolve()
        before = track["identity"]
        with track_lock(path):
            if track.get("external_lrc"):
                track["external_lrc"].verify()
            if not before or source_identity(path) != before or sidecar_signature(path) != track["sidecars"]:
                raise ValueError("文件或歌词在预览后发生变化，请重新扫描和匹配")
            return self._write(track, fields, lyrics, kind, cover, replace_lyrics, providers)

    def _write(self, track, fields, lyrics, kind, cover, replace_lyrics, providers):
        path = Path(track["path"])
        before = track["identity"]
        stage = path.with_name(".tag-stage-" + uuid.uuid4().hex + path.suffix)
        temporary = []
        backup = self.backup_dir(path)
        changes = []
        prior = {path: before["sha256"], **{path.with_suffix(s): h for s, h in track["sidecars"].items()}}
        try:
            required = path.stat().st_size * 2 + 4 * 1024 * 1024
            if shutil.disk_usage(backup).free < required or shutil.disk_usage(path.parent).free < path.stat().st_size + 1024 * 1024:
                raise OSError("剩余空间不足以备份和校验该音频")
            info = self.pipeline.probe(path)
            audio_hash = self.pipeline.pcm_hash(path)
            shutil.copy2(path, stage)
            tag_lyric = lyrics if replace_lyrics or not (track.get("has_lyrics") or track.get("lyrics")) else ""
            if fields or tag_lyric and tag_lyric != track.get("lyrics") or cover:
                set_tags(stage, fields, tag_lyric, cover)
            self.pipeline.validate_audio(stage)
            if self.pipeline.pcm_hash(stage) != audio_hash or self.pipeline.probe(stage) != info:
                raise ValueError("标签修改改变了音频 PCM，结果未提交")
            after_hash = file_hash(stage)
            changed_audio_file = after_hash != before["sha256"]
            if changed_audio_file:
                changes.append((path, stage))
            if lyrics:
                suffix = ".lrc" if kind == "同步 LRC" else ".txt"
                target = path.with_suffix(suffix)
                data = (lyrics.rstrip() + "\n").encode("utf-8")
                if not target.exists() or (replace_lyrics and target.read_bytes() != data):
                    temp = target.with_name(".tag-stage-" + uuid.uuid4().hex + suffix)
                    temp.write_bytes(data)
                    temporary.append(temp)
                    changes.append((target, temp))
            if changed_audio_file:
                updates = self.receipts(path, before, after_hash, stage.stat(), audio_hash, providers or [])
                for target, (data, previous) in updates.items():
                    prior[target] = previous
                    temp = target.with_name(".tag-stage-" + uuid.uuid4().hex + ".json")
                    temp.write_bytes(data)
                    temporary.append(temp)
                    changes.append((target, temp))
            if track.get("external_lrc"):
                track["external_lrc"].verify()
            if source_identity(path) != before or sidecar_signature(path) != track["sidecars"]:
                raise ValueError("校验期间源文件或歌词变化，结果未提交")
            result = {"fields": list(fields), "lyrics": kind if lyrics else "", "cover": bool(cover),
                      "audio_sha256": audio_hash, "providers": providers or []}
            return self.commit(path, changes, backup, result, prior)
        finally:
            stage.unlink(missing_ok=True)
            for temp in temporary:
                temp.unlink(missing_ok=True)

    def backup_dir(self, path):
        backup = self.backup_root / (uuid.uuid4().hex[:12] + "-" + path.stem[:50])
        backup.mkdir(parents=True)
        return backup

    def commit(self, path, changes, backup, result, prior):
        originals, expected, applied = {}, {}, []
        for index, (target, temp) in enumerate(changes):
            if target.is_symlink() or target.resolve() != target:
                raise ValueError("目标包含链接，请选择原始文件")
            previous = _existing_hash(target)
            if previous != prior[target]:
                raise ValueError("待写入文件被其他程序修改，已停止")
            saved = backup / (str(index).zfill(3) + "-" + target.name)
            if previous:
                shutil.copy2(target, saved)
                if file_hash(saved) != previous:
                    raise ValueError("备份期间文件发生变化")
            originals[str(target)] = {"sha256": previous, "backup": str(saved) if previous else None,
                                      "existed": previous is not None, "committed": False}
            expected[str(target)] = file_hash(temp) if temp else None

        manifest = backup / "manifest.json"
        result.update(id=self.id, path=str(path), originals=originals, after_sha256=expected, backup=str(backup))
        atomic_json(manifest, dict(result, status="pending"))
        try:
            for target, temp in changes:
                name = str(target)
                if target.is_symlink() or target.resolve() != target or _existing_hash(target) != originals[name]["sha256"]:
                    raise ValueError("待写入文件被其他程序修改，已停止")
                if temp:
                    if originals[name]["existed"]:
                        os.replace(temp, target)
                    else:
                        rename_new(temp, target)
                else:
                    target.unlink()
                applied.append(target)
                if target.is_symlink() or target.resolve() != target or _existing_hash(target) != expected[name]:
                    raise ValueError("写入后文件校验失败")
                originals[name]["committed"] = True
                atomic_json(manifest, dict(result, status="pending"))
            atomic_json(manifest, dict(result, status="committed"))
            return dict(result, status="完成" if changes else "无变化")
        except Exception as primary:
            errors = {}
            for target in reversed(applied):
                name = str(target)
                original = originals[name]
                try:
                    if target.is_symlink() or target.resolve() != target or _existing_hash(target) != expected[name]:
                        raise RuntimeError("回滚时发现外部修改")
                    if original["existed"]:
                        restore = target.with_name(".tag-restore-" + uuid.uuid4().hex)
                        try:
                            shutil.copy2(original["backup"], restore)
                            if file_hash(restore) != original["sha256"]:
                                raise ValueError("回滚备份校验失败")
                            os.replace(restore, target)
                        finally:
                            restore.unlink(missing_ok=True)
                    else:
                        target.unlink()
                    original["committed"] = False
                except Exception as exc:
                    errors[name] = str(exc)
            status = "rollback_incomplete" if errors else "rolled_back"
            try:
                atomic_json(manifest, dict(result, status=status, rollback_errors=errors))
            except Exception as exc:
                primary.add_note(f"回滚状态写入失败：{exc}")
            if errors:
                primary.add_note(f"回滚未完成，可从 {manifest} 恢复：{errors}")
            raise

    @staticmethod
    def retarget_backup(record, moved):
        """Rebind only moved targets while publication still holds both track locks."""
        paths = {str(src.resolve()): str(dst) for src, dst in moved}
        if record["path"] not in paths:
            raise ValueError("备份与归档曲目不符")
        updated = dict(record, status="committed", path=paths[record["path"]])
        for key in ("originals", "after_sha256"):
            updated[key] = {paths.get(name, name): value for name, value in record[key].items()}
        atomic_json(Path(record["backup"]) / "manifest.json", updated)

    def restore(self, track_path, manifest_path):
        path = Path(track_path).resolve()
        manifest = Path(manifest_path).resolve()
        if manifest.name != "manifest.json" or not manifest.is_relative_to(self.backup_root.parent.resolve()):
            raise ValueError("请选择 tag-backups 中的 manifest.json")
        record = json.loads(manifest.read_text(encoding="utf-8"))
        if Path(record["path"]) != path or not record["originals"]:
            raise ValueError("备份与所选曲目不符或没有可恢复的修改")
        changes, temporary = [], []
        with track_lock(path):
            pcm = self.pipeline.pcm_hash(path)
            if pcm != record["audio_sha256"]:
                raise ValueError("曲目 PCM 与备份不符")
            try:
                for name, original in record["originals"].items():
                    target = Path(name)
                    if not target.is_absolute() or target.is_symlink() or target.resolve() != target:
                        raise ValueError("备份目标路径无效")
                    if target not in (path, path.with_suffix(".txt"), path.with_suffix(".lrc"),
                                      path.with_name(path.name + ".amdl.json")):
                        if not target.name.endswith(".amdl.json") or not target.is_file():
                            raise ValueError("备份目标无效")
                        receipt = json.loads(target.read_text(encoding="utf-8"))
                        source = receipt.get("source") if isinstance(receipt, dict) else None
                        if not isinstance(source, dict) or source.get("path") != str(path):
                            raise ValueError("备份收据与所选音频无关")
                    # A crash can precede a progress write or follow a partial rollback.
                    # Only the original and the staged digest are safe in that window.
                    current = _existing_hash(target)
                    if record.get("status") in ("pending", "rollback_incomplete") and current == original["sha256"]:
                        continue
                    if current != record["after_sha256"][name]:
                        raise ValueError("备份后文件已修改，请重新选择备份")
                    if target == path and not original["backup"]:
                        raise ValueError("备份缺少原始音频")
                    temp = None
                    if original["backup"]:
                        saved = Path(original["backup"]).resolve()
                        if saved.parent != manifest.parent or file_hash(saved) != original["sha256"]:
                            raise ValueError("备份内容校验失败")
                        temp = target.with_name(".tag-restore-" + uuid.uuid4().hex + target.suffix)
                        temporary.append(temp)
                        shutil.copy2(saved, temp)
                        if file_hash(temp) != original["sha256"]:
                            raise ValueError("备份内容在复制期间变化")
                        if target == path:
                            self.pipeline.validate_audio(temp)
                            if self.pipeline.pcm_hash(temp) != pcm or self.pipeline.probe(temp) != self.pipeline.probe(path):
                                raise ValueError("备份音频校验失败")
                    changes.append((target, temp))
                prior = {Path(name): value for name, value in record["after_sha256"].items()}
                return self.commit(path, changes, self.backup_dir(path),
                                   {"audio_sha256": pcm, "restored_from": str(manifest)}, prior)
            finally:
                for temp in temporary:
                    temp.unlink(missing_ok=True)


def _existing_hash(path):
    return file_hash(path) if path.exists() else None


def _owner_dead(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except OSError:
            pass  # Access denied is not evidence of death.
        return False

    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    kernel.GetExitCodeProcess.restype = ctypes.c_int
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle.restype = ctypes.c_int
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 87  # ERROR_INVALID_PARAMETER
    try:
        code = ctypes.c_ulong()
        return bool(kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))) and code.value != 259
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def _open_lock(path, flags):
    if os.name != "nt":
        return os.open(path, flags | os.O_NOFOLLOW)
    # Allow deletion while inspecting the file, but exclude other reclaimers.
    import ctypes
    import msvcrt
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(str(path), 0x80000000, 4, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return msvcrt.open_osfhandle(handle, flags)


def _reclaim_lock(lock):
    try:
        if not stat.S_ISREG(lock.lstat().st_mode):
            return False
        with open(lock, "rb", opener=_open_lock) as handle:
            if os.name != "nt":
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(handle.fileno())
            if info.st_nlink != 1 or not os.path.samestat(info, lock.lstat()):
                return False
            try:
                owner = json.loads(handle.read(4096))
                pid = owner.get("pid") if isinstance(owner, dict) else None
            except (ValueError, RecursionError):
                pid = None
            if type(pid) is int and 0 < pid <= 0x7fffffff:
                if not _owner_dead(pid):
                    return False
            elif time.time() - info.st_mtime < 5:
                return False
            if not os.path.samestat(info, lock.lstat()):
                return False
            lock.unlink()
            return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


@contextmanager
def track_lock(path):
    lock = path.with_name(path.name + ".tag-lock")
    temp = lock.with_name(".tag-lock-" + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("x", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "created_at": time.time()}, handle)
        for attempt in range(2):
            try:
                rename_new(temp, lock)
                break
            except FileExistsError as exc:
                if attempt or not _reclaim_lock(lock):
                    raise ValueError("该文件正在进行标签或整理操作：" + str(path)) from exc
        owned = lock.lstat()
    finally:
        temp.unlink(missing_ok=True)
    try:
        yield
    finally:
        try:
            if os.path.samestat(owned, lock.lstat()):
                lock.unlink()
        except FileNotFoundError:
            pass


def _tracks(paths):
    """Also accept preview snapshots so UI writes retain their stale-file guards."""
    if isinstance(paths, (str, Path, dict)):
        paths = [paths]
    for path in paths:
        yield path if isinstance(path, dict) else read_track(path)


def apply_batch_edits(paths, edits, *, clear_fields=(), writer=None):
    changes = {k: v for k, v in edits.items() if v is not None and str(v).strip()}
    changes.update(dict.fromkeys(clear_fields, ""))
    changes = _normalized_edits(changes)
    writer = writer or TagWriter(Settings.load())
    return [writer.write(track, changes) for track in _tracks(paths)]


def resize_image(data, max_dim, ffmpeg, *, thumbnail=False):
    mime, width, height = image_info(data)
    if max_dim is not None and (not isinstance(max_dim, int) or max_dim < 1):
        raise ValueError("最大边长须为正整数")
    edge = min(max_dim or max(width, height), max(width, height))
    passthrough = not thumbnail and edge == max(width, height)
    codec = "png" if thumbnail or mime == "image/png" else "mjpeg"
    command = [str(ffmpeg), "-nostdin", "-v", "error", "-xerror", "-err_detect", "explode", "-i", "pipe:0"]
    if passthrough:
        command += ["-frames:v", "1", "-f", "null", "-"]
    else:
        command += ["-vf", f"scale={edge}:{edge}:force_original_aspect_ratio=decrease:flags=lanczos",
                    "-frames:v", "1", "-c:v", codec, "-f", "image2pipe", "pipe:1"]
    result = subprocess.run(command, input=data, capture_output=True, timeout=30,
                            **ffmpeg_subprocess_kwargs(ffmpeg))
    if result.returncode or (not passthrough and not result.stdout):
        raise ValueError("FFmpeg 无法读取或缩放封面")
    return data if passthrough else result.stdout


def replace_cover(paths, image_bytes_or_path, *, max_dim=None, ffmpeg=None, writer=None):
    writer = writer or TagWriter(Settings.load())
    data = (Path(image_bytes_or_path).read_bytes() if isinstance(image_bytes_or_path, (Path, str))
            else bytes(image_bytes_or_path))
    data = resize_image(data, max_dim, ffmpeg or writer.settings.ffmpeg)
    return [writer.write(track, {}, cover=data) for track in _tracks(paths)]


def _export_file(target, data):
    temp = target.with_name(".tag-export-" + uuid.uuid4().hex)
    try:
        temp.write_bytes(data)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def export_cover(track_path, destination_path) -> Path:
    cover = extract_cover_bytes(track_path)
    if not cover:
        raise ValueError("该曲目没有内嵌封面")
    data, mime = cover
    target = Path(destination_path)
    suffix = ".png" if mime == "image/png" else ".jpg"
    if target.is_dir():
        target = target / ("cover" + suffix)
    elif target.suffix.lower() not in ((".jpg", ".jpeg") if suffix == ".jpg" else (".png",)):
        target = target.with_suffix(suffix)
    return _export_file(target, data)


_TIMESTAMP = re.compile(r"\[(\d+):([0-5]\d)\.(\d{2,3})\]")


def shift_lrc_timestamps(text: str, delta_ms: int) -> str:
    def shift(match):
        minute, second, fraction = match.groups()
        ms = (int(minute) * 60 + int(second)) * 1000 + int(fraction.ljust(3, "0")) + delta_ms
        if ms < 0:
            return "[00:00.00]"
        minutes, rest = divmod(ms, 60000)
        seconds, millis = divmod(rest, 1000)
        digits = f"{millis:03d}"
        if len(fraction) == 2 and millis % 10 == 0:
            digits = digits[:2]
        return f"[{minutes:02d}:{seconds:02d}.{digits}]"
    return _TIMESTAMP.sub(shift, text)


def lrc_skip_reason(track, external=None):
    """Classify a scanned pair without touching files or using online matches."""
    if track.get("has_lyrics") or track.get("lyrics"):
        return "已有内嵌歌词"
    if external is not None:
        return external.error
    if not track["sidecars"][".lrc"]:
        return "缺少同名 LRC"
    return lrc_text_error(track["sidecar_lyrics"])


def lrc_text_error(text):
    if not text.strip():
        return "LRC 为空"
    if "\ufffd" in text or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        return "LRC 编码异常"
    if not re.sub(r"\[[^\]\r\n]*\]", "", text).strip():
        return "LRC 无歌词正文"
    return ""


def embed_lrc_file(track_path, lrc_path=None, writer=None):
    track = track_path if isinstance(track_path, dict) else read_track(track_path)
    text = read_lrc(lrc_path) if lrc_path else track["sidecar_lyrics"]
    if not text.strip():
        raise ValueError("LRC 文件缺失或为空")
    return apply_batch_edits([track], {"lyrics": text}, writer=writer)[0]


def export_embedded_lyrics(track_path, lrc_path=None) -> Path:
    path = Path(track_path)
    target = Path(lrc_path) if lrc_path else path.with_suffix(".lrc")
    if target.suffix.lower() != ".lrc":
        raise ValueError("请选择 .lrc 文件")
    with track_lock(path.resolve()):
        text = read_audio_fields(_open_audio(path))["lyrics"]
        if not text:
            raise ValueError("该曲目没有内嵌歌词")
        return _export_file(target, text.encode("utf-8"))


def search_lyrics(track, *, matcher=None):
    return (matcher or Matcher()).lyrics(track)
