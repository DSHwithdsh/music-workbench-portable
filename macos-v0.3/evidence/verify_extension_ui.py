"""Drive the Mac extension UI on a disposable runner with a real loopback server."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from verify_navidrome import Server, encode, digest


def widgets(view):
    for w in view.winfo_children():
        yield w
        yield from widgets(w)


def exercise(work, server, package, output):
    os.environ["MUSIC_WORKBENCH_ROOT"] = str(work/"工作台")
    from apple_music_ui import AppleMusicApp
    from music_core import Settings
    local = work/"本地成品"
    local.mkdir()
    song = encode(Settings().ffmpeg, local/"预览.flac", "发送预览", 1)
    original = digest(song)
    root = tk.Tk()
    app = AppleMusicApp(root, interactive=False)
    errors = []
    root.report_callback_exception = lambda kind, *_: errors.append(kind.__name__)
    app.vars["output"].set(str(local))
    c = app.extensions
    assert c.store.root == (work/"工作台").resolve()
    def wait(label, check, timeout=55):
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            root.update()
            assert not errors, (label, errors)
            if check():
                return
            time.sleep(.04)
        raise AssertionError((label, c.notice.get(), c.dialog.message.cget("text") if c.dialog else ""))
    def preview():
        view = root.grab_current()
        return isinstance(view, tk.Toplevel) and view.title() == "发送到 Navidrome"
    def click(view, caption):
        control, = [w for w in widgets(view) if isinstance(w, ttk.Button) and w.cget("text")==caption]
        assert control.winfo_ismapped() and control.instate(("!disabled",)), caption
        control.invoke()
    try:
        with patch("extension_ui.messagebox.askokcancel", return_value=True), \
             patch("extension_ui.messagebox.askyesno", return_value=True):
            app.show_page("extensions")
            wait("welcome", c.intro.winfo_ismapped)
            assert not c.worker and not c.store.package.exists()
            with patch("extension_ui.filedialog.askopenfilename", return_value=str(package)):
                click(c.actions, "从本地 ZIP 安装")
            wait("install", lambda: not c.installing and c.store.package.exists())
            assert not c.worker and not c.active()
            click(c.actions, "启用")
            wait("worker", lambda: c.notice.get().startswith("已启用"))
            click(c.panel, "添加连接")
            wait("dialog", lambda: c.dialog and c.dialog.top.winfo_ismapped())
            form = c.dialog
            assert form.secret.cget("show")
            for entry, value in ((form.label,"临时连接"), (form.url,server.url),
                                 (form.user,server.user), (form.secret,server.password)):
                entry.delete(0, "end")
                entry.insert(0, value)
            form.next.invoke()
            assert not form.secret.get()
            wait("discovery", lambda: hasattr(form, "location"))
            form.location.insert(0, str(server.music))
            form.next.invoke()
            wait("save", lambda: c.dialog is None and c.current in c.profiles)
            key = c.current
            assert c.profiles[key]["verified"] and not c.auto
            assert not list(server.music.rglob("*.flac"))
            # Activate the actual track and album menu entries. Cancelling a preview
            # must leave the server and queue unchanged.
            app.show_page("library")
            lib = app.library
            lib.view.set("曲目列表")
            lib.refresh()
            wait("library", lambda: len(lib.tree.get_children())==1)
            lib.tree.selection_set("0")
            lib.track_menu.invoke("发送到 Navidrome…")
            wait("track preview", preview)
            click(root.grab_current(), "取消")
            assert not list(server.music.rglob("*.flac")) and not c.items
            app.show_page("library")
            lib.view.set("专辑网格")
            lib.render()
            if lib.native:
                wait("native library", lambda: lib.native.snapshot()["grid"] and
                     lib.native.snapshot()["albums"] == ["合成专辑"])
                assert lib.native.press("navidrome", "0")
            else:
                lib.selected_album = lib.albums[0][0]
                lib.album_menu.invoke("发送到 Navidrome…")
            wait("album preview", preview)
            assert not list(server.music.rglob("*.flac")) and not c.items
            click(root.grab_current(), "确认发送")
            wait("confirmed", lambda: [r["result"] for r in c.items.values()]==["done"])
            target = server.music/"合成乐团/合成专辑/发送预览.flac"
            assert digest(song) == original == digest(target)
            c.tabs.select(1)
            c.query.insert(0, "发送预览")
            wait("search tab", c.query.winfo_ismapped)
            click(c.panel, "搜索")
            wait("search", lambda: len(c.results.get_children())==1)
            c.tabs.select(0)
            wait("queue tab", c.pause_button.winfo_ismapped)
            # The synthetic account dialog has closed. Never capture credentials.
            assert not c.dialog and not root.grab_current()
            if app.native_glass:
                for mode in ("dark", "light"):
                    assert app.native_glass.set_appearance(mode)
                    root.update()
                    app.native_glass.sync()
                    root.update_idletasks()
                    for control in c.pause_button.master.winfo_children():
                        assert control.winfo_viewable() and control.winfo_width() >= control.winfo_reqwidth()-2, (
                            control.cget("text"), control.winfo_width(), control.winfo_reqwidth())
                    from mac_ui_acceptance import capture
                    shot = capture(root, app.native_glass, output.with_name("extension-queue-"+mode+".png"),
                                   ready=False)
                    assert shot["page"] == "extensions" and shot["appearance"] == mode
                assert app.native_glass.set_appearance("system")
            c.pause_button.invoke()
            wait("pause", lambda: c.profiles[key]["paused"])
            c.auto_button.invoke()
            wait("automation", lambda: c.auto==key)
            process = c.worker.proc
            click(c.actions, "停用")
            assert process.poll() is not None and not c.active() and not c.worker
            wait("disabled", c.intro.winfo_ismapped)
            click(c.actions, "启用")
            wait("restore", lambda: c.auto==key and key in c.profiles and len(c.items)==1)
            assert c.profiles[key]["paused"] and digest(target)==original
            process = c.worker.proc
            native_album = bool(lib.native)
            app.close()
            if not c.closed:
                wait("exit", lambda: c.closed)
            assert process.poll() is not None and not errors
    finally:
        if not c.closed:
            root.destroy()
    return dict(install_enable=True, verified_login=True, track_cancel=True, album_send=True,
                confirmed_search=True, automatic_off_by_default=True, paused_queue_restored=True,
                native_album=native_album, worker_exit=True, picker_and_confirmation_prompts="mocked")


def main():
    parser = argparse.ArgumentParser()
    for arg in ("package", "server", "output"):
        parser.add_argument("--"+arg, required=True, type=Path)
    args = parser.parse_args()
    if not __debug__ or sys.platform!="darwin" or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted":
        parser.error("Only for a disposable GitHub-hosted Mac")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as folder:
        work = Path(folder).resolve()
        with Server(args.server, work/"ui-server") as server:
            report = exercise(work, server, args.package.resolve(strict=True), args.output)
    args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(report)


if __name__=="__main__":
    main()
