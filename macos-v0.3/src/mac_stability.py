"""Restore the actual Aqua workbench window on a macOS reopen AppleEvent."""
import ctypes
import json
import os
from pathlib import Path
import stat
import subprocess
import time
import tkinter as tk


def install_reopen(root):
    if root.tk.call("tk", "windowingsystem") != "aqua":
        return
    # Aqua's default rapp handler activates the process; it does not order
    # a miniaturised window back on screen. Defer window work until AppKit
    # has returned to Tcl's event loop, without crossing a Python callback.
    root.tk.eval("""
        namespace eval ::musicWorkbench {variable reopenCount 0; variable forwardedCount 0}
        proc ::musicWorkbench::restoreWindow {} {
            if {![winfo exists .]} {return}
            if {[wm state .] in {iconic withdrawn}} {wm deiconify .}
            raise .
            set target .
            set active [grab current .]
            if {$active ne "" && [winfo exists $active]} {
                set top [winfo toplevel $active]
                if {$top ne "."} {
                    if {[wm state $top] in {iconic withdrawn}} {wm deiconify $top}
                    raise $top .
                    set target $top
                }
            }
            if {[focus -displayof $target] eq ""} {focus -force $target}
            event generate . <<WorkbenchReopened>> -when tail
        }
        proc ::tk::mac::ReopenApplication {} {
            incr ::musicWorkbench::reopenCount
            after idle ::musicWorkbench::restoreWindow
        }
    """)
    inherited = os.environ.pop("MUSIC_WORKBENCH_REOPEN_FD", None)
    if inherited is None:
        return
    fd = int(inherited)
    info = os.fstat(fd)
    if not stat.S_ISFIFO(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise RuntimeError("工作台启动器传递的窗口恢复通道无效。")
    os.set_inheritable(fd, False)

    def readable(_fd, _mask):
        try:
            data = os.read(fd, 4096)
        except BlockingIOError:
            return
        if b"R" in data:
            root.tk.call("incr", "::musicWorkbench::forwardedCount")
            root.tk.call("::tk::mac::ReopenApplication")

    def release(event):
        if event.widget is root:
            root.tk.deletefilehandler(fd)
            os.close(fd)

    root.tk.createfilehandler(fd, tk.READABLE, readable)
    root.bind("<Destroy>", release, add="+")


def verify_native_stability(app, report):
    """Check Dock reopen while the frozen workbench and its original window stay alive."""
    root, bridge = app.root, app.native_glass
    probe = bridge.lib.mw_window_probe
    probe.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
    probe.restype = ctypes.c_int
    owners = bridge.lib.mw_window_owners
    owners.argtypes, owners.restype = (ctypes.c_void_p,), ctypes.c_char_p

    def native(action):
        return probe(bridge.handle, action.encode())

    def wait(predicate, reason, timeout=12):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            root.update()
            if predicate():
                return
            time.sleep(.025)
        raise AssertionError(f"{reason} (Tk {root.state()}, mini={native('minimised')}, "
                             f"visible={native('visible')}, pid={os.getpid()}, window={native('windowNumber')}, "
                             f"forwarded={forward_count()}, visible_windows={window_owners()})")

    def reopen_count():
        return int(root.tk.call("set", "::musicWorkbench::reopenCount"))

    def forward_count():
        return int(root.tk.call("set", "::musicWorkbench::forwardedCount"))

    def window_owners():
        return json.loads(owners(bridge.handle))

    def minimise():
        assert native("minimise"), "missing NSWindow"
        wait(lambda: native("minimised") and root.state() == "iconic", "minimisation did not finish")

    original_window, original_page = native("windowNumber"), app.current_page
    assert original_window > 0
    counts = []
    initial = reopen_count()
    root.tk.call("rename", "::tk::mac::ReopenApplication", "::musicWorkbench::workingReopen")
    # Model the shipped v0.3.2 callback gap, while still recording delivery of the
    # real OS event. Some macOS releases can restore the window independently.
    root.tk.call("proc", "::tk::mac::ReopenApplication", "", "incr ::musicWorkbench::reopenCount")
    try:
        minimise()
        assert native("reopen")
        wait(lambda: reopen_count() > initial, "no system reopen event reached Tk")
        baseline_minimised = bool(native("minimised"))
    finally:
        root.tk.call("rename", "::tk::mac::ReopenApplication", "")
        root.tk.call("rename", "::musicWorkbench::workingReopen", "::tk::mac::ReopenApplication")
    try:
        for index, page in enumerate(("tags", "library", "discover")):
            app.show_page(page)
            # The first cycle can reuse the still-minimised baseline window.
            if not native("minimised"):
                minimise()
            count = reopen_count()
            forwarded = forward_count()
            route = "kAEReopenApplication"
            if index == 2 and os.environ.get("MUSIC_WORKBENCH_TEST_LS_REOPEN") == "1":
                outer = Path(os.environ["MUSIC_WORKBENCH_LAUNCHER"]).resolve().parents[2]
                subprocess.run(["/usr/bin/open", str(outer)], check=True, timeout=10)
                route = "LaunchServices open existing outer app"
            else:
                assert native("reopen")
            wait(lambda: reopen_count() > count and native("visible") and root.state() == "normal",
                 "original window did not return via " + route)
            assert native("windowNumber") == original_window and app.current_page == page
            counts.append({"page":page, "route":route, "reopen_delivered":True, "original_window_visible":True,
                           "forwarded_by_outer_launcher":forward_count() > forwarded})
        result = {"gui_pid":os.getpid(), "preserved_window_number":original_window, "cycles":counts,
                  "baseline_stayed_minimised_after_delivered_reopen":baseline_minimised}
        if os.environ.get("MUSIC_WORKBENCH_TEST_LS_REOPEN") == "1":
            # The OS may deliver open to the active GUI itself. Also exercise the
            # case where Finder starts the outer executable a second time.
            minimise()
            forwarded = forward_count()
            subprocess.run([os.environ["MUSIC_WORKBENCH_LAUNCHER"]], check=True, timeout=12)
            wait(lambda: forward_count() > forwarded, f"outer launcher request was not received (before={forwarded})")
            wait(lambda: native("visible") and root.state() == "normal", "original window did not become visible")
            assert native("windowNumber") == original_window and app.current_page == "discover"
            original = {"owner_pid":os.getpid(), "window_number":original_window}
            wait(lambda: original in window_owners(), "WindowServer did not report the original on-screen window")
            windows = window_owners()
            pids = sorted({window["owner_pid"] for window in windows})
            assert pids == [os.getpid()], f"another installed workbench owns a visible window: {windows}"
            result["outer_launcher_without_arguments"] = {"original_window_visible": True,
                "matching_gui_processes":len(pids), "owner_pids":pids, "visible_windows":windows,
                "forwarded_before":forwarded, "forwarded_after":forward_count()}
        return result
    finally:
        if native("minimised"):
            root.deiconify()
        app.show_page(original_page)
