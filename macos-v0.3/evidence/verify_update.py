"""Hosted Mac only. Verify replacement and rollback with isolated synthetic bundles."""
from pathlib import Path
import subprocess
import os
import sys
import tempfile
import time
from mac_files import remove_private_tree
from contextlib import contextmanager


@contextmanager
def sandbox(folder):
    path = tempfile.mkdtemp(dir=folder, prefix="更新 & # ")
    try:
        yield path
    finally:
        remove_private_tree(path)


def exercise(folder, fail):
    with sandbox(folder) as temp:
        root = Path(temp)
        stage = root / ".mwb-update-test"
        app = root / "工作 台.app"
        new = stage / "MusicWorkbench.app"
        exe = Path("Contents/MacOS/MusicWorkbench")
        marker = root / "old-started"
        (root / "settings.json").write_text("fixture")
        for bundle, script in ((app, 'touch "$MUSIC_WORKBENCH_ROOT/old-started"'),
                               (new, 'exit 1' if fail else
                                'touch "$MUSIC_WORKBENCH_ROOT/.ready-$MUSIC_WORKBENCH_RESTART_TOKEN"\nsleep 1')):
            (bundle / exe).parent.mkdir(parents=True)
            (bundle / exe).write_text("#!/bin/sh\n" + script + "\n")
            (bundle / exe).chmod(0o755)
        original = (app / exe).read_bytes()
        replacement = (new / exe).read_bytes()
        parent = subprocess.Popen(["/usr/bin/true"])
        parent.wait()
        ret = subprocess.run([sys.argv[1],app,stage,root,str(parent.pid)], input=b"Y",
                             env=dict(os.environ,MUSIC_WORKBENCH_ROOT=temp),timeout=35)
        assert ret.returncode == (12 if fail else 0), ret
        assert (app / exe).read_bytes() == (original if fail else replacement)
        assert (root / "settings.json").read_text() == "fixture"
        if fail:
            for _ in range(50):
                if marker.exists():
                    break
                time.sleep(.1)
            assert marker.exists()
        print("rollback" if fail else "install", folder, "passed", flush=True)


if __name__ == "__main__":
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    for volume in sys.argv[2:]:
        for fail in (False, True):
            exercise(volume, fail)
