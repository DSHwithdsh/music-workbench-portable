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

from mac_files import path_spelling_key, remove_entry, process_exited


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


def _plain(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise ValueError("symbolic link")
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
    return path_spelling_key(os.path.abspath(path)).casefold()


def _within(path, protected):
    return any(_key(p) in protected for p in (path, *path.parents))


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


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


def _appledouble(path):
    """FSKit removes the companion with its primary. Never unlink it separately."""
    if not path.name.startswith("._") or len(path.name) <= 2:
        return False
    try:
        info = _plain(path)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        _plain(path.with_name(path.name[2:]))
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            return (os.path.samestat(info, os.fstat(fd))
                    and os.read(fd, 8) == bytes.fromhex("0005160700020000"))
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return False


def _children(folder):
    try:
        if stat.S_ISDIR(_checked(folder).st_mode):
            return [p for p in folder.iterdir() if not _appledouble(p)]
    except (OSError, ValueError):
        pass
    return []


def _reserved(path):
    name = path.name.casefold().rstrip(". ")
    return name in RESERVED or name.startswith(("._", ".mw-previous-", ".mwb-", "mw-upgrade-", "mw-preview-"))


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
                if _appledouble(path):
                    continue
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
                elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                    unit.files.append((path, info))
                else:
                    unit.protected = True
        except (OSError, ValueError):
            unit.protected = True


def _finished(unit):
    # A status alone cannot authorize removal of an entire user-edited folder.
    data = _json(unit.marker)
    if (not isinstance(data, dict) or data.get("status") not in ("committed", "rolled_back")
            or not isinstance(data.get("originals"), dict) or len(unit.dirs) != 1):
        return False
    expected = {_key(unit.marker)}
    for original in data["originals"].values():
        if not isinstance(original, dict) or "backup" not in original:
            return False
        saved = original["backup"]
        if saved is None and original.get("sha256") is None:
            continue
        if (not isinstance(saved, str) or not Path(saved).is_absolute()
                or _key(Path(saved).parent) != _key(unit.path)
                or not re.fullmatch(r"[0-9]{3,}-.*", Path(saved).name, re.S)
                or _key(saved) in expected):
            return False
        expected.add(_key(saved))
    return len(expected) == len(unit.files) and expected == {_key(p) for p, _ in unit.files}


def _inactive(unit):
    for path, _ in unit.files:
        name = path.name.casefold()
        if name.endswith((".lock", ".tag-lock")) or name in (".active", "active", "lock"):
            return False
        if name.endswith(".pid") or name == "pid":
            try:
                if not process_exited(int(_read(path))):
                    return False
            except (OSError, ValueError):
                return False
    return True


def _download_finished(report, folder):
    # The download pipeline preserves failed/cancelled tasks for manual
    # recovery. A dead process or an old directory alone is not completion.
    data = _json(report)
    if (not isinstance(data, dict) or data.get("id") != folder.name or data.get("stopped") is not False
            or data.get("fatal") != "" or not isinstance(data.get("downloads"), list) or not data["downloads"]):
        return False
    completed = set()
    for record in data["downloads"]:
        if (not isinstance(record, dict) or record.get("status") not in ("完成", "已跳过")
                or not isinstance(record.get("folder"), str)):
            return False
        dest = Path(record["folder"])
        if dest.name != "download" or _key(dest.parent.parent) != _key(folder):
            return False
        completed.add(dest.parent.name)
    return all(p.name in completed or p.name == ".mw-owner.pid" for p in _children(folder))


def _temporary(folder, excluded, now, *, report=None, allow_recent_dead=False):
    unit = _Unit("caches", folder, 0)
    _walk(folder, excluded, unit)
    unit.mtime = max((i.st_mtime for _, i in unit.files + unit.dirs), default=now)
    recent = now - unit.mtime <= DAY
    if unit.protected or (recent and not allow_recent_dead) or not _inactive(unit):
        unit.protected = True
    elif report is not None:
        # _inactive verified every PID. Only our own marker can shorten
        # the grace period, and it cannot substitute for a success report.
        owned = any(p == folder / ".mw-owner.pid" for p, _ in unit.files)
        unit.protected = (recent and not owned) or not _download_finished(report, folder)
    else:
        # Old Mac players used an eight-character random suffix without a PID.
        owner = re.fullmatch(r"mw-preview-(?:(\d+)-)?[a-z0-9_]{8}", folder.name)
        if not owner or len(unit.dirs) != 1 or any(p.name != "preview.wav" for p, _ in unit.files):
            unit.protected = True
        elif owner[1] is None:
            unit.protected = recent
        else:
            unit.protected = not process_exited(int(owner[1]))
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
            if not _finished(unit):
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
            protected = (path.suffix.casefold() in {".mp3", ".wav", ".wv", ".flac", ".aac", ".m4a", ".mp4",
                                                    ".alac", ".ogg", ".opus", ".aiff", ".cue", ".lrc", ".ttml",
                                                    ".db", ".sqlite", ".sqlite3", ".pid", ".lock", ".tag-lock"}
                         or (kind == "logs" and not re.search(
                             r"\.(log|json|jsonl|txt|csv)(\.\d+)?$", path.name, re.I)))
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
                report = root / "logs" / (folder.name + ".json")
                units.append(_temporary(folder, excluded, now, report=report, allow_recent_dead=allow_recent_dead))

    # /var/folders and /tmp are aliases on macOS. Never chase a user link in
    # the actual preview directory or a custom TMPDIR.
    temp = Path(tempfile.gettempdir()).absolute()
    if temp.parts[1:2] in (("var",), ("tmp",)):
        temp = Path("/private").joinpath(*temp.parts[1:])
    forbidden.update(excluded)
    forbidden.add(_key(root / "Music"))
    for parent in {temp, root}:
        if not _rollback(parent) and not _within(parent, forbidden):
            for folder in _children(parent):
                if (re.fullmatch(r"mw-preview-(?:[0-9]{1,10}-)?[a-z0-9_]{8}", folder.name)
                        and _key(folder) not in excluded and not root.is_relative_to(folder)):
                    units.append(_temporary(folder, excluded, now, allow_recent_dead=allow_recent_dead))
    # Only UpdateHelper may dispose of a Mac upgrade or rollback bundle.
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
                remove_entry(folder, directory=True, expected=old)  # Only if still empty.


def _remove(unit, stats):
    try:
        if unit.kind == "tag_backups" and not _finished(unit):
            return False
        for path, old in unit.dirs + (unit.files if unit.dirs else []):
            if _identity(_checked(path)) != _identity(old):
                return False
        # Preserve the manifest on failure. Never unlink a newly arrived file.
        for path, old in sorted(unit.files, key=lambda pair: pair[0] == unit.marker):
            if _identity(_checked(path)) != _identity(old):
                return False
            fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                entry = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
                if _identity(entry) != _identity(old) or not os.path.samestat(os.fstat(fd), _checked(path.parent)):
                    return False
                remove_entry(path.name, dir_fd=fd, expected=old)
            finally:
                os.close(fd)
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
