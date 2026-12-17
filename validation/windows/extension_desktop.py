"""Real Tk callbacks and an isolated loopback server. No user app, service or login."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from navidrome_server import Server
from verify_navidrome import encode


def children(w):
    for child in w.winfo_children():
        yield child
        yield from children(child)


def run_scenario(server, work, archive, capture=None, live=False):
    from apple_music_ui import AppleMusicApp, enable_windows_dpi_awareness
    from music_core import Settings
    from music_library import scan_music_library
    enable_windows_dpi_awareness()
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda typ, value, tb: errors.append((typ.__name__,str(value)))
    app = AppleMusicApp(root, interactive=False)
    center = app.extensions
    local = work/"本地音乐"
    local.mkdir()
    app.vars["output"].set(str(local))
    report = {}

    def wait(test, timeout=30):
        limit = time.monotonic()+timeout
        while True:
            root.update()
            assert not errors, errors
            if test():
                return
            if time.monotonic()>=limit:
                raise RuntimeError("UI timeout: "+center.notice.get()+
                                   (center.dialog.message.cget("text") if center.dialog else ""))
            time.sleep(.02)

    def check(name, view):
        root.update()
        if capture:
            capture(name,view)
        visible = [w for w in children(view) if isinstance(w,ttk.Button) and w.winfo_ismapped()]
        for w in visible:
            if view is root and not str(w).startswith(str(center.page)):
                continue
            assert w.winfo_width()+2 >= w.winfo_reqwidth(), (name,w.cget("text"),w.winfo_width(),w.winfo_reqwidth())
            assert w.winfo_height()+2 >= w.winfo_reqheight(), (name,w.cget("text"),w.winfo_height(),w.winfo_reqheight())
        report[name] = True

    try:
        with patch("tkinter.messagebox.askokcancel",return_value=True), \
                patch("tkinter.messagebox.askyesno",return_value=True), \
                patch("music_core.service_status",side_effect=AssertionError("Unexpected WSL probe")) as probe:
            app.show_page("extensions")
            app.size_window(root,1040,700)
            check("empty",root)
            assert not center.store.base.exists() and center.worker is None
            def click_install():
                next(w for w in children(center.actions) if isinstance(w,ttk.Button)
                     and w.cget("text")=="从 GitHub 下载并安装").invoke()

            with patch("extension_ui.download_package") as fetch, \
                    patch("tkinter.messagebox.askokcancel",return_value=False):
                click_install()
                root.update()
                fetch.assert_not_called()
                assert not center.store.base.exists() and not center.installing
            report["cancel_before_network"] = True
            with patch("extension_ui.download_package",return_value=b"wrong bytes"):
                click_install()
                wait(lambda:not center.installing)
                assert not center.store.package.exists() and "SHA-256" in center.notice.get()
            report["bad_download_rejected"] = True
            if live:
                click_install()
                wait(lambda:not center.installing,75)
            else:
                with patch("extension_ui.download_package",return_value=archive.read_bytes()):
                    click_install()
                    wait(lambda:not center.installing)
            assert center.store.package.exists(), center.notice.get()
            assert center.store.package.read_bytes()==archive.read_bytes()
            assert not center.worker and not center.store.active()
            assert "SHA-256" in center.notice.get()
            report["installed_on_request"] = "github" if live else "fixture"
            check("installed",root)
            if not live:
                center.disable(True)
                assert not center.store.package.exists()
                center.install(archive)
                wait(lambda:not center.installing)
                assert not center.worker and center.store.package.read_bytes()==archive.read_bytes()
                report["offline_reinstall"] = True
            center.enable()
            wait(lambda:center.worker and "已启用" in center.notice.get())
            check("enabled",root)
            center.tools("deploy")
            tools=center.tools_window
            wait(lambda:not tools.busy)
            assert tools.server["mode"]=="existing" and not tools.server["owned"], tools.message.cget("text")
            assert not any("升级" in w.cget("text") for w in children(tools.top) if isinstance(w,ttk.Button))
            check("import_does_not_offer_server_upgrade",tools.top)
            tools.close()
            center.connect()
            dialog = center.dialog
            dialog.label.insert(0,"家中曲库")
            dialog.url.delete(0,"end")
            dialog.url.insert(0,server.url)
            dialog.user.insert(0,server.user)
            check("login",dialog.top)
            dialog.secret.insert(0,server.password)
            dialog.next.invoke()
            wait(lambda:hasattr(dialog,"location"))
            dialog.location.insert(0,str(server.music))
            check("library",dialog.top)
            dialog.next.invoke()
            wait(lambda:center.dialog is None and center.current in center.profiles,55)
            assert center.store.route()==""
            center.auto_button.invoke()
            wait(lambda:center.auto==center.current)
            center.pause_button.invoke()
            wait(lambda:center.profiles[center.current]["paused"])
            center.pause_button.invoke()
            wait(lambda:not center.profiles[center.current]["paused"])
            f = encode(Settings().ffmpeg,local/"新曲.flac","云端试听",4)
            app.show_page("library")
            lib = app.library
            lib.tracks = scan_music_library(str(local))
            lib.view.set("曲目列表")
            lib.render()
            root.update()
            lib.tree.selection_set("0")
            lib.tree.focus("0")
            lib.track_menu.invoke("发送到 Navidrome…")
            wait(lambda:isinstance(root.grab_current(),tk.Toplevel))
            preview = root.grab_current()
            check("manual",preview)
            next(w for w in children(preview) if isinstance(w,ttk.Button) and w.cget("text")=="确认发送").invoke()
            wait(lambda:any(row["result"]=="done" for row in center.items.values()))
            check("queue",root)
            assert next(server.music.rglob("*.flac")).read_bytes()==f.read_bytes()
            center.tabs.select(1)
            center.query.insert(0,"云端试听")
            center.find()
            wait(lambda:bool(center.results.get_children()))
            check("search",root)
            center.tabs.select(2)
            check("details",root)
            center.tools("library")
            tools=center.tools_window
            tools.query.set("云端试听")
            tools.find()
            wait(lambda:not tools.busy)
            assert tools.tracks.get_children(), tools.message.cget("text")
            tools.tracks.selection_set("0")
            tools.track_action("star")
            wait(lambda:not tools.busy)
            assert tools.view["songs"][0]["starred"]
            check("playlist_controls",tools.top)
            for idx,case in enumerate(("sync","recycle","sftp","assistant"),1):
                tools.tabs.select(idx)
                check(case,tools.top)
            tools.tabs.select(1)
            tools.local.set(str(local))
            tools.bind_folders()
            wait(lambda:not tools.busy)
            assert tools.binding and tools.binding["bound"],tools.message.cget("text")
            tools.compare()
            wait(lambda:not tools.busy)
            assert tools.plan and tools.plan["total"]>=1,tools.message.cget("text")
            tools.unbind_folders()
            wait(lambda:not tools.busy)
            assert not tools.binding["bound"],tools.message.cget("text")
            tools.close()
            worker=center.worker
            start=time.monotonic()
            center.disable()
            assert not center.worker and worker.proc.poll() is not None and not center.store.active()
            report["disabled_seconds"]=round(time.monotonic()-start,3)
            assert report["disabled_seconds"]<5
            center.enable()
            wait(lambda:bool(center.profiles))
            assert center.auto==center.current and len(center.profiles)==1
            worker=center.worker
            probe.assert_not_called()
            root.destroy()
            assert worker.proc.poll() is not None and center.closed
            assert not errors,errors
            report["window_exit_stopped_worker"]=True
            report["wsl_probes"]=probe.call_count
            return report
    finally:
        if not center.closed:
            root.destroy()


def main(capture=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--live-release", action="store_true", help="Opt in to downloading this Windows release's extension from GitHub")
    for flag in ("app","server","package","output"):
        parser.add_argument("--"+flag, type=Path, required=True)
    args=parser.parse_args()
    if sys.platform!="win32" or not __debug__:
        parser.error("Run on Windows without -O")
    base=args.output.resolve()
    base.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        work=Path(tmp)
        app=work/"全新工作台"
        app.mkdir()
        shutil.copytree(args.app/"tools",app/"tools")
        os.environ.update(TEMP=tmp,TMP=tmp,TMPDIR=tmp,MUSIC_WORKBENCH_ROOT=str(app),
                          MUSIC_WORKBENCH_CRED_DIR=str(work/"isolated"))
        with Server(args.server,work/"loopback") as server:
            result=run_scenario(server,work,args.package.resolve(),capture,args.live_release)
        time.sleep(.5)
    (base/"ui.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(result)


if __name__=="__main__":
    main()
