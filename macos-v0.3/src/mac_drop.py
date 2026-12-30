"""Finder file selections are inputs only, never commands to start work."""
from pathlib import Path


def selection(names, extensions):
    paths = list(dict.fromkeys(Path(name) for name in names))
    if any(not p.is_absolute() or p.is_symlink() or p.name.startswith("._") for p in paths):
        raise ValueError("请拖入原始音频或文件夹，不支持链接和资源文件。")
    if len(paths) == 1 and paths[0].is_dir():
        return "folder", paths
    if not paths or any(p.suffix.lower() not in extensions or not p.is_file() for p in paths):
        raise ValueError("请拖入支持的音频文件，或单独拖入一个文件夹。")
    return "files", paths
