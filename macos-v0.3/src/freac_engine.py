"""Native encoder profiles, DSP and single-image CUE support for Music 工作台.

The pipeline owns input verification, staging and publication. Encoder functions
here only write to its private staging path. All commands use argument vectors.
"""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import re
import uuid
from pathlib import Path, PureWindowsPath


@dataclasses.dataclass(frozen=True)
class DspOptions:
    sample_rate: str = "original"
    bit_depth: str = "original"
    loudness: str = "none"

    def __post_init__(self):
        for value, allowed in ((self.sample_rate, ("original", "48000", "44100")),
                               (self.bit_depth, ("original", "24", "16")),
                               (self.loudness, ("none", "replaygain", "ebu_r128"))):
            if value not in allowed:
                raise ValueError(f"无效的 DSP 选项：{value}")

    @classmethod
    def from_settings(cls, settings):
        return cls(settings.dsp_sample_rate, settings.dsp_bit_depth, settings.dsp_loudness)


# format -> extension, BoCA CLI ID, FFmpeg encoder
FORMATS = {
    "flac": (".flac", "flac", "flac"),
    "aac": (".m4a", "fdkaac", "aac"),
    "mp3": (".mp3", "lame", "libmp3lame"),
    "opus": (".opus", "opus", "libopus"),
    "alac": (".m4a", None, "alac"),
    "wavpack": (".wv", "wv", "wavpack"),
    "wav": (".wav", "sndfile-wave", "pcm_s16le"),
}


@dataclasses.dataclass(frozen=True)
class TranscodeProfile:
    id: str
    name: str
    format: str
    bitrate: int | None = None  # total kb/s across all channels
    compression: int | None = None
    vbr_quality: int | None = None
    dsp: DspOptions = DspOptions()

    def __post_init__(self):
        if (not re.fullmatch(r"[a-z0-9_]{1,64}", self.id) or not self.name.strip()
                or len(self.name) > 48 or not self.name.isprintable()):
            raise ValueError("预设标识或名称无效")
        if self.format not in FORMATS or not isinstance(self.dsp, DspOptions):
            raise ValueError("预设格式或 DSP 无效")
        if self.format == "flac":
            if type(self.compression) is not int or not 0 <= self.compression <= 8:
                raise ValueError("FLAC 压缩等级须在 0–8 之间")
        elif self.compression is not None:
            raise ValueError("只有 FLAC 支持压缩等级")
        if self.vbr_quality is not None:
            if self.format != "mp3" or type(self.vbr_quality) is not int or not 0 <= self.vbr_quality <= 9:
                raise ValueError("MP3 VBR 质量须在 0–9 之间")
        if not self.lossless and self.vbr_quality is None:
            low, high = {"mp3": (8, 320), "aac": (16, 512), "opus": (6, 510)}[self.format]
            if type(self.bitrate) is not int or not low <= self.bitrate <= high:
                raise ValueError(f"码率须在 {low}–{high} kb/s 之间")
            if self.format == "mp3" and self.bitrate not in (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 192, 224, 256, 320):
                raise ValueError("不支持的 MP3 CBR 码率")
        elif self.bitrate is not None:
            raise ValueError("无损或 VBR 预设不接受固定码率")

    @property
    def extension(self):
        return FORMATS[self.format][0]

    @property
    def lossless(self):
        return self.format in ("flac", "alac", "wavpack", "wav")

    @property
    def folder(self):
        return BUILTIN_PROFILES[self.id].name if self.id in BUILTIN_PROFILES else self.id

    @property
    def quality(self):
        if self.compression is not None:
            return f"无损 · 压缩 {self.compression}"
        if self.vbr_quality is not None:
            return f"VBR · V{self.vbr_quality}"
        return "无损" if self.lossless else f"{self.bitrate} kb/s"

    def to_dict(self):
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        data["dsp"] = DspOptions(**data.get("dsp", {}))
        return cls(**data)


BUILTIN_PROFILES = {p.id: p for p in (
    TranscodeProfile("flac", "FLAC", "flac", compression=5),
    TranscodeProfile("aac_256", "AAC-LC 256k", "aac", 256),
    TranscodeProfile("aac_320", "AAC-LC 320k", "aac", 320),
    TranscodeProfile("aac_128", "AAC-LC 128k", "aac", 128),
    TranscodeProfile("mp3_320", "MP3 320k", "mp3", 320),
    TranscodeProfile("mp3_v0", "MP3 V0", "mp3", vbr_quality=0),
    TranscodeProfile("opus_192", "Opus 192k", "opus", 192),
    TranscodeProfile("alac", "ALAC 无损", "alac"),
    TranscodeProfile("wavpack", "WavPack", "wavpack"),
    TranscodeProfile("wav", "WAV", "wav"),
)}


