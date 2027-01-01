"""Remove macOS filesystem entries, including decomposed names listed by FSKit."""
import errno
import os
from pathlib import Path
import shutil
import stat
import sys
import unicodedata


def process_exited(pid):
    """Only a confirmed missing process permits reclaiming its files."""
    if type(pid) is not int or not 0 < pid <= 0x7fffffff:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        pass
    return False


def path_spelling_key(path):
    value = os.fspath(path)
    return unicodedata.normalize("NFC", value) if sys.platform == "darwin" else value


def same_path_spelling(left, right):
    """Accept a different spelling only for an unambiguous, existing directory entry."""
    left, right = Path(left), Path(right)
    if left == right:
        return True
    if sys.platform != "darwin" or path_spelling_key(left) != path_spelling_key(right):
        return False
    try:
        for index, (a, b) in enumerate(zip(left.parts, right.parts)):
            if a == b:
                continue
            parent = Path(*left.parts[:index])
            original, alternative = (p.lstat() for p in (parent / a, parent / b))
            if (not original.st_ino or stat.S_ISLNK(original.st_mode)
                    or not os.path.samestat(original, alternative)):
                return False
            if sum(path_spelling_key(name) == path_spelling_key(a) for name in os.listdir(parent)) != 1:
                return False
        original, alternative = left.lstat(), right.lstat()
        return (bool(original.st_ino) and not stat.S_ISLNK(original.st_mode)
                and os.path.samestat(original, alternative))
    except OSError:
        return False


def remove_entry(path, *, directory=False, dir_fd=None, expected=None):
    operation = os.rmdir if directory else os.unlink
    options = {} if dir_fd is None else {"dir_fd": dir_fd}
    try:
        operation(path, **options)
    except FileNotFoundError:
        if sys.platform != "darwin":
            raise
        path = Path(path)
        # On FSKit exFAT, stat can find the listed name but unlink requires the
        # spelling used at creation. Never redirect to a different directory entry.
        alternate = unicodedata.normalize("NFC", path.name)
        if alternate == path.name:
            alternate = unicodedata.normalize("NFD", path.name)
        if alternate == path.name:
            raise
        candidate = path.with_name(alternate)
        original = os.stat(path, follow_symlinks=False, **options)
        alternative = os.stat(candidate, follow_symlinks=False, **options)
        if (not original.st_ino or not os.path.samestat(original, alternative)
                or (expected is not None and not os.path.samestat(original, expected))):
            raise OSError(errno.ESTALE, "另一拼写对应不同的文件，已保留", candidate)
        entries = os.listdir(dir_fd if dir_fd is not None else path.parent)
        composed = unicodedata.normalize("NFC", path.name)
        matching = [name for name in entries if unicodedata.normalize("NFC", name) == composed]
        if len(matching) != 1:
            raise OSError(errno.ESTALE, "同一目录中存在不明确的文件名，已保留", path)
        operation(candidate, **options)


def _raise_walk_error(error):
    raise error


def remove_private_tree(path):
    """Remove a private work directory without following directory symlinks."""
    if sys.platform != "darwin":
        return shutil.rmtree(path)
    path = Path(path)
    parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        initial = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
        if not stat.S_ISDIR(initial.st_mode):
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), path)
        for _, dirs, files, fd in os.fwalk(path.name, topdown=False, onerror=_raise_walk_error,
                                            follow_symlinks=False, dir_fd=parent_fd):
            for name in files + dirs:
                try:
                    entry = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    # Removing a file can also remove its AppleDouble companion.
                    continue
                remove_entry(name, directory=stat.S_ISDIR(entry.st_mode), dir_fd=fd, expected=entry)
        current = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
        if not os.path.samestat(initial, current):
            raise OSError(errno.ESTALE, "暂存目录已被替换", path)
        remove_entry(path.name, directory=True, dir_fd=parent_fd)
    finally:
        os.close(parent_fd)
