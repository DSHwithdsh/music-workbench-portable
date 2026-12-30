"""Hosted Mac only. Verify replacement and rollback with isolated synthetic bundles."""
from pathlib import Path
import subprocess
import os
import plistlib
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
            fixture_bundle(bundle, 1 if bundle == app else 2)
            (bundle / exe).write_text("#!/bin/sh\n" + script + "\n")
            (bundle / exe).chmod(0o755)
        original = (app / exe).read_bytes()
        replacement = (new / exe).read_bytes()
        parent = subprocess.Popen(["/usr/bin/true"])
        parent.wait()
        ret = subprocess.run([sys.argv[1],app,stage,root,str(parent.pid)], input=b"Y",
                             env=dict(os.environ,MUSIC_WORKBENCH_ROOT=temp),timeout=35)
        assert ret.returncode == (12 if fail else 0), ret
        assert not list(root.glob(".mwb-update-*.pending"))
        assert (app / exe).read_bytes() == (original if fail else replacement)
        assert (root / "settings.json").read_text() == "fixture"
        if fail:
            for _ in range(50):
                if marker.exists():
                    break
                time.sleep(.1)
            assert marker.exists()
        print("rollback" if fail else "install", folder, "passed", flush=True)


def fixture_bundle(path, generation):
    mac = path / "Contents/MacOS"
    mac.mkdir(parents=True)
    for relative in ["Info.plist", "Resources/WorkbenchRuntime.dmg", "MacOS/UpdateHelper", "_CodeSignature/CodeResources"]:
        file = path / "Contents" / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(str(generation))
    exe = mac / "MusicWorkbench"
    exe.write_text('#!/bin/sh\ntouch "$MUSIC_WORKBENCH_ROOT/.ready-$MUSIC_WORKBENCH_RESTART_TOKEN"\nsleep 1\n')
    exe.chmod(0o755)


def retention(folder):
    with sandbox(folder) as temp:
        root = Path(temp)
        app = root / "工作 台.app"
        fixture_bundle(app, 1)
        before = root / ".mwb-update-other"
        before.mkdir()
        foreign = before / "unrelated.txt"
        foreign.write_text("keep")
        def advance(version):
            stage = root / f".mwb-update-{version}"
            fixture_bundle(stage / "MusicWorkbench.app", version)
            parent = subprocess.Popen(["/usr/bin/true"])
            parent.wait()
            args = [sys.argv[1], app, stage, root, str(parent.pid)]
            env = dict(os.environ,MUSIC_WORKBENCH_ROOT=temp)
            if version == 2:
                first = subprocess.Popen(args, stdin=subprocess.PIPE, env=env)
                try:
                    for _ in range(100):
                        if list(root.glob(".mwb-update-*.lock")):
                            break
                        time.sleep(.03)
                    time.sleep(.15)
                    other = subprocess.run(args, input=b"Y", env=env, timeout=10)
                    assert other.returncode == 13 and first.poll() is None, other
                finally:
                    first.communicate(b"Y", timeout=25)
                assert first.returncode == 0
            else:
                subprocess.run(args,input=b"Y",env=env,check=True,timeout=25)
            assert (app/"Contents/Info.plist").read_text() == str(version)
            receipt, = root.glob(".mwb-update-*.plist")
            record = plistlib.loads(receipt.read_bytes())
            previous = root / record["stage"] / record["name"]
            assert previous.parent == stage, (record["stage"], stage)
            assert (previous/"Contents/Info.plist").read_text() == str(version-1)
            assert foreign.read_text() == "keep"
            return previous
        one = advance(2)
        two = advance(3)
        assert not one.parent.exists()
        extra = two/"Contents/Resources/user.txt"
        extra.write_text("never delete")
        three = advance(4)
        assert extra.read_text()=="never delete"
        (three/"Contents/Info.plist").write_text("modified")
        four = advance(5)
        assert (three/"Contents/Info.plist").read_text()=="modified"
        if Path(folder).stat().st_dev == Path(os.environ["RUNNER_TEMP"]).stat().st_dev:
            other = four/"Contents/Resources/WorkbenchRuntime.dmg"
            other.unlink()
            other.symlink_to(foreign)
            advance(6)
            assert other.is_symlink() and foreign.read_text()=="keep"
        print("Unique backups, lock, verified pruning and foreign content protection passed",folder,flush=True)


if __name__ == "__main__":
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    for volume in sys.argv[2:]:
        for fail in (False, True):
            exercise(volume, fail)
        retention(volume)
