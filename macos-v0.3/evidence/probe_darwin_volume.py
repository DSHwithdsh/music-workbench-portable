"""Use only a fresh, private test directory on each supplied macOS CI volume."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unicodedata


def probe(volume):
    root = Path(tempfile.mkdtemp(dir=volume, prefix="cue-fs-"))
    rows = []
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_nlink)
    for sync in (False, True):
        path = root / f"write-{sync}.tmp"
        with path.open("xb", buffering=0) as stream:
            def record():
                return {"descriptor": identity(os.fstat(stream.fileno())), "path": identity(path.lstat())}
            row = {"name": path.name, "created": record()}
            stream.write(b"partial")
            row["written"] = record()
            if sync:
                os.fsync(stream.fileno())
                row["synced"] = record()
        row["closed"] = identity(path.lstat())
        rows.append(row)
        path.unlink()
    for form in ("NFC", "NFD"):
        for kind in ("file", "dir"):
            for method in ("absolute", "dir_fd"):
                parent = root / (form + kind + method)
                parent.mkdir()
                created = unicodedata.normalize(form, "Café.cue")
                item = parent / created
                item.touch() if kind == "file" else item.mkdir()
                listed, = os.listdir(parent)
                row = {"created": os.fsencode(created).hex(), "listed": os.fsencode(listed).hex(),
                       "form": form, "kind": kind, "method": method}
                rows.append(row)
                delete = os.unlink if kind == "file" else os.rmdir
                fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    row["lstat_same"] = os.path.samestat(os.lstat(item), os.stat(listed, dir_fd=fd, follow_symlinks=False))
                    try:
                        if method == "dir_fd":
                            delete(listed, dir_fd=fd)
                        else:
                            delete(parent / listed)
                    except OSError as error:
                        row["listed_errno"] = error.errno
                        delete(item)
                        row["created_spelling_removed"] = True
                    else:
                        row["listed_errno"] = 0
                finally:
                    os.close(fd)
                parent.rmdir()
    tree = root / "tree"
    tree.mkdir()
    item = tree / "Café.cue"
    item.touch()
    try:
        shutil.rmtree(tree)
    except OSError as error:
        rows.append({"rmtree_errno": error.errno, "remaining": [os.fsencode(s).hex() for s in os.listdir(tree)]})
        item.unlink()
        tree.rmdir()
    else:
        rows.append({"rmtree_errno": 0})
    root.rmdir()
    return rows


for volume in sys.argv[1:]:
    print(json.dumps({"volume": volume, "cases": probe(volume)}), flush=True)
