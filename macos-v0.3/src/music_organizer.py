"""Dry-run filename templates and collision-safe audio/LRC moves."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
import errno
import os
from pathlib import Path
import re
import shutil
import stat
from string import Formatter
import uuid

from freac_engine import BUILTIN_PROFILES
from mac_files import remove_entry
from music_core import AUDIO_EXTENSIONS, FOLDER_LAYOUT_LABELS, Settings, file_hash, rename_new as _rename_new
from music_tags import TagWriter, apply_batch_edits, mutagen, read_audio_fields, read_track, track_lock


DEFAULT_TEMPLATE = "{album_artist}/{album}/{track:02d} - {title}"
FALLBACK = {"title": "未知曲目", "artist": "未知艺人", "album_artist": "未知艺人", "album": "未知专辑",
            "track": "0", "disc": "0", "year": "未知年份", "genre": "未知流派"}
NUMBER_FIELDS = {"track", "disc"}
FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
DEVICE = re.compile(r"^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])(?:\.|$)", re.I)


def _safe_name(value):
    name = FORBIDDEN.sub("_", value).strip().rstrip(". ") or "_"
    return "_" + name if DEVICE.match(name) else name


def _parse(template):
    template = template.replace("\\", "/")
    parts = template.split("/")
    if re.match(r"^[A-Za-z]:", template) or any(part in ("", ".", "..") for part in parts):
        raise ValueError("请输入相对路径模板，每级目录须有名称")
    parsed = [list(Formatter().parse(part)) for part in parts]
    for part in parsed:
        for _, key, spec, conversion in part:
            if key is None:
                continue
            if key not in FALLBACK or conversion:
                raise ValueError("模板字段无效：" + str(key))
            if spec and (key not in NUMBER_FIELDS or not re.fullmatch(r"(?:0[1-9])?d", spec)):
                raise ValueError("仅曲目和碟号支持数字格式，例如 {track:02d}")
    return parsed


def _format_part(tokens, track):
    parts = []
    for literal, key, spec, _ in tokens:
        parts.append(literal)
        if key is not None:
            value = track.get(key) or FALLBACK[key]
            if spec:
                value = format(int(value) if value.isdecimal() else 0, spec)
            parts.append(value)
    return _safe_name("".join(parts))


@dataclass(frozen=True)
class RenamePlanItem:
    source: Path
    destination: Path
    sidecar_lrc_src: Path | None
    sidecar_lrc_dst: Path | None
    status: str
    reason: str
    _base: Path = field(repr=False, compare=False)
    _audio_stat: tuple = field(repr=False, compare=False)
    _lrc_stat: tuple | None = field(repr=False, compare=False)
    _companions: tuple | None = field(repr=False, compare=False, default=None)


def _stamp(path):
    st = path.stat()
    # exFAT modification times can be shared by two same-length edits.
    # Use a content stamp on low-resolution timestamps or missing file IDs.
    identity = (file_hash(path) if not st.st_ino or st.st_mtime_ns % 10_000_000 == 0
                else st.st_ino)
    return st.st_dev, identity, st.st_size, st.st_mtime_ns


def _companions(src, dst):
    pairs = ((src.with_suffix(".txt"), dst.with_suffix(".txt")),
             (src.with_name(src.name + ".amdl.json"), dst.with_name(dst.name + ".amdl.json")))
    return tuple((source, target, _stamp(source)) for source, target in pairs if source.is_file())


def _output_paths(audio):
    return (audio, audio.with_suffix(".lrc"), audio.with_suffix(".txt"), audio.with_name(audio.name + ".amdl.json"))


def _conflict(item):
    src, dst = item.source, item.destination
    if dst.resolve() != dst or not dst.is_relative_to(item._base):
        return "目标目录包含链接或超出所选目录"
    if not src.is_file() or src.resolve() != src or _stamp(src) != item._audio_stat:
        return "源文件已移动或修改"
    lrc = src.with_suffix(".lrc")
    if os.path.lexists(lrc) != bool(item.sidecar_lrc_src):
        return "同名 LRC 已变化"
    if item.sidecar_lrc_src and (not lrc.is_file() or lrc.is_symlink() or _stamp(lrc) != item._lrc_stat):
        return "LRC 已修改或为链接"
    if any(p.exists() and not p.is_dir() for p in dst.parents):
        return "目标的上级路径不是目录"
    targets = _output_paths(dst) if item._companions is not None else (dst, dst.with_suffix(".lrc"))
    if any(os.path.lexists(p) for p in targets):
        return "目标音频或同名 LRC 已存在"
    if item._companions is not None and (_companions(src, dst) != item._companions or any(
        source.is_symlink() or os.path.lexists(target) for source, target, _ in item._companions
    )):
        return "关联的歌词文件或校验记录已变化，或目标已存在"
    return ""


def _plan_move(src, dst, base, include_output_sidecars, *, source_stamp=None):
    lrc = src.with_suffix(".lrc")
    has_lrc = lrc.is_file()
    item = RenamePlanItem(src, dst, lrc if has_lrc else None, dst.with_suffix(".lrc") if has_lrc else None,
                          "ready", "", base, source_stamp or _stamp(src), _stamp(lrc) if has_lrc else None,
                          _companions(src, dst) if include_output_sidecars else None)
    if src == dst:
        return replace(item, status="unchanged", reason="路径已匹配")
    reason = _conflict(item)
    return replace(item, status="conflict", reason=reason) if reason else item


def _selected_source(path):
    # /var aliases /private/var on macOS. Preserve the leaf to reject file symlinks.
    source = Path(path)
    return source.parent.resolve() / source.name


def plan_rename(paths, base_dir, template=DEFAULT_TEMPLATE, *, include_output_sidecars=False):
    parsed = _parse(template)
    base = Path(base_dir).resolve()
    items = []
    for src in dict.fromkeys(_selected_source(p) for p in paths):
        stamp = _stamp(src)
        track = read_track(src, fingerprint=False)
        relative = Path(*(_format_part(part, track) for part in parsed))
        dst = base / relative.parent / (relative.name + src.suffix)
        items.append(_plan_move(src, dst, base, include_output_sidecars, source_stamp=stamp))
    return _check_batch(items)


def _check_batch(items):
    targets = Counter(str(item.destination).casefold() for item in items)
    lrc_sources = Counter(item.sidecar_lrc_src for item in items if item.sidecar_lrc_src)
    stems = Counter(str(item.destination.with_suffix(".lrc")).casefold() for item in items)
    planned_files = {str(p).casefold() for i in items for p in (i.destination, i.sidecar_lrc_dst) if p}
    result = []
    for item in items:
        if item.status == "ready":
            if targets[str(item.destination).casefold()] > 1 or any(str(p).casefold() in planned_files for p in item.destination.parents):
                item = replace(item, status="conflict", reason="多首曲目的目标路径冲突")
            elif item.sidecar_lrc_src and (lrc_sources[item.sidecar_lrc_src] > 1 or stems[str(item.sidecar_lrc_dst).casefold()] > 1):
                item = replace(item, status="conflict", reason="多首曲目共用 LRC 路径")
        result.append(item)
    return result


TASK_FOLDER = re.compile(r"\d{8}-\d{6}-[a-fA-F0-9]+")
FORMAT_FOLDERS = {"alac", "aac", "mp3", "opus"} | {p.folder.casefold() for p in BUILTIN_PROFILES.values()}


def transcode_name(title, source, extension):
    """Keep numeric song titles intact. Only infer track prefixes on untagged files."""
    text = (title or "").strip()
    if not text:
        stem = source.stem.strip()
        text = re.sub(r"^(?:\d{1,3}\s*[-–—.)、_]\s*|0\d{1,2}\s+)(?=\S)", "", stem)
    # Leave enough bytes for a duplicate number, extension and the temporary
    # .amdl.json receipt on volumes with a 255-byte component limit.
    name = _safe_name(text[:150].encode("utf-8")[:180].decode("utf-8", "ignore"))
    return ("_" if name.startswith(".") else "") + name + extension


def layout_tags(source, *, fallback=True):
    audio = mutagen.File(source)
    if audio is None:
        raise ValueError(f"无法读取音频标签：{source}")
    track = read_audio_fields(audio)
    track["title"] = track.get("title") or (source.stem if fallback else "")
    track["codec"] = getattr(audio.info, "codec", "")
    return track


def layout_relative(source, track, layout, *, legacy_relative=None, template=None):
    """Choose the album directory from tags, retaining the engine filename by default."""
    artist = _safe_name(track.get("album_artist") or track.get("artist") or FALLBACK["artist"])
    album = _safe_name(track.get("album") or FALLBACK["album"])
    # A tag must never put a published album back into a hidden staging directory.
    artist, album = (("_" + part if part.startswith(".") else part) for part in (artist, album))
    name = source.name
    if template:
        fields = dict(track, album_artist=artist)
        formatted = Path(*(_format_part(tokens, fields) for tokens in _parse(template)))
        name = formatted.name + source.suffix
        if layout == "legacy_task":
            return formatted.with_name(name)
    if layout == "legacy_task":
        return legacy_relative
    if layout == "artist_album":
        return Path(artist, album, name)
    if layout == "flat_album":
        return Path(f"{artist} - {album}", name)
    if layout == "flat":
        return Path(name)
    raise ValueError("未知下载目录层级")


def publish_download(source, output_root, relative, *, tag_backup=None):
    """Publish verified audio and companions with no replacement, even on a late conflict."""
    base = Path(output_root).resolve()
    target = base / relative
    dst = target
    number = 1
    while any(os.path.lexists(p) for p in _output_paths(dst)):
        number += 1
        dst = target.with_name(f"{target.stem} ({number}){target.suffix}")
    result, = execute_rename([_plan_move(_selected_source(source), dst, base, True)], tag_backup=tag_backup)
    if result.status != "moved":
        raise ValueError(result.reason)
    return result.destination


def _visible_dir(path):
    return (not path.name.startswith(".") and path.name != "tag-backups" and not path.is_symlink()
            and not path.is_junction()
            and not (getattr(path.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN))


def plan_legacy_task_folders(output_dir, folder_layout="artist_album"):
    """Snapshot the exact files that a cleanup confirmation will authorize."""
    if folder_layout not in FOLDER_LAYOUT_LABELS:
        raise ValueError("未知下载目录层级")
    base = Path(output_dir).resolve()
    candidates, errors = [], []
    extensions = AUDIO_EXTENSIONS | {".mp4"}
    formats = {}
    for current, dirs, files in os.walk(base, onerror=lambda exc: errors.append(str(exc))):
        folder = Path(current)
        visible = []
        for name in sorted(dirs):
            try:
                if _visible_dir(folder / name):
                    visible.append(name)
            except OSError as exc:
                errors.append(str(exc))
        dirs[:] = visible
        ancestors = folder.relative_to(base).parts
        index = next((i for i, part in enumerate(ancestors) if TASK_FOLDER.fullmatch(part)), None)
        if index is None:
            continue
        task = base.joinpath(*ancestors[:index + 1])
        for name in sorted(files):
            src = folder / name
            if name.startswith(".") or src.suffix.lower() not in extensions or src.is_symlink():
                continue
            try:
                stamp = _stamp(src)
                track = layout_tags(src)
                if index:
                    fmt = ancestors[index - 1]
                elif src.suffix.lower() in (".m4a", ".mp4"):
                    fmt = "ALAC" if track["codec"] == "alac" else "AAC"
                else:
                    fmt = src.suffix[1:].upper()
                formats.setdefault(task.name, set()).add(fmt)
                rel = layout_relative(src, track, folder_layout, legacy_relative=src.relative_to(base))
                candidates.append((task, fmt, src, rel, stamp))
            except (OSError, ValueError, RuntimeError, mutagen.MutagenError) as exc:
                errors.append(f"{src} · {exc}")
    items, roots = [], {}
    for task, fmt, src, rel, stamp in candidates:
        if folder_layout != "legacy_task":
            qualified = Path(fmt) / rel
            # A prior partial cleanup may have removed the sibling format's task folder.
            if len(formats[task.name]) > 1 or any(os.path.lexists(p) for p in _output_paths(base / qualified)):
                rel = qualified
        try:
            items.append(_plan_move(src, base / rel, base, True, source_stamp=stamp))
            wrapper = task.parent
            known_format = wrapper.name.casefold() in FORMAT_FOLDERS or wrapper.name.startswith("custom_")
            roots[src] = wrapper if wrapper.parent == base and known_format else task
        except OSError as exc:
            errors.append(f"{src} · {exc}")
    return _check_batch(items), roots, errors


def apply_legacy_plan(plan):
    items, roots, errors = plan
    summary = dict(moved=0, skipped=0, errors=list(errors))
    emptied = set()
    for item in items:
        if item.status != "ready":
            summary["skipped"] += 1
            continue
        result, = execute_rename([item])
        if result.status == "moved":
            summary["moved"] += 1
            task = roots[item.source]
            emptied.update(p for p in item.source.parents if p.is_relative_to(task))
        elif result.status == "conflict" and _conflict(item):
            summary["skipped"] += 1
        else:
            summary["errors"].append(f"{item.source} · {result.reason}")
    for path in sorted(emptied, key=lambda p: len(p.parts), reverse=True):
        try:
            remove_entry(path, directory=True)
        except OSError as exc:
            if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                summary["errors"].append(f"{path} · {exc}")
    return summary


def flatten_legacy_task_folders(output_dir, folder_layout="artist_album"):
    return apply_legacy_plan(plan_legacy_task_folders(output_dir, folder_layout))


def _move_new(source, dest):
    try:
        _rename_new(source, dest)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
            raise
    stage = dest.with_name(".move-" + uuid.uuid4().hex)
    try:
        before = _stamp(source)
        shutil.copy2(source, stage)
        if file_hash(stage) != file_hash(source) or _stamp(source) != before:
            raise OSError("跨卷复制校验失败，保留原文件")
        _rename_new(stage, dest)
        try:
            remove_entry(source)
        except OSError:
            remove_entry(dest)
            raise
    finally:
        stage.unlink(missing_ok=True)


def execute_rename(plan_items, *, tag_backup=None):
    results = []
    for item in plan_items:
        if item.status == "ready":
            try:
                if reason := _conflict(item):
                    raise ValueError(reason)
                item.destination.parent.mkdir(parents=True, exist_ok=True)
                with ExitStack() as locks:
                    for path in (item.source, item.destination):
                        locks.enter_context(track_lock(path))
                    if reason := _conflict(item):
                        raise ValueError(reason)
                    pairs = [(item.source, item.destination)]
                    if item.sidecar_lrc_src:
                        pairs.append((item.sidecar_lrc_src, item.sidecar_lrc_dst))
                    pairs.extend((src, dst) for src, dst, _ in item._companions or ())
                    moved = []
                    try:
                        for src, dst in pairs:
                            _move_new(src, dst)
                            moved.append((src, dst))
                        if tag_backup:
                            TagWriter.retarget_backup(tag_backup, moved)
                    except (OSError, ValueError) as move_error:
                        try:
                            for src, dst in reversed(moved):
                                _move_new(dst, src)
                        except OSError as rollback_error:
                            reason = f"移动失败（{move_error}）。回滚失败：{rollback_error}"
                            results.append(replace(item, status="partial", reason=reason))
                            continue
                        raise
                    item = replace(item, status="moved", reason="已移动")
            except (OSError, ValueError) as exc:
                item = replace(item, status="conflict", reason=str(exc))
        results.append(item)
    return results


def preview_extract_tags(paths, pattern):
    parsed = _parse(pattern)
    seen, segments = set(), []
    for part in parsed:
        tokens = []
        for literal, key, _, _ in part:
            tokens.append(re.escape(literal))
            if key is not None:
                if key in seen:
                    tokens.append(f"(?P={key})")
                else:
                    body = r"[0-9]+" if key in NUMBER_FIELDS else "[^/]+?"
                    tokens.append(f"(?P<{key}>{body})")
                    seen.add(key)
        segments.append("".join(tokens))
    if not seen:
        raise ValueError("提取模板须至少包含一个标签字段")
    regex = re.compile("/".join(segments))
    result = []
    for path in paths:
        path = Path(path).absolute()
        relative = "/".join((*path.parent.parts, path.stem)[-len(parsed):])
        match = regex.fullmatch(relative)
        fields = {key: value.strip() for key, value in match.groupdict().items()} if match else {}
        result.append((path, fields))
    return result


def apply_extracted_tags(preview, pattern=None, *, writer=None):
    if pattern is not None:
        preview = preview_extract_tags(preview, pattern)
    writer = writer or TagWriter(Settings.load())
    return [apply_batch_edits([path], fields, writer=writer)[0] for path, fields in preview if fields]
