"""Offline storage maintenance. Only remove individually inventoried regular files."""
from collections import OrderedDict
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time


MB = 1024 ** 2
DAY = 86400
LIMITS = (128, 256, 512, 1024)
TASK = re.compile(r"\d{8}-\d{6}-[a-f0-9]{6}")
CATEGORIES = ("caches", "logs", "tag_backups")
RESERVED = {"music", "output", "transcode_output", "settings.json", "config.yaml",
            "service.json", "account-cred.json", "distro", "tag-backups", ".staging"}
_LOCK = threading.RLock()


class ImageCache(OrderedDict):
    """A UI-thread LRU. None entries for queued thumbnails share the same bound."""
    def __init__(self, max_entries=256):
        super().__init__()
        self.max_entries = max(1, int(max_entries))

    def __getitem__(self, key):
        value = super().__getitem__(key)
        self.move_to_end(key)
        return value

    def get(self, key, default=None):
        return self[key] if key in self else default

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.move_to_end(key)
        if len(self) > self.max_entries:
            self.popitem(last=False)


@contextmanager
def download_owner(folder):
    marker = folder / ".mw-owner.pid"
    with marker.open("x", encoding="ascii") as stream:
        stream.write(str(os.getpid()))
    try:
        yield
    finally:
        with suppress(OSError):
            marker.unlink()


def _exited(pid):
    """Only a confirmed missing process permits cleanup. Never signal on Windows."""
    if type(pid) is not int or not 0 < pid <= 0xffffffff:
        return False
    if os.name == "nt":
        import _winapi
        try:
            handle = _winapi.OpenProcess(0x100000, False, pid)
        except OSError as exc:
            return exc.winerror == 87
        try:
            return _winapi.WaitForSingleObject(handle, 0) == 0
        finally:
            _winapi.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except (OSError, OverflowError):
        pass
    return False


