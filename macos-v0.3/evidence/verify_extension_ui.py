"""Drive the Mac extension UI on a disposable runner with a real loopback server."""
import argparse
import ctypes
import subprocess
import json
import os
import queue
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import Mock, patch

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
    capture_lib = work/"capture.dylib"
    subprocess.run(["xcrun", "clang", "-framework", "AppKit", "-dynamiclib", "-fobjc-arc",
                    Path(__file__).with_name("capture_navidrome_window.m"), "-o", capture_lib], check=True)
    capture_api = ctypes.CDLL(str(capture_lib))
    appearance = capture_api.fixture_appearance
    appearance.argtypes = [ctypes.c_int]
    appearance.restype = ctypes.c_int
    native_capture = capture_api.capture_tools
    native_capture.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    native_capture.restype = ctypes.c_int
    root = tk.Tk()
    app = AppleMusicApp(root, interactive=False)
    errors = []
    def callback_error(kind, _instance, trace):
        import traceback
        traceback.print_tb(trace)
        errors.append(kind.__name__)
    root.report_callback_exception = callback_error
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
    contrast = {}
    def screenshot(label):
        assert not c.dialog and not tools.busy
        root.update()
        root.update_idletasks()
        dest = output.with_name("extension-tools-"+label+".png")
        assert native_capture(tools.top.title().encode(), os.fsencode(dest)) and dest.stat().st_size > 4096
        return dest

    def check_button(path, page, label):
        # Sample the interior only. A bright outer bezel or focus ring cannot
        # count as a visible label. Test the actual AppKit bitmap at its scale.
        image = tk.PhotoImage(master=root, file=str(path))
        item, = [w for w in widgets(page) if isinstance(w, ttk.Button) and w.cget("text")==label]
        sx = image.width()/tools.top.winfo_width()
        sy = image.height()/tools.top.winfo_height()
        x = item.winfo_rootx()-tools.top.winfo_rootx()
        y = item.winfo_rooty()-tools.top.winfo_rooty()
        w, h = item.winfo_width(), item.winfo_height()
        levels = [sum(image.get(i,j))//3 for i in range(round((x+w*.25)*sx),round((x+w*.75)*sx))
                  for j in range(round((y+h*.33)*sy),round((y+h*.67)*sy))]
        contrast[path.stem] = max(levels)-min(levels)
        assert contrast[path.stem] >= 65, (path.name, label, min(levels), max(levels))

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
            click(c.panel, "本机服务器")
            wait("explicit probe", lambda: c.tools_window and not c.tools_window.busy)
            tools = c.tools_window
            assert tools.server["mode"] == "existing" and not tools.server["owned"]
            assert not any(w.cget("text") in ("一键部署","卸载…","检查服务器更新")
                           for w in widgets(tools.top) if isinstance(w, ttk.Button))
            assert not tools.fields.winfo_manager() and not tools.meter.winfo_manager()
            screenshot("server")
            # No network changes. Exercise the actual controls with the server state
            # and interface list supplied by a local fixture, and no system clipboard.
            assert not tools.address_row.winfo_ismapped()
            lan_urls = ["http://192.168.5.4:5933", "http://10.1.2.3:5933"]
            owned = dict(owned=True, running=True, lan=True, port=5933, url=lan_urls[1],
                         music="合成曲库", program="Navidrome", data="测试数据", backups="备份",
                         version="0.65.0", deployment="fixture")
            with patch("extension_tools_ui.lan_addresses", return_value=lan_urls), \
                 patch.object(tools.top, "clipboard_clear"), patch.object(tools.top, "clipboard_append") as copied:
                tools.show_server(owned)
                wait("lan controls", lambda: tools.copy_address.instate(["!disabled"]))
                click(tools.top, "复制地址")
                copied.assert_called_once_with(lan_urls[1])
                tools.address.current(0)
                tools.address.event_generate("<<ComboboxSelected>>")
                wait("inactive address", lambda: tools.copy_address.instate(["disabled"]))
                assert tools.switch_address.instate(["!disabled"])
                tools.show_server(dict(owned, running=False))
                assert tools.copy_address.instate(["disabled"])
            tools.close()
            click(c.panel, "曲库管理与同步")
            tools = c.tools_window
            wait("tools", lambda: tools.tabs.winfo_ismapped())
            tools.query.set("发送预览")
            click(tools.top, "搜索")
            wait("manage result", lambda: not tools.busy)
            assert len(tools.tracks.get_children()) == 1
            tools.tracks.selection_set("0")
            click(tools.top, "收藏")
            wait("favorite", lambda: not tools.busy and tools.view["songs"][0]["starred"])
            with patch("extension_tools_ui.simpledialog.askstring", return_value="合成歌单"):
                click(tools.top, "新建")
            wait("create list", lambda: not tools.busy and len(tools.playlists)==1)
            assert tools.playlists[0]["name"] == "合成歌单"
            assert len(tools.tabs.tabs()) == 6
            tools.tracks.selection_set("0")
            click(tools.top, "选作参考")
            smart = tools.smart
            wait("smart catalog", lambda: not tools.busy and smart.catalog and smart.visible)
            assert smart.seeds and not smart.config["configured"] and not smart.use_ai.get()
            assert tools.tabs.select() == str(smart.page) and smart.visible[0]["title"] == "发送预览"
            screenshot("smart")
            click(smart.page, "AI 设置…")
            def child():
                return not tools.busy and root.grab_current() not in (None, tools.top)
            wait("smart preferences", child)
            settings = root.grab_current()
            secret, = [w for w in widgets(settings) if isinstance(w, ttk.Entry) and w.cget("show") == "●"]
            secret.insert(0, "synthetic-placeholder-only")
            next(w for w in widgets(settings) if isinstance(w, ttk.Checkbutton)).invoke()
            with patch("smart_playlist_ui.messagebox.askyesno", return_value=False) as confirm:
                click(settings, "测试接口…")
                confirm.assert_called_once()
                assert not tools.busy
            click(settings, "保存设置")
            wait("encrypted opt-in config", lambda: not tools.busy and root.grab_current() == tools.top)
            assert smart.config["web"] and smart.config["provider"] == "deepseek" and "secret" not in smart.config
            smart.tree.selection_set("0")
            smart.identify()
            wait("metadata consent", child)
            consent = root.grab_current()
            assert any("2 次请求" in str(w.cget("text")) for w in widgets(consent) if isinstance(w, ttk.Label))
            click(consent, "取消")
            assert root.grab_current() == tools.top and not tools.busy and not smart.use_ai.get()
            smart.set_seeds([])
            smart.prompt.insert(0, "-现场")
            click(smart.page, "生成预览")
            wait("local recommendation", lambda: not tools.busy and smart.plan)
            assert len(smart.visible) == 1
            screenshot("smart-preview")
            smart.tree.selection_set("0")
            smart.inspect()
            wait("smart detail", child)
            click(root.grab_current(), "关闭")
            with patch("smart_playlist_ui.simpledialog.askstring", return_value="界面预览"):
                with patch("smart_playlist_ui.messagebox.askyesno", return_value=False):
                    smart.save()
                    assert not tools.busy and smart.plan
                smart.save()
                wait("create ordinary playlist", lambda: not tools.busy and smart.plan is None)
                assert "已创建" in tools.message.cget("text")
            assert digest(target) == original
            for index in range(5):
                tools.tabs.select(index)
                root.update()
                view = tools.top.nametowidget(tools.tabs.select())
                wait("tab visible", view.winfo_ismapped)
                for w in widgets(view):
                    if isinstance(w, ttk.Button):
                        assert w.winfo_viewable() and w.winfo_width() >= w.winfo_reqwidth()-2, (
                            index, w.cget("text"), w.winfo_width(), w.winfo_reqwidth())
                if index == 0:
                    screenshot("library")
                if index == 1:
                    source = work/"同步预览"
                    source.mkdir()
                    tools.local.set(str(source))
                    click(view, "绑定目录")
                    wait("binding", lambda: not tools.busy and tools.binding and tools.binding["bound"])
                    click(view, "比较差异")
                    wait("comparison", lambda: not tools.busy and tools.plan.get("token"))
                    assert tools.plan["safe"] >= 1 and not list(source.rglob("*.flac"))
                    root.update()
                    first = tools.diff.get_children()[0]
                    box = tools.diff.bbox(first)
                    assert box
                    from types import SimpleNamespace
                    event = SimpleNamespace(y=box[1]+box[3]//2)
                    assert tools.diff.bind("<Command-ButtonPress-1>")
                    tools.toggle_diff(event)
                    assert tools.diff.selection() == (first,)
                    tools.toggle_diff(event)
                    assert not tools.diff.selection()
                    screenshot("sync")
                    click(view, "解除绑定")
                    wait("unbind", lambda: not tools.busy and not tools.binding["bound"])
                if index == 2:
                    tools.load_trash()
                    wait("trash", lambda: not tools.busy)
                if index == 3:
                    assert tools.ssh["port"].get() == "22"
                if index == 4:
                    click(view, "配对状态")
                    wait("unpaired", lambda: not tools.busy)
                    assert "尚未配对" in tools.output.get("1.0","end")
                    try:
                        for dark, name in ((False, "assistant"), (True, "assistant-dark")):
                            assert appearance(int(dark))
                            root.update()
                            if app.native_glass:
                                app.native_glass.sync()
                                assert app._content_appearance[0] == dark
                            else:
                                # The compatibility UI uses its own light theme.
                                assert appearance(0)
                                if dark:
                                    break
                            path = screenshot(name)
                            check_button(path, view, "配对状态")
                    finally:
                        assert appearance(-1)
                        if app.native_glass:
                            app.native_glass.sync()
            tools.close()
            assert c.tools_window is None
            c.pause_button.invoke()
            wait("pause", lambda: c.profiles[key]["paused"])
            c.auto_button.invoke()
            wait("automation", lambda: c.auto==key)
            process = c.worker.proc
            click(c.actions, "停用")
            assert process.poll() is not None and not c.active() and not c.worker
            wait("disabled", c.intro.winfo_ismapped)
            # Exercise a stale installation through the real UI. State must
            # survive, and replacing a ZIP must not start a worker on its own.
            c.store.package.write_bytes(b"obsolete fixture")
            c.render()
            wait("old component", lambda: "待更新" in c.state.get())
            root.update()
            with patch("extension_ui.filedialog.askopenfilename", return_value=str(package)):
                click(c.actions, "选择 ZIP")
            wait("component updated", lambda: not c.installing and digest(c.store.package)==digest(package))
            assert not c.store.active() and not c.worker and not c.store.enabled.exists()
            # A denied startup must show recovery without offering data
            # deletion. Only the explicit button may request a system prompt.
            locked = Mock(events=queue.Queue())
            locked.events.put(dict(op="hello", value={"keychain":"authorization"}))
            with patch("extension_ui.Worker", return_value=locked) as automatic:
                click(c.actions, "启用")
                wait("authorization required", lambda: c.keychain_issue=="authorization" and not c.worker)
                automatic.assert_called_once_with(c.store, authorize_keychain=False)
            assert not c.recover.winfo_ismapped() and not c.rescue.winfo_ismapped()
            from extension_host import Worker
            with patch("extension_ui.Worker", wraps=Worker) as manual:
                root.update()
                click(c.actions, "授权钥匙串…")
                manual.assert_called_once_with(c.store, authorize_keychain=True)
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
    return dict(button_contrast=contrast, install_enable=True, verified_login=True, track_cancel=True, album_send=True,
                confirmed_search=True, automatic_off_by_default=True, paused_queue_restored=True,
                external_instance_not_managed=True, library_and_playlists=True, preview_without_copy=True,
                lan_address_selection_and_copy=True, smart_playlist=True, cost_confirmation_cancelled=True,
                smart_audio_unchanged=True, smart_ai_default_off=True,
                stale_zip_reauthorization=True, keychain_recovery_ui=True, command_multi_select=True, recycle_sftp_assistant_tabs=True, native_album=native_album, worker_exit=True, picker_and_confirmation_prompts="mocked")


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
