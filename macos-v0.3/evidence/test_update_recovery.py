"""Exercise the native helper on disposable shell fixtures, never real applications."""
import fcntl
import hashlib
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unicodedata


def bundle(app, generation, fail=False):
    for name in ("Info.plist", "MacOS/UpdateHelper", "Resources/WorkbenchRuntime.dmg", "_CodeSignature/CodeResources"):
        file = app / "Contents" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(str(generation))
    script = app / "Contents/MacOS/MusicWorkbench"
    if generation == 1:
        action = 'touch "$MUSIC_WORKBENCH_ROOT/old-started"'
    elif fail:
        action = "exit 1"
    else:
        action = 'touch "$MUSIC_WORKBENCH_ROOT/.ready-$MUSIC_WORKBENCH_RESTART_TOKEN"\nsleep 0.4'
    script.write_text("#!/bin/sh\n" + action + "\n")
    script.chmod(0o755)


def exercise(helper, volume, phase, two_moves):
    with tempfile.TemporaryDirectory(prefix="恢复 & # ", dir=volume) as folder, \
            tempfile.TemporaryDirectory(prefix="mw-recovery-state-") as data:
        root, state = Path(folder).resolve(), Path(data).resolve()
        app = root / "工作台 #.app"
        stage = root / ".mwb-update-first"
        new = stage / "MusicWorkbench.app"
        bundle(app, 1)
        bundle(new, 2, fail=phase in {"rollback-gap", "restored"})
        config = state / "settings.json"
        config.write_text('{"keep":1}')
        parent = subprocess.Popen(["/usr/bin/true"])
        parent.wait()
        env = {"PATH": "/usr/bin:/bin", "MUSIC_WORKBENCH_ROOT": str(state)}
        if two_moves:
            env["MW_TWO_MOVES"] = "1"

        def run(*args, stop=None, code=0):
            options = dict(env, MW_STOP_AT=stop) if stop else env
            result = subprocess.run([helper, *args], input=b"Y", env=options, capture_output=True, timeout=20)
            assert result.returncode == code, (phase, two_moves, code, result)
            return result.stdout.decode().strip()

        install = [app, stage, state, str(parent.pid)]
        recover = ["--recover", app, state]
        run("--check", app, stage)
        run("--target", app, state, code=1)
        run(*install, stop=phase, code=77)
        pending, = state.glob(".mwb-update-*.pending")
        expected_key = hashlib.sha256(unicodedata.normalize("NFC", str(app)).lower().encode()).hexdigest()
        assert pending.name == f".mwb-update-{expected_key}.pending"
        saved = pending.read_bytes()
        wrapper = plistlib.loads(saved)
        record = plistlib.loads(wrapper["body"])
        assert hashlib.sha256(wrapper["body"]).hexdigest() == wrapper["sha256"]
        assert set(record) == {"app", "stage", "schema", "token", "before", "after"}
        assert len(record["before"]) == len(record["after"]) == 5
        assert run("--target", app, state) == str(app)
        if phase.endswith("-gap"):
            assert not app.exists()
            assert run("--target", new, state) == str(app)
        with pending.with_suffix(".lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(*recover, code=13)
        # Leaving the dialog or trying another installation must preserve both copies.
        run(*install, code=14)
        assert pending.read_bytes() == saved
        if phase == "installed":
            backup = stage / "previous.app"
            if not backup.exists():
                backup = new
            assert not two_moves or backup.name == "previous.app"
            foreign = root / "private.txt"
            foreign.write_text("never replace")
            for path in (app, backup):
                part = path / "Contents/Info.plist"
                original = part.read_bytes()
                part.write_text("changed")
                run(*recover, code=14)
                assert part.read_text() == "changed"
                part.write_bytes(original)
                unknown = path / "Contents/Resources/extra.txt"
                unknown.write_text("keep")
                run(*recover, code=14)
                assert unknown.read_text() == "keep"
                unknown.unlink()
                if root.stat().st_dev == state.stat().st_dev:
                    part.unlink()
                    part.symlink_to(foreign)
                    run(*recover, code=14)
                    assert part.is_symlink() and foreign.read_text() == "never replace"
                    part.unlink()
                    part.write_bytes(original)
            # An invalid record, a replacement link or an unexpected destination blocks recovery.
            pending.write_bytes(plistlib.dumps(dict(wrapper, sha256="0" * 64)))
            run(*recover, code=14)
            pending.unlink()
            pending.symlink_to(foreign)
            run(*recover, code=14)
            pending.unlink()
            pending.write_bytes(saved)
            pending.chmod(0o600)
            assert foreign.read_text() == "never replace"
            if two_moves:
                new.mkdir()
                (new / "extra").write_text("do not replace")
                run(*recover, code=14)
                assert (new / "extra").read_text() == "do not replace"
                (new / "extra").unlink()
                new.rmdir()
        assert not (state / "old-started").exists()
        run(*recover)
        assert not pending.exists()
        assert (app / "Contents/Info.plist").read_text() == "1"
        run("--target", app, state, code=1)
        run(*recover, code=14)
        # The exact same target version must be installable after recovery.
        retry = root / ".mwb-update-retry"
        bundle(retry / "MusicWorkbench.app", 2)
        run(app, retry, state, str(parent.pid))
        assert not pending.exists()
        assert (app / "Contents/Info.plist").read_text() == "2"
        assert not (state / "old-started").exists() and config.read_text() == '{"keep":1}'
        print("PASS", "two-move" if two_moves else "preferred", phase, "recover and retry", flush=True)


if __name__ == "__main__":
    assert sys.platform == "darwin" and len(sys.argv) >= 3 and __debug__
    for disk in sys.argv[2:]:
        for forced in (False, True):
            for phase in ("prepared", "installed", "restored"):
                exercise(sys.argv[1], disk, phase, forced)
        for phase in ("install-gap", "rollback-gap"):
            exercise(sys.argv[1], disk, phase, True)