def _plain(path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("link or reparse point")
    return info


def _checked(path):
    # Check ancestors as well, including service-runtime and custom output paths.
    for parent in reversed(path.parents):
        if not stat.S_ISDIR(_plain(parent).st_mode):
            raise ValueError("invalid parent")
    return _plain(path)


def _read(path):
    info = _checked(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > 16 * MB:
        raise ValueError("invalid metadata")
    return path.read_text(encoding="utf-8-sig")


def _json(path):
    try:
        return json.loads(_read(path))
    except (OSError, ValueError, RecursionError):
        return None


def _key(path):
    return os.path.abspath(path).casefold()


def _within(path, protected):
    return any(_key(p) in protected for p in (path, *path.parents))


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@dataclass
class _Unit:
    """A single cache/log file or an indivisible transaction/temporary directory."""
    kind: str
    path: Path
    mtime: float
    files: list = field(default_factory=list)
    dirs: list = field(default_factory=list)
    protected: bool = False
    marker: Path | None = None

    @property
    def size(self):
        return sum(info.st_size for _, info in self.files)


def _children(folder):
    try:
        if stat.S_ISDIR(_checked(folder).st_mode):
            return list(folder.iterdir())
    except (OSError, ValueError):
        pass
    return []


def _reserved(path):
    name = path.name.casefold().rstrip(". ")
    return name in RESERVED or name.startswith((".mw-previous-", "mw-upgrade-", "mw-preview-"))


def _walk(folder, excluded, unit):
    """Never recurse through untrusted entries or delete an unscanned subtree."""
    pending = [folder]
    while pending:
        current = pending.pop()
        try:
            info = _checked(current)
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError
            unit.dirs.append((current, info))
            for path in current.iterdir():
                if _reserved(path) or _key(path) in excluded:
                    unit.protected = True
                    continue
                try:
                    info = _plain(path)
                except (OSError, ValueError):
                    unit.protected = True
                    continue
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    unit.files.append((path, info))
                else:
                    unit.protected = True
        except (OSError, ValueError):
            unit.protected = True


def _finished(folder):
    data = _json(folder / "manifest.json")
    return isinstance(data, dict) and data.get("status") in ("committed", "rolled_back")


def _inactive(unit):
    for path, _ in unit.files:
        name = path.name.casefold()
        if name.endswith(".lock") or name in (".active", "active", "lock"):
            return False
        if name.endswith(".pid") or name == "pid":
            try:
                if not _exited(int(_read(path))):
                    return False
            except (OSError, ValueError):
                return False
    return True


def _has_dead_pid_file(unit):
    """True only when an explicit .pid/pid marker names a provably exited process."""
    found = False
    for path, _ in unit.files:
        name = path.name.casefold()
        if name.endswith(".pid") or name == "pid":
            try:
                if not _exited(int(_read(path))):
                    return False
                found = True
            except (OSError, ValueError):
                return False
    return found


def _registered(unit, record):
    folder = unit.path
    marker = folder / ".mw-stage.json"
    if (type(record.get("recovery")) is not bool
            or not isinstance(record.get("token"), str)
            or not re.fullmatch("[a-f0-9]{32}", record["token"])
            or _json(marker) != record or not _exited(record.get("pid"))):
        return False
    # Match the updater's layout. Refuse unlisted files, including user additions.
    stage = folder / "MusicWorkbench"
    allowed = {"MusicWorkbench.exe"}
    if not record["recovery"]:
        try:
            allowed = {"MANIFEST.sha256"}
            for line in _read(stage / "MANIFEST.sha256").splitlines():
                digest, name = line.split("  ", 1)
                if not re.fullmatch("[a-f0-9]{64}", digest):
                    return False
                allowed.add(name)
            if not {"MusicWorkbench.exe", "BUILD-INFO.json"} <= allowed:
                return False
        except (OSError, ValueError):
            return False
    if any(p != folder and not p.is_relative_to(stage) for p, _ in unit.dirs):
        return False
    for path, _ in unit.files:
        if path == marker:
            continue
        if not path.is_relative_to(stage):
            return False
        name = path.relative_to(stage).as_posix()
        if name not in allowed and not (record["recovery"] and name.startswith("_internal/")):
            return False
    unit.marker = marker
    return True


def _temporary(folder, excluded, now, *, record=None, preview=False, allow_recent_dead=False):
    unit = _Unit("caches", folder, 0)
    _walk(folder, excluded, unit)
    unit.mtime = max((i.st_mtime for _, i in unit.files + unit.dirs), default=now)
    if unit.protected or not _inactive(unit):
        unit.protected = True
        return unit
    recent = now - unit.mtime <= DAY
    if record is not None:
        if (recent and not allow_recent_dead) or not _registered(unit, record):
            unit.protected = True
    elif preview:
        owner = re.fullmatch(r"mw-preview-(\d+)-[a-z0-9_]{8}", folder.name)
        if owner:
            if (recent and not allow_recent_dead) or not _exited(int(owner[1])):
                unit.protected = True
        elif recent:
            unit.protected = True
    elif recent and not (allow_recent_dead and _has_dead_pid_file(unit)):
        unit.protected = True
    return unit


def _backups(base, excluded, dirs):
    for folder in _children(base):
        if _reserved(folder) or _key(folder) in excluded:
            continue
        # TagWriter groups per-track transactions under a timestamped task ID.
        children = _children(folder) if TASK.fullmatch(folder.name) else []
        if children and all(re.fullmatch(r"[a-f0-9]{12}-.*", p.name, re.S) for p in children):
            try:
                dirs.append((folder, _checked(folder)))
            except (ValueError, OSError):
                continue
            transactions = children
        else:
            transactions = [folder]
        for path in transactions:
            if _key(path) in excluded:
                continue
            unit = _Unit("tag_backups", path, 0, marker=path / "manifest.json")
            _walk(path, excluded, unit)
            unit.mtime = max((i.st_mtime for _, i in unit.files), default=0)
            if (not _finished(path) or any(p.name.casefold() == "manifest.json" and p != unit.marker
                                           for p, _ in unit.files)):
                unit.protected = True
            yield unit


def _rollback(folder):
    return any(p.name.casefold().startswith(".mw-previous-") for p in (folder, *folder.parents))


def _inventory(root, output_dir, transcode_output, now, *, allow_recent_dead=False):
    root = Path(root).absolute()
    output = root / (output_dir or "Music")
    excluded = {_key(output)}
    if transcode_output:
        excluded.add(_key(root / transcode_output))
    units, dirs, task_dirs = [], [], []
    # Never enter a rollback tree even if it is supplied as the application root.
    if _rollback(root):
        return units, dirs, task_dirs
    for name in (".cache", "cache", "thumb-cache", "service-runtime/cache", "logs"):
        base = root / name
        if _within(base, excluded):
            continue
        kind = "logs" if name == "logs" else "caches"
        tree = _Unit(kind, base, 0)
        _walk(base, excluded, tree)
        dirs.extend(tree.dirs[1:])
        if tree.protected and tree.dirs:
            units.append(_Unit(kind, base, 0, protected=True))
        for path, info in tree.files:
            protected = kind == "logs" and not re.search(
                r"\.(log|json|jsonl|txt|csv)(\.\d+)?$", path.name, re.I)
            units.append(_Unit(kind, path, info.st_mtime, [(path, info)], protected=protected))

    backups = root / "tag-backups"
    if not _within(backups, excluded):
        units.extend(_backups(backups, excluded, task_dirs))

    staging = output / ".staging"
    # Only the app's own task IDs are eligible inside a music library.
    forbidden = excluded - {_key(output)}
    forbidden.update(_key(root / p) for p in ("tag-backups", "service-runtime/distro"))
    if not _rollback(output) and not _within(staging, forbidden):
        for folder in _children(staging):
            if TASK.fullmatch(folder.name) and _key(folder) not in excluded:
                units.append(_temporary(folder, excluded, now, allow_recent_dead=allow_recent_dead))

    temp = Path(tempfile.gettempdir()).absolute()
    forbidden.update(excluded)
    forbidden.add(_key(root / "Music"))
    for parent in {temp, root}:
        if not _rollback(parent) and not _within(parent, forbidden):
            for folder in _children(parent):
                if (re.fullmatch(r"mw-preview-[\w-]+", folder.name)
                        and _key(folder) not in excluded and not root.is_relative_to(folder)):
                    units.append(_temporary(folder, excluded, now, preview=True,
                                            allow_recent_dead=allow_recent_dead))
    if _rollback(temp) or _within(temp, forbidden):
        return units, dirs, task_dirs
    records = _json(temp / "MusicWorkbench/updater-stages.json")
    if isinstance(records, list):
        seen = set()
        for record in records:
            if not isinstance(record, dict) or not isinstance(record.get("path"), str):
                continue
            folder = Path(record["path"])
            if (folder.parent == temp and re.fullmatch(r"mw-upgrade-[a-z0-9_]{8}", folder.name)
                    and not _within(folder, excluded) and not root.is_relative_to(folder)
                    and folder not in seen and _children(folder)):
                seen.add(folder)
                units.append(_temporary(folder, excluded, now, record=record,
                                        allow_recent_dead=allow_recent_dead))
    return units, dirs, task_dirs


def _summary(units):
    categories = {key: dict(bytes=0, files=0, protected=0) for key in CATEGORIES}
    for unit in units:
        stats = categories[unit.kind]
        stats["bytes"] += unit.size
        stats["files"] += len(unit.files)
        stats["protected"] += int(unit.protected)
    return dict(by_category=categories, total_bytes=sum(s["bytes"] for s in categories.values()))


def inspect_caches(root, *, output_dir=None, transcode_output=None):
    """Count regular files including protected transactions, excluding linked targets."""
    with _LOCK:
        units, _, _ = _inventory(root, output_dir, transcode_output, time.time())
        return _summary(units)


def _remove_dirs(dirs):
    for folder, old in reversed(dirs):
        with suppress(OSError, ValueError):
            info = _checked(folder)
            if (info.st_dev, info.st_ino) == (old.st_dev, old.st_ino):
                folder.rmdir()  # Fails safely if anything new arrived.


def _remove(unit, stats):
    try:
        if unit.kind == "tag_backups" and not _finished(unit.path):
            return False
        for path, old in unit.dirs + (unit.files if unit.dirs else []):
            if _identity(_checked(path)) != _identity(old):
                return False
        # Preserve the manifest on failure. Never unlink a newly arrived file.
        for path, old in sorted(unit.files, key=lambda pair: pair[0] == unit.marker):
            if _identity(_checked(path)) != _identity(old):
                return False
            path.unlink()
            stats["removed_files"] += 1
            stats["freed_bytes"] += old.st_size
        _remove_dirs(unit.dirs)
        return True
    except (OSError, ValueError):
        return False


def prune_caches(root, *, output_dir=None, include_backups=False, cache_max_mb=256,
                 log_max_mb=64, tag_backup_max_mb=512, max_age_days=30,
                 force_clear_caches=False, now=None, transcode_output=None, backups_only=False):
    """Evict oldest eligible entries. Protected bytes never displace safe recent files."""
    now = time.time() if now is None else now
    caps = dict(caches=cache_max_mb, logs=log_max_mb, tag_backups=tag_backup_max_mb)
    if any(type(n) is not int or n < 0 for n in (*caps.values(), max_age_days)):
        raise ValueError("Invalid storage limit")
    with _LOCK:
        units, dirs, task_dirs = _inventory(root, output_dir, transcode_output, now,
                                            allow_recent_dead=force_clear_caches)
        result = _summary(units)["by_category"]
        for kind, stats in result.items():
            stats.update(freed_bytes=0, removed_files=0, skipped_protected=stats["protected"],
                         remaining_bytes=stats["bytes"])
            if (kind == "tag_backups" and not include_backups) or (backups_only and kind != "tag_backups"):
                continue
            eligible = sorted((u for u in units if u.kind == kind and not u.protected),
                              key=lambda u: (u.mtime, str(u.path)))
            size = sum(u.size for u in eligible)
            for unit in eligible:
                if (not (force_clear_caches and kind == "caches") and
                        now - unit.mtime <= max_age_days * DAY and size <= caps[kind] * MB):
                    break
                before = stats["freed_bytes"]
                if not _remove(unit, stats):
                    stats["skipped_protected"] += 1
                size -= stats["freed_bytes"] - before
            stats["remaining_bytes"] -= stats["freed_bytes"]
        if not backups_only:
            _remove_dirs(dirs)
        if include_backups:
            _remove_dirs(task_dirs)
        totals = {k: sum(s[k] for s in result.values())
                  for k in ("freed_bytes", "removed_files", "skipped_protected", "remaining_bytes")}
        return dict(totals, by_category=result)


def options(settings):
    return dict(output_dir=settings.output, transcode_output=settings.transcode_output,
                cache_max_mb=settings.cache_max_mb, log_max_mb=settings.log_max_mb,
                tag_backup_max_mb=settings.tag_backup_max_mb, max_age_days=settings.cache_max_age_days)


def auto_prune_caches(root, settings):
    """Schedule one best-effort pass. Keep backup deletion an explicit user choice."""
    def run():
        try:
            prune_caches(root, **options(settings))
        except Exception:
            # Startup maintenance must never interrupt application startup.
            return

    try:
        worker = threading.Thread(target=run, name="cache-prune", daemon=True)
        worker.start()
    except RuntimeError:
        return None
    return worker