def profiles(custom=()):
    result = BUILTIN_PROFILES.copy()
    names = {p.name.casefold() for p in result.values()}
    for data in custom:
        p = TranscodeProfile.from_dict(data)
        if not p.id.startswith("custom_") or p.id in result or p.name.casefold() in names:
            raise ValueError("自定义预设的名称或标识重复或无效")
        result[p.id] = p
        names.add(p.name.casefold())
    return result


def resolve_profile(value, custom=()):
    if isinstance(value, TranscodeProfile):
        return value
    try:
        return profiles(custom)["aac_256" if value == "aac" else value]
    except KeyError as exc:
        raise ValueError(f"未知转码预设：{value}") from exc


def save_custom_preset(settings, name, base, **changes):
    """Validate a new preset, then select it in the caller's Settings snapshot."""
    profile = dataclasses.replace(resolve_profile(base, settings.transcode_presets),
                                  id="custom_" + uuid.uuid4().hex, name=name.strip(), **changes)
    updated = [*settings.transcode_presets, profile.to_dict()]
    profiles(updated)
    settings.transcode_presets = updated
    settings.active_transcode_preset = profile.id
    return profile


def delete_custom_preset(settings, preset_id):
    if not preset_id.startswith("custom_") or preset_id not in profiles(settings.transcode_presets):
        raise ValueError("请选择已保存的自定义预设")
    settings.transcode_presets = [p for p in settings.transcode_presets if p["id"] != preset_id]
    if settings.active_transcode_preset == preset_id:
        settings.active_transcode_preset = "aac_256"


