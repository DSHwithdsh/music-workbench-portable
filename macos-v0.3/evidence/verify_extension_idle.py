"""Audit just this Mac test interpreter, following the Windows 0.4.0 idle checks."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--disabled-package", type=Path)
    parser.add_argument("--seconds", type=int, default=300)
    args = parser.parse_args()
    if (sys.platform != "darwin" or not __debug__ or args.seconds <= 0
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
        parser.error("A disposable GitHub-hosted Mac, assertions and a positive duration are required")
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
        app = Path(tmp)/"工作台"
        flags = app/".release-notices"
        flags.mkdir(parents=True)
        # Exclude the ordinary, independent GitHub check and first-launch popup.
        (flags/"disabled").touch()
        (flags/"no-auto-check").touch()
        os.environ["MUSIC_WORKBENCH_ROOT"] = str(app)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
        from extension_host import Store
        from apple_music_ui import AppleMusicApp
        from music_core import ROOT
        assert ROOT == app.resolve()
        store = Store(app)
        if args.disabled_package:
            store.install(args.disabled_package.read_bytes())
            store.enable()
            store.disable()
        events = {"socket.connect": 0, "socket.getaddrinfo": 0, "subprocess.Popen": 0}
        def observe(name, data):
            if name in events:
                events[name] += 1
                raise AssertionError("Unexpected idle operation: "+name)
        sys.addaudithook(observe)
        errors = []
        root = tk.Tk()
        root.report_callback_exception = lambda typ, value, tb: errors.append(typ.__name__)
        start = time.monotonic()
        try:
            ui = AppleMusicApp(root, interactive=True)
            ui.show_page("extensions")
            assert ui.extensions.store.base == store.base
            while time.monotonic()-start < args.seconds:
                root.update()
                assert not any(events.values()) and not errors, (events, errors)
                assert not ui.extensions.worker and not ui.extensions.installing
                time.sleep(.05)
            assert store.base.exists() == bool(args.disabled_package)
            assert not store.active() and not store.on_archive(app)
            assert not any(name in sys.modules for name in ("nd_api","nd_files","nd_engine","nd_worker","nd_mix","nd_ai"))
        finally:
            root.destroy()
        assert not any(events.values()) and not errors, (events, errors)
        result = dict(state="disabled" if args.disabled_package else "not-installed",
                      seconds=round(time.monotonic()-start, 2), python_audit=events,
                      ui_exceptions=len(errors), worker_created=False, loaded_extension=False)
        print(result)
        output.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
