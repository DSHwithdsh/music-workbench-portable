"""Tk update prompts. Network and disk work never run on the Tk thread."""
from pathlib import Path
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

import app_updater
import mac_update
from mac_runtime import ROOT, launch_executable
from release_notice import notes_view


def reminder(root, tag, delay=None):
    file = root / ".release-notices" / (tag + ".remind")
    if delay is not None:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(str(int(time.time()) + delay if delay else -1))
    try:
        value = int(file.read_text())
        return value >= 0 and time.time() >= value
    except (OSError, ValueError):
        return True


def acknowledge(root):
    token = os.environ.pop("MUSIC_WORKBENCH_RESTART_TOKEN", "")
    if re.fullmatch("[0-9A-F-]{36}", token):
        def ready():
            if root.winfo_viewable():
                (ROOT / (".ready-" + token)).touch(exist_ok=False)
            else:
                root.after(150, ready)
        root.after(500, ready)
    if os.environ.pop("MUSIC_WORKBENCH_UPDATE_FAILED", "") == "1":
        root.after_idle(lambda: messagebox.showwarning("更新未完成", "已重新打开旧版，请稍后重试。", parent=root))


def busy(app):
    tools = getattr(getattr(app, "extensions", None), "tools_window", None)
    return (getattr(tools, "busy", False) or app.busy or getattr(app, "tagging_busy", False) or getattr(app, "preparing_download", False) or app.setup_dialog is not None
            or getattr(app.tag_panel, "busy", False) or app.service_started_by_app)


def offer(app, result):
    if app.closing:
        return
    previous = getattr(app, "update_window", None)
    if previous and previous.winfo_exists():
        previous.lift()
        return
    win = app.update_window = tk.Toplevel(app.root)
    win.title("软件更新")
    win.transient(app.root)
    tag = result["latest"]
    ttk.Label(win, text=f"Music 工作台  {app_updater.APP_VERSION}  →  {tag[1:-6]}",
              font=("PingFang SC", 17, "bold")).pack(anchor="w", padx=16, pady=10)
    notes_view(win, result.get("notes") or "新版本已可下载。")
    status = tk.StringVar(value="完成校验后将退出并重新打开应用。")
    ttk.Label(win, textvariable=status, wraplength=480).pack(anchor="w", padx=16, pady=6)
    bar = ttk.Progressbar(win)
    bar.pack(fill="x", padx=16)
    row = ttk.Frame(win, padding=10)
    row.pack(fill="x")
    messages = queue.SimpleQueue()
    cancel = threading.Event()
    running = False

    def dismiss(delay=None):
        if running:
            cancel.set()
            status.set("正在取消，原应用不会被替换。")
            return
        if delay is not None:
            try:
                reminder(ROOT, tag, delay)
            except OSError:
                status.set("无法保存提醒设置，请检查数据目录权限。")
                return
            if not delay:
                app.update_badge.pack_forget()
        win.destroy()

    def worker():
        try:
            appdir = Path(launch_executable()).resolve().parents[2]
            def progress(done, size):
                messages.put(("progress", (done, size)))
            pkg = mac_update.package(result["entry"], app_updater.APP_VERSION)
            stage = mac_update.prepare(appdir, pkg, cancel, progress)
            messages.put(("ready", (appdir, stage)))
        except mac_update.Cancelled:
            messages.put(("error", "已取消下载。"))
        except ValueError as error:
            messages.put(("error", str(error)))
        except Exception:
            messages.put(("error", "下载或安装包检查失败，请检查网络、磁盘空间和写入权限。"))

    def reset(message):
        nonlocal running
        running = False
        status.set(message)
        go.configure(text="重试", state="normal")
        later.configure(text="稍后提醒")
        skip.configure(state="normal")

    def poll():
        while not messages.empty():
            kind, value = messages.get()
            if kind == "progress":
                done, size = value
                bar.configure(value=100 * done / size)
                if not cancel.is_set():
                    status.set(f"已下载 {done/1048576:.1f} / {size/1048576:.1f} MB" if done < size
                               else "正在校验安装包并准备更新…")
                continue
            if kind == "error":
                reset(value)
                return
            appdir, stage = value
            if cancel.is_set() or app.closing or busy(app):
                shutil.rmtree(stage, ignore_errors=True)
                reset("已取消，或有任务仍在运行。请稍后重试。")
                return
            try:
                env = {k: v for k, v in os.environ.items() if not k.startswith(
                    ("_PYI", "PYINSTALLER", "DYLD_", "TCL_", "TK_", "MUSIC_WORKBENCH_"))}
                env["MUSIC_WORKBENCH_ROOT"] = str(ROOT)
                helper = subprocess.Popen([appdir / "Contents/MacOS/UpdateHelper", appdir, stage, ROOT, str(os.getpid())],
                                          env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, start_new_session=True, cwd="/")
            except OSError:
                shutil.rmtree(stage, ignore_errors=True)
                reset("无法启动更新程序，请检查应用目录权限。")
                return
            app.update_helper = helper
            win.destroy()
            app.close()
            return
        win.after(100, poll)

    def begin():
        nonlocal running
        if busy(app):
            status.set("请先完成当前任务，并停止由工作台启动的下载服务。")
            return
        cancel.clear()
        running = True
        app.update_cancel = cancel
        status.set("正在获取校验文件…")
        bar.configure(value=0)
        go.configure(state="disabled")
        later.configure(text="取消下载")
        skip.configure(state="disabled")
        try:
            app.start_ui_worker(worker)
        except RuntimeError:
            reset("无法启动下载，请重试。")
            return
        win.after(100, poll)

    skip = ttk.Button(row, text="跳过此版本", command=lambda: dismiss(0))
    later = ttk.Button(row, text="稍后提醒", command=lambda: dismiss(86400))
    go = ttk.Button(row, text="立即更新", command=begin)
    skip.pack(side="left")
    go.pack(side="right")
    later.pack(side="right", padx=6)
    win.protocol("WM_DELETE_WINDOW", dismiss)