def _boca_args(p, channels, aac_encoder):
    if p.format == "flac":
        return ["-c", str(p.compression)]
    if p.format == "aac":
        mode = ["-f", "AAC"] if aac_encoder == "coreaudio" else ["-m", "LC"]
        return [*mode, "-b", str(p.bitrate // channels)]
    if p.format == "mp3":
        return ["-m", "VBR", "-q", str(p.vbr_quality)] if p.vbr_quality is not None else ["-m", "CBR", "-b", str(p.bitrate)]
    if p.format == "opus":
        return ["--bitrate", str(p.bitrate)]
    return ["-h"] if p.format == "wavpack" else []


def _ffmpeg_args(pipe, source, staged, p, dsp, info, segment, cue_tags):
    args = [pipe.settings.ffmpeg, "-nostdin", "-v", "error", "-xerror"]
    if segment:
        start_sample = round(segment.start_sec * info.rate)
        args += ["-ss", f"{start_sample / info.rate:.9f}"]
    args += ["-i", source]
    filters = []
    if segment:
        # Trim before loudnorm/resampling so filters measure this track only.
        samples = round(segment.end_sec * info.rate) - start_sample
        filters.append(f"atrim=end_sample={samples}")
    rate = info.rate if dsp.sample_rate == "original" else int(dsp.sample_rate)
    if p.format == "opus":
        if dsp.sample_rate == "44100":
            raise ValueError("Opus 固定以 48 kHz 解码，请选择 48 kHz 或保持原样")
        rate = 48000
    if p.format in ("aac", "mp3"):
        rate = min(rate, 96000 if p.format == "aac" else 48000)
    if dsp.loudness == "ebu_r128":
        filters.append("loudnorm=I=-23:TP=-1:LRA=7")
    resample = f"aresample={rate}"
    if dsp.loudness == "ebu_r128":
        layout = {"1 channels": "mono", "2 channels": "stereo"}.get(info.layout, info.layout)
        resample += f":ochl={layout}"
    if dsp.bit_depth != "original":
        fmt = "s16" if dsp.bit_depth == "16" else "s32"
        resample += f":osf={fmt}:output_sample_bits={dsp.bit_depth}:dither_method=triangular"
    filters.append(resample)
    args += ["-map", "0:a:0", "-map_metadata", "0", "-map_chapters", "-1",
             "-af", ",".join(filters), "-ar", str(rate)]
    depth = info.bits if dsp.bit_depth == "original" else int(dsp.bit_depth)
    codec = FORMATS[p.format][2]
    if p.format == "wav":
        codec = info.codec if dsp.bit_depth == "original" and info.codec.startswith("pcm_") and info.codec.endswith("le") else f"pcm_s{depth if depth in (16, 24, 32) else 16}le"
    args += ["-c:a", codec]
    if p.lossless and depth:
        fmt = "s16" if depth <= 16 else "s32"
        if p.format == "wav" and codec.startswith("pcm_f"):
            fmt = "flt" if "32" in codec else "dbl"
        if p.format in ("alac", "wavpack"):
            fmt += "p"
        args += ["-sample_fmt", fmt]
        if depth == 24:
            args += ["-bits_per_raw_sample", "24"]
    if p.bitrate:
        args += ["-b:a", f"{p.bitrate}k"]
    if p.format == "aac":
        args += ["-profile:a", "aac_low"]
    if p.compression is not None:
        args += ["-compression_level", str(p.compression)]
    if p.vbr_quality is not None:
        args += ["-q:a", str(p.vbr_quality)]
    if cue_tags:
        # WAV also has RIFF INFO tags. Keep those consistent with the ID3 tags
        # that are written to the staging file after encoding.
        tags = dict(cue_tags)
        tags["track"] = tags.pop("tracknumber") + "/" + tags.pop("tracktotal")
        tags["album_artist"] = tags.pop("albumartist")
        for key, value in tags.items():
            if value:
                args += ["-metadata", f"{key}={value}"]
    return args + [staged]


def render(pipe, source, staged, profile, dsp, info, segment=None, cue_tags=None):
    """Encode one complete file or CUE interval. ReplayGain is measured per output."""
    p = profile
    channels = 1 if info.layout in ("mono", "1 channels") else 2
    if p.format == "aac" and info.layout not in ("mono", "stereo", "1 channels", "2 channels"):
        raise ValueError("AAC 便携预设仅支持单声道／立体声")
    boca = pipe.settings.aac_encoder if p.format == "aac" else FORMATS[p.format][1]
    # fre:ac takes integer kb/s per channel. CoreAudio rejects 256k mono.
    limit = 192 if boca == "coreaudio" else 256
    bitrate_ok = p.format != "aac" or (p.bitrate % channels == 0 and p.bitrate // channels <= limit)
    if boca and segment is None and dsp == DspOptions() and bitrate_ok:
        args = [pipe.settings.freac, f"--encoder={boca}", "--superfast",
                f"--threads={max(1, 10 // int(pipe.settings.workers))}", "-o", staged, "--",
                *_boca_args(p, channels, pipe.settings.aac_encoder), source]
        cwd = Path(pipe.settings.freac).parent
    else:
        args = _ffmpeg_args(pipe, source, staged, p, dsp, info, segment, cue_tags)
        cwd = None
    code, output = pipe.run_process(args, cwd=cwd)
    if code or not staged.is_file() or not staged.stat().st_size:
        raise RuntimeError(f"{Path(args[0]).name} 转码失败：{output[-1800:]}")
    if dsp.loudness == "replaygain":
        code, analysis = pipe.run_process([pipe.settings.ffmpeg, "-nostdin", "-hide_banner",
                                           "-i", staged, "-map", "0:a:0", "-af", "replaygain", "-f", "null", "-"])
        gain = re.search(r"track_gain\s*=\s*([+-]?[\d.]+ dB)", analysis)
        peak = re.search(r"track_peak\s*=\s*([\d.]+)", analysis)
        if code or not gain or not peak:
            raise ValueError("无法测量 ReplayGain")
        return {"replaygain_track_gain": gain[1], "replaygain_track_peak": peak[1]}
    return {}


# Additional portable text fields beyond those edited by the existing tag panel.
ID3_TEXT = {"composer": "TCOM", "copyright": "TCOP", "grouping": "TIT1", "subtitle": "TIT3",
            "conductor": "TPE3", "lyricist": "TEXT", "isrc": "TSRC", "bpm": "TBPM",
            "titlesort": "TSOT", "artistsort": "TSOP", "albumsort": "TSOA"}
MP4_TEXT = {"composer": "©wrt", "copyright": "cprt", "comment": "©cmt", "grouping": "©grp",
            "titlesort": "sonm", "artistsort": "soar", "albumsort": "soal"}


# Native frames are kept alongside portable text. A file tag cannot shadow this key.
_ID3_FRAMES = object()


def read_metadata(path, pipe):
    """Read portable text and artwork, including WAV ID3 and RIFF INFO."""
    from music_tags import ID3_KEYS, MP4_KEYS, MP4, mutagen
    from mutagen.apev2 import APEBinaryValue
    from mutagen.flac import Picture
    from mutagen.id3 import ID3

    audio = mutagen.File(path)
    tags = audio.tags if audio is not None and audio.tags is not None else {}
    fields, pictures = {}, []
    if isinstance(audio, MP4):
        for field, atom in (MP4_KEYS | MP4_TEXT).items():
            if atom in tags:
                fields[field] = list(map(str, tags[atom]))
        for key, atom in (("tracknumber", "trkn"), ("discnumber", "disk")):
            if tags.get(atom):
                number, total = tags[atom][0]
                fields[key] = [f"{number}/{total}" if total else str(number)]
        for key, values in tags.items():
            if key.startswith("----:com.apple.iTunes:") and key.rsplit(":", 1)[-1] not in ("iTunSMPB", "iTunNORM"):
                fields[key.split(":", 2)[2].lower()] = [bytes(v).decode("utf-8", "replace") for v in values]
        pictures.extend(bytes(pic) for pic in tags.get("covr", []))
    elif isinstance(tags, ID3):
        for field, frame in (ID3_KEYS | ID3_TEXT).items():
            if frame in tags:
                fields[field] = list(map(str, tags[frame].text))
        if frames := tags.getall("USLT"):
            fields["lyrics"] = [frames[0].text]
        if frames := tags.getall("COMM"):
            fields["comment"] = list(map(str, frames[0].text))
        for frame in tags.getall("TXXX"):
            fields[frame.desc.lower()] = list(map(str, frame.text))
        native = {kind: tags.getall(kind) for kind in ("USLT", "COMM", "SYLT")}
        if any(native.values()):
            fields[_ID3_FRAMES] = native
        pictures.extend(pic.data for pic in tags.getall("APIC"))
    else:
        pictures.extend(pic.data for pic in getattr(audio, "pictures", []))
        for key, value in tags.items():
            key = key.lower()
            if key == "metadata_block_picture":
                pictures.extend(Picture(base64.b64decode(item)).data for item in value)
            elif isinstance(value, APEBinaryValue):
                if key.startswith("cover art") and b"\0" in bytes(value):
                    pictures.append(bytes(value).split(b"\0", 1)[1])
            elif key not in ("encoder", "cuesheet"):
                fields[key] = list(map(str, value)) if isinstance(value, list) else str(value).split("\0")
    if Path(path).suffix.lower() == ".wav":
        # FFmpeg-generated WAVs frequently use INFO instead of ID3.
        code, output = pipe.run_process([pipe.settings.ffmpeg, "-v", "error", "-i", path,
                                         "-map_metadata", "0", "-f", "ffmetadata", "-"])
        if not code:
            # Unescape continued lines only after separating metadata records.
            for line in re.split(r"(?<!\\)\r?\n", output):
                key, sep, value = line.partition("=")
                if sep and key.lower() in ("title", "artist", "album", "date", "genre", "track", "album_artist", "comment"):
                    fields.setdefault(key.lower(), [re.sub(r"\\(.)", r"\1", value, flags=re.S)])
    for alias, key in (("album_artist", "albumartist"), ("album artist", "albumartist"),
                       ("year", "date"), ("track", "tracknumber"), ("disc", "discnumber"),
                       ("totaltracks", "tracktotal"), ("totaldiscs", "disctotal")):
        if alias in fields:
            fields.setdefault(key, fields.pop(alias))
    return fields, pictures


def _gain_field(key):
    return key.lower().rsplit(":", 1)[-1].startswith(("replaygain_", "r128_"))


def write_metadata(path, fields, pictures, *, reset_gain=False, gain=None):
    """Merge metadata into the staged container using its native tag types."""
    from music_tags import ID3_CLASSES, MP4_KEYS, MP4, MP4Cover, FLAC, Picture, mutagen
    from mutagen.id3 import APIC, COMM, Frames, ID3, TXXX, USLT
    from mutagen.wavpack import WavPack

    audio = mutagen.File(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    fields = fields.copy()
    native = fields.pop(_ID3_FRAMES, {})
    note = ""
    if isinstance(tags, ID3):
        for kind, frames in native.items():
            if frames:
                tags.setall(kind, frames)
                if kind == "USLT":
                    fields.pop("lyrics", None)
                elif kind == "COMM":
                    fields.pop("comment", None)
    elif native:
        lost = [kind for kind, frames in native.items() if frames and
                (kind == "SYLT" or len(frames) > 1 or frames[0].desc or frames[0].lang != "und")]
        if lost:
            note = "；警告：目标格式无法完整保留 " + "、".join(lost) + " 的语言、说明或同步信息"
    if reset_gain:
        for key in list(tags.keys()):
            if _gain_field(key) or key.startswith("RVA2:"):
                del tags[key]
        fields = {k: v for k, v in fields.items() if not _gain_field(k)}
    mp4_text = MP4_KEYS | MP4_TEXT
    fields = {**fields, **{k: [v] for k, v in (gain or {}).items()}}
    for key, total in (("tracknumber", "tracktotal"), ("discnumber", "disctotal")):
        if key in fields and total in fields:
            fields[key] = [fields[key][0].split("/")[0] + "/" + fields[total][0]]
    for key, values in fields.items():
        if not values or key in ("vendor", "encoder"):
            continue
        if isinstance(audio, MP4):
            if key in mp4_text:
                tags[mp4_text[key]] = values
            elif key in ("tracknumber", "discnumber"):
                match = re.fullmatch(r"(\d+)(?:/(\d+))?", values[0])
                if match:
                    tags["trkn" if key == "tracknumber" else "disk"] = [(int(match[1]), int(match[2] or 0))]
            else:
                tags["----:com.apple.iTunes:" + key] = [v.encode("utf-8") for v in values]
        elif isinstance(tags, ID3):
            if key in ID3_CLASSES:
                tags.add(ID3_CLASSES[key](encoding=3, text=values))
            elif key in ID3_TEXT:
                tags.add(Frames[ID3_TEXT[key]](encoding=3, text=values))
            elif key == "comment":
                tags.setall("COMM", [COMM(encoding=3, lang="und", desc="", text=values)])
            elif key == "lyrics":
                tags.setall("USLT", [USLT(encoding=3, lang="und", desc="", text=values[0])])
            else:
                tags.add(TXXX(encoding=3, desc=key, text=values))
        elif isinstance(audio, WavPack):
            ape_key = {"albumartist": "Album Artist", "tracknumber": "Track", "date": "Year"}.get(key, key)
            tags[ape_key] = "\0".join(values)
        else:
            if key in ("tracknumber", "discnumber") and "/" in values[0]:
                number, total = values[0].split("/", 1)
                tags[key.replace("number", "total")] = [total]
                values = [number]
            tags[key] = values
    if pictures:
        if isinstance(audio, FLAC):
            audio.clear_pictures()
        elif isinstance(tags, ID3):
            tags.delall("APIC")
        blocks = []
        for i, data in enumerate(pictures):
            png = data.startswith(b"\x89PNG")
            pic = Picture()
            pic.data, pic.type, pic.mime = data, 3 if i == 0 else 0, "image/png" if png else "image/jpeg"
            if isinstance(audio, FLAC):
                audio.add_picture(pic)
            elif isinstance(audio, MP4):
                blocks.append(MP4Cover(data, imageformat=MP4Cover.FORMAT_PNG if png else MP4Cover.FORMAT_JPEG))
            elif isinstance(tags, ID3):
                tags.add(APIC(encoding=3, mime=pic.mime, type=pic.type, desc=f"Cover {i+1}", data=data))
            elif isinstance(audio, WavPack):
                name = "Cover Art (Front)" if i == 0 else f"Cover Art (Other {i})"
                tags[name] = (b"cover.png" if png else b"cover.jpg") + b"\0" + data
            else:
                blocks.append(base64.b64encode(pic.write()).decode("ascii"))
        if blocks:
            tags["covr" if isinstance(audio, MP4) else "metadata_block_picture"] = blocks
    audio.save()
    return note


@dataclasses.dataclass(frozen=True)
class CueTrack:
    number: int
    title: str
    performer: str
    start_sec: float
    end_sec: float


@dataclasses.dataclass(frozen=True)
class CueSheet:
    path: Path
    audio: Path
    title: str
    performer: str
    date: str
    genre: str
    tracks: tuple[CueTrack, ...]
    reference: str
    selected_audio: Path | None
    audio_identity: tuple[int, int, str] | None = dataclasses.field(default=None, compare=False)
    cue_sha256: str | None = dataclasses.field(default=None, compare=False)
    encoding: str | None = dataclasses.field(default=None, compare=False)


def _audio_identity(identity):
    return identity["size"], identity["mtime_ns"], identity["sha256"]


def _cue_audio(cue, reference, selected):
    extensions = {".flac", ".wav", ".ape", ".wv", ".m4a"}
    named = cue.parent / reference
    if selected:
        named = Path(selected).resolve()
    elif not named.is_file() and "\\" in reference:
        # A CUE exported on Windows can refer to a subfolder using backslashes.
        relative = PureWindowsPath(reference)
        if not relative.anchor:
            named = cue.parent.joinpath(*relative.parts)
    if named.is_file() and named.suffix.lower() in extensions:
        return named
    if not selected:
        def stem(path):
            return re.sub(r"[\W_]+", "", path.stem.casefold())
        names = {stem(named), stem(cue)} - {""}
        files = [p for p in cue.parent.iterdir()
                 if not p.name.startswith(".") and not p.is_symlink() and p.suffix.lower() in extensions and p.is_file()]
        matches = [p for p in files if stem(p) in names]
        if not matches:
            matches = [p for p in files if stem(p) and any(n in stem(p) or stem(p) in n for n in names)]
        if len(matches) == 1:
            return matches[0]
    raise FileNotFoundError(f"无法唯一确定 CUE 引用的音频：{reference}")


def parse_cue(path, probe=None, audio_path=None, encoding: str | None = None):
    """Parse a single-file audio CUE. INDEX 00 pregaps stay on the preceding track."""
    from music_core import source_identity
    sheet = _parse_cue(path, probe, audio_path, encoding)
    return dataclasses.replace(sheet, audio_identity=_audio_identity(source_identity(sheet.audio)))


def _decode_cue(raw):
    utf = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    try:
        return raw.decode(utf), utf
    except UnicodeDecodeError:
        pass
    # An odd run of accented Latin bytes inside a word makes GBK consume
    # the next ASCII letter (Mötley -> M鰐ley). Prefer consecutive GB2312
    # Han pairs if the same sheet also contains ordinary Chinese text.
    accents = re.finditer(rb"(?<=[A-Za-z])[\xc0-\xd6\xd8-\xf6\xf8-\xff]+(?=[A-Za-z])", raw)
    western = any(len(m[0]) % 2 for m in accents) and not re.search(rb"(?:[\xb0-\xf7][\xa1-\xfe]){2}", raw)
    for codec in (("cp1252", "gbk") if western else ("gbk", "cp1252")):
        try:
            return raw.decode(codec), codec
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别 CUE 文本编码")


def _parse_cue(path, probe, audio_path, encoding: str | None = None):
    path = Path(path).resolve()
    raw = path.read_bytes()
    if encoding is None:
        text, encoding = _decode_cue(raw)
    else:
        text = raw.decode(encoding)
    album, tracks, reference = {}, [], None
    for line in text.splitlines():
        match = re.fullmatch(r'\s*(REM\s+(?:DATE|GENRE)|TITLE|PERFORMER|FILE|TRACK|INDEX)\s+(.+?)\s*', line, re.I)
        if not match:
            continue
        key, value = match[1].upper().split()[-1], match[2]
        if key == "FILE":
            filename = re.fullmatch(r'(?:"([^"]+)"|(.+?))\s+\S+', value)
            if reference is not None or not filename or tracks:
                raise ValueError("请选择引用单个音频文件的整轨 CUE")
            reference = filename[1] or filename[2]
        elif key == "TRACK":
            track = re.fullmatch(r"(\d+)\s+AUDIO", value, re.I)
            if not reference or not track or not 1 <= int(track[1]) <= 99 or (tracks and int(track[1]) <= tracks[-1]["number"]):
                raise ValueError(f"CUE 音轨编号或类型无效：{value}")
            tracks.append({"number": int(track[1])})
        elif key == "INDEX":
            if value.split()[:1] != ["01"]:
                continue
            index = re.fullmatch(r"01\s+(\d+):(\d{2}):(\d{2})", value)
            if not tracks or not index or int(index[2]) >= 60 or int(index[3]) >= 75 or "start" in tracks[-1]:
                raise ValueError(f"CUE INDEX 01 无效：{value}")
            tracks[-1]["start"] = (int(index[1]) * 60 + int(index[2])) * 75 + int(index[3])
        else:
            dest = tracks[-1] if tracks else album
            dest[key] = value.strip('"')
    if not tracks or any("start" not in t for t in tracks):
        raise ValueError("CUE 缺少音轨或 INDEX 01")
    audio = _cue_audio(path, reference, audio_path)
    from music_tags import mutagen
    try:
        media = mutagen.File(audio)
    except mutagen.MutagenError:
        media = None  # FFmpeg can read some files with damaged metadata.
    duration = media.info.length if media is not None else 0
    if probe is not None:
        info = probe(audio)
        duration = duration or info.duration
    elif not duration:
        from music_core import Pipeline, Settings
        duration = Pipeline(Settings.load()).probe(audio).duration
    starts = [t["start"] / 75 for t in tracks] + [duration]
    if any(a >= b for a, b in zip(starts, starts[1:])):
        raise ValueError("CUE 音轨起点须递增且小于音频总时长")
    artist = album.get("PERFORMER", "")
    parsed = tuple(CueTrack(t["number"], t.get("TITLE", f'Track {t["number"]:02}'),
                            t.get("PERFORMER", artist), starts[i], starts[i + 1]) for i, t in enumerate(tracks))
    return CueSheet(path, audio, album.get("TITLE", path.stem), artist, album.get("DATE", ""),
                    album.get("GENRE", ""), parsed, reference, audio if audio_path else None,
                    cue_sha256=hashlib.sha256(raw).hexdigest(), encoding=encoding)


def split_cue(cue, output_dir, preset="flac", dsp=None, *, pipeline=None, audio_path=None):
    """Split into output_dir, returning a pipeline Result for every track, including skips."""
    from music_core import Pipeline, Result, Settings, redact
    from music_organizer import transcode_name
    pipe = pipeline or Pipeline(Settings.load())
    if isinstance(cue, CueSheet):
        sheet = _parse_cue(cue.path, pipe.probe, cue.selected_audio, cue.encoding)
        if sheet != cue or (cue.cue_sha256 is not None and sheet.cue_sha256 != cue.cue_sha256):
            raise ValueError("CUE 或音频在预览后发生变化，请重新载入")
    else:
        sheet = _parse_cue(cue, pipe.probe, audio_path)
    profile = resolve_profile(preset, pipe.settings.transcode_presets)
    dsp = resolve_dsp(dsp, profile)
    source = sheet.audio
    prepared = pipe.prepare_source(source)
    if isinstance(cue, CueSheet) and cue.audio_identity is not None and _audio_identity(prepared[1]) != cue.audio_identity:
        raise ValueError("整轨音频在预览后发生变化，请重新载入")
    fields, pictures = read_metadata(source, pipe)
    for folder in dict.fromkeys((sheet.path.parent, source.parent)):
        cover = next((folder / (name + ext) for name in ("cover", "folder", "front")
                      for ext in (".jpg", ".jpeg", ".png") if (folder / (name + ext)).is_file()), None)
        if cover:
            pictures = [cover.read_bytes()]
            break
    cover_hashes = [hashlib.sha256(p).hexdigest() for p in pictures]
    pipe.emit("total", len(sheet.tracks))
    results = []
    for track in sheet.tracks:
        name = transcode_name(track.title or "Track", source, profile.extension)
        target = Path(output_dir).resolve() / name
        tags = {"title": track.title, "artist": track.performer, "album": sheet.title, "albumartist": sheet.performer,
                "date": sheet.date, "genre": sheet.genre, "tracknumber": str(track.number), "tracktotal": str(len(sheet.tracks))}
        if pipe.stop.is_set():
            result = Result(str(source), profile.id, "已取消", detail=name)
        else:
            try:
                merged = {**fields, **{key: [v] for key, v in tags.items() if v}}
                result = pipe.encode(source, target, profile, dsp, prepared, segment=track,
                                     metadata=(merged, pictures), cue_spec={"tags": tags, "covers": cover_hashes})
            except Exception as exc:
                result = Result(str(source), profile.id, "失败", detail=f"{name}：{redact(str(exc))}")
        pipe.record(result)
        results.append(result)
    return results


def resolve_dsp(value, profile):
    if isinstance(value, dict):
        return DspOptions(**value)
    if value is not None and not isinstance(value, DspOptions):
        raise ValueError("无效的 DSP 配置")
    return profile.dsp if value is None else value
