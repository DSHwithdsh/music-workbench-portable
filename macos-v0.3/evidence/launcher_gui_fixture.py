"""CI-only inner app that reopens a live, minimised Tk window through the installed outer app."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
import traceback

from mac_stability import install_reopen


def main():
    launcher = Path(os.environ["MUSIC_WORKBENCH_LAUNCHER"]).resolve()
    outer = launcher.parents[2]
    if len(sys.argv) == 3 and sys.argv[1] == "--doctor":
        assert "MUSIC_WORKBENCH_REOPEN_FD" not in os.environ
        Path(sys.argv[2]).write_text(json.dumps({"launch_executable": str(launcher)}))
        return 0
    if len(sys.argv) != 3 or sys.argv[1] != "--gui-smoke":
        (outer.parent / "unexpected-second-gui.json").write_text(json.dumps({"pid": os.getpid()}))
        return 1
    report = Path(sys.argv[2])
    root = tk.Tk()
    root.title("Music Workbench · Launcher test")
    tk.Label(root, text="Launcher reopen test").pack(padx=40, pady=30)
    assert "MUSIC_WORKBENCH_REOPEN_FD" in os.environ, "Launcher did not pass the reopen receiver"
    install_reopen(root)
    def count(name):
        return int(root.tk.call("set", "::musicWorkbench::" + name))

    def wait(check, message):
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline:
            root.update()
            if check():
                return
            time.sleep(.04)
        raise RuntimeError(message)

    routes = []
    try:
        wait(root.winfo_ismapped, "Initial GUI did not appear")
        first = int(root.winfo_id())
        time.sleep(1)  # Make the GUI and its lease observable to the external quit checker.
        for route, command, require_fifo in (("LaunchServices", ["/usr/bin/open", "-a", outer], False),
                                             ("outer executable", [launcher], True)):
            root.iconify()
            wait(lambda: root.state() == "iconic", route + ": original window did not minimise")
            before, forwarded_before = count("reopenCount"), count("forwardedCount")
            record = {"route": route, "window_id_before": first, "reopen_count_before": before,
                      "forwarded_count_before": forwarded_before}
            routes.append(record)
            try:
                subprocess.run(command, check=True, timeout=12)
                wait(lambda: root.state() == "normal" and root.winfo_ismapped()
                     and (not require_fifo or count("forwardedCount") > forwarded_before),
                     route + ": original window did not restore or required FIFO notification did not arrive")
            finally:
                record.update(window_id_after=int(root.winfo_id()), window_state_after=root.state(),
                              reopen_count_delta=count("reopenCount") - before,
                              forwarded_count_delta=count("forwardedCount") - forwarded_before)
            assert record["window_id_after"] == first, record
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        root.tk.call("eval", root.protocol("WM_DELETE_WINDOW"))
        assert not root.tk.call("info", "commands", ".")
        result = {"callback_errors": [], "preserved_window_id": first, "routes": routes,
                  "normal_quit": {"route": "WM_DELETE_WINDOW", "window_destroyed": True, "gui_pid": os.getpid()}}
    except Exception as exc:
        result = {"callback_errors": [str(exc)], "traceback": traceback.format_exc(), "routes": routes}
    report.write_text(json.dumps(result, indent=2))
    return int(bool(result["callback_errors"]))


if __name__ == "__main__":
    sys.exit(main())
