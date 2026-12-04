"""Isolated AppKit content smoke run on the Apple Silicon QA branch."""
import faulthandler
from collections import deque
import json
from pathlib import Path
import tkinter as tk
from mac_glass import MacGlass
from mac_native_library import NativeLibrary, verify_native_library
from apple_music_ui import AppleMusicApp
from mac_ui_acceptance import wait_for

faulthandler.enable()
original = MacGlass._action
queued = deque()
def action(self, raw):
    if raw and raw.startswith(b"libraryEvent:"):
        queued.append(raw.partition(b":")[2])
    else:
        original(self, raw)
MacGlass._action = action
root = tk.Tk()
failures = []
root.report_callback_exception = lambda kind, value, trace: failures.append(str(value))
app = AppleMusicApp(root, interactive=False)
wait_for(root, lambda: app.native_glass is not None, "AppKit did not attach")
bridge = app.native_glass
bridge.library = NativeLibrary.attach(bridge)
assert bridge.library
def pump():
    while queued:
        bridge.library.receive(json.loads(queued.popleft()))
    root.after(16, pump)
root.after(16, pump)
report = Path("build/reports/preview.json")
report.parent.mkdir(parents=True, exist_ok=True)
expect = verify_native_library(app, report)
assert not failures, failures
report.write_text(json.dumps(expect, ensure_ascii=False, indent=2), encoding="utf-8")
print(report.read_text(encoding="utf-8"), flush=True)
bridge.library.close()
app.on_close() if hasattr(app, "on_close") else root.destroy()
