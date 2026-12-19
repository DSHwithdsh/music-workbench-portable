"""Check the full, composited AppKit search window on a disposable hosted Mac.

A bitmap of the table alone cannot tell whether the sidebar rendered. Only the
fresh window created below is captured. No global screenshot or system change.
"""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from unittest.mock import patch


def main():
    if not (__debug__ and sys.platform == "darwin" and os.getenv("GITHUB_ACTIONS") == "true"
            and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted"):
        raise SystemExit("A disposable hosted Mac is required")
    state_dir = Path(os.environ["RUNNER_TEMP"]) / "empty-search-fixture"
    state_dir.mkdir(mode=0o700)
    os.environ["MUSIC_WORKBENCH_ROOT"] = str(state_dir)
    from mac_ui_acceptance import AppleMusicApp, SERVICE_OPERATIONS, raster_evidence, wait_for

    out = Path("build/reports")
    out.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    errors, images = [], {}
    root.report_callback_exception = lambda kind, value, tb: errors.append(kind.__name__)
    try:
        with ExitStack() as stack:
            guards = [stack.enter_context(patch(name, side_effect=AssertionError(name))) for name in SERVICE_OPERATIONS]
            app = AppleMusicApp(root, interactive=False)
            wait_for(root, lambda: root.winfo_ismapped() and getattr(app, "native_glass", None), "Missing window")
            bridge = app.native_glass
            assert bridge.press("discover")
            wait_for(root, lambda: app.current_page == "discover" and bridge.discover.snapshot()["visible"],
                     "Missing discovery page")
            for mode in ("light", "dark"):
                assert bridge.set_appearance(mode)
                wait_for(root, lambda: bridge.snapshot()["dark"] == (mode == "dark"), "Appearance did not change")
                settled = tk.BooleanVar(root)
                root.after(500, lambda: settled.set(True))
                root.wait_variable(settled)
                state, table = bridge.snapshot(), bridge.discover.snapshot()
                number = state["window_number"]
                assert number > 0 and state["selected"] == "discover" and state["material"] == "NSGlassEffectView"
                assert table["empty_text"] and not table["rows"] and table["table"] == "NSTableView"
                x, y, w, h = table["empty_frame"]
                bx, by, bw, bh = table["body_frame"]
                _, hy, _, hh = table["header_frame"]
                assert w > 0 and h > 0 and bx <= x and x+w <= bx+bw and by <= y and y+h <= by+bh
                assert abs(y+h/2 - by-bh/2) <= 1 and (hy+hh <= y or y+h <= hy)
                path = out / ("discover-window-" + mode + ".png")
                subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-t", "png", "-l", str(number),
                                str(path)], check=True, timeout=10)
                result = raster_evidence(root, path, state["service_badge"], "windowserver", ready=False)
                images[mode] = {k: result[k] for k in ("file", "sha256", "pixels", "content_luma", "colors_sampled")}
            assert images["light"]["content_luma"] - images["dark"]["content_luma"] > 50
            assert not errors and not any(guard.called for guard in guards)
    finally:
        root.destroy()
    report = dict(method="windowserver", empty_label_centered=True, header_clear=True, images=images)
    (out/"discover-window.json").write_text(json.dumps(report, indent=2)+"\n")
    print("PASS full window with visible sidebar and centered empty discovery table in both appearances")


if __name__ == "__main__":
    main()
