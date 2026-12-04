"""Restore the actual Aqua workbench window on a macOS reopen AppleEvent."""
import ctypes
import os
from pathlib import Path
import subprocess
import time


def install_reopen(root):
    if root.tk.call("tk", "windowingsystem") != "aqua":
        return
    # Aqua's default rapp handler activates the process; it does not order
    # a miniaturised window back on screen. Defer window work until AppKit
    # has returned to Tcl's event loop, without crossing a Python callback.
    root.tk.eval("""
        namespace eval ::musicWorkbench {variable reopenCount 0}
        proc ::musicWorkbench::restoreWindow {} {
            if {![winfo exists .]} {return}
            if {[wm state .] in {iconic withdrawn}} {wm deiconify .}
            raise .
            set active [grab current .]
            if {$active ne "" && [winfo exists $active]} {
                set top [winfo toplevel $active]
                if {$top ne "."} {
                    if {[wm state $top] in {iconic withdrawn}} {wm deiconify $top}
                    raise $top .
                }
            }
        }
        proc ::tk::mac::ReopenApplication {} {
            incr ::musicWorkbench::reopenCount
            after idle ::musicWorkbench::restoreWindow
        }
    """)


def verify_native_stability(app, report):
    """Check Dock reopen while the frozen workbench and its original window stay alive."""
    root, bridge = app.root, app.native_glass
    probe = bridge.lib.mw_window_probe
    probe.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
    probe.restype = ctypes.c_int

    def native(action):
        return probe(bridge.handle, action.encode())

    def wait(predicate, reason, timeout=12):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            root.update()
            if predicate():
                return
            time.sleep(.025)
        raise AssertionError(f"{reason} (Tk {root.state()}, mini={native('minimised')}, pid={os.getpid()})")

    def reopen_count():
        return int(root.tk.call("set", "::musicWorkbench::reopenCount"))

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
            route = "kAEReopenApplication"
            if index == 2 and os.environ.get("MUSIC_WORKBENCH_TEST_LS_REOPEN") == "1":
                outer = Path(os.environ["MUSIC_WORKBENCH_LAUNCHER"]).resolve().parents[2]
                # With an existing LaunchServices instance open does not pass args.
                # The doctor output flags a duplicate launch without leaving a second GUI.
                duplicate = Path(report).with_name(Path(report).stem + "-duplicate-launch.json")
                subprocess.run(["/usr/bin/open", "-a", str(outer), "--args", "--doctor", str(duplicate)],
                               check=True, timeout=10)
                route = "LaunchServices open existing outer app"
            else:
                assert native("reopen")
            wait(lambda: reopen_count() > count and native("visible") and root.state() == "normal",
                 "original window did not return via " + route)
            assert native("windowNumber") == original_window and app.current_page == page
            counts.append({"page":page, "route":route, "reopen_delivered":True, "original_window_visible":True})
        return {"gui_pid":os.getpid(), "preserved_window_number":original_window, "cycles":counts,
                "baseline_stayed_minimised_after_delivered_reopen":baseline_minimised}
    finally:
        if native("minimised"):
            root.deiconify()
        app.show_page(original_page)
