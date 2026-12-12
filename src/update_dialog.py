"""Keep network and disk work off the Tk event loop."""
import queue
import shutil
import threading
import tkinter as tk
from tkinter import ttk, messagebox
import webbrowser
from types import SimpleNamespace

import windows_update as update


def preference(root, key, value):
    folder = root / ".release-notices"
    folder.mkdir(exist_ok=True)
    path = folder / key
    if value:
        path.write_text(value, encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def automatic(root):
    return not (root / ".release-notices/disable-check").exists()


def skipped(root, tag):
    try:
        return (root / ".release-notices/skip").read_text(encoding="utf-8") == tag
    except OSError:
        return False


def busy(app):
    return (app.activity_busy() or getattr(getattr(app, "tag_panel", None), "busy", False)
            or app.service_checking or app.service_action or app.root.grab_current()
            or (app.service_process is not None and app.service_process.poll() is None
                and app.login_stage not in ("ready", "failed", "stopped")))


def show(app, root, entry):
    current = getattr(app, "update_window", None)
    if current and current.winfo_exists():
        current.lift()
        return
    dialog = app.update_window = tk.Toplevel(app.root)
    dialog.title("软件更新")
    dialog.transient(app.root)
    box = ttk.Frame(dialog, padding=18)
    box.pack(fill="both", expand=True)
    tag = entry["tag_name"]
    kind = "标准安装版" if update.installed(root) else "便携版"
    ttk.Label(box, text=f"Music 工作台  {tag}  ·  {kind}", font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
    notes = tk.Text(box, width=66, height=11, wrap="word", relief="flat", padx=10, pady=8)
    notes.insert("1.0", str(entry.get("body") or "此版本未提供更新说明。")[:12000])
    notes.config(state="disabled")
    notes.pack(fill="both", expand=True, pady=10)
    status = ttk.Label(box, text="仅从官方 GitHub Releases 更新。自动重启并保留设置、音乐库和登录会话。", wraplength=480)
    status.pack(anchor="w")
    bar = ttk.Progressbar(box)
    bar.pack(fill="x", pady=10)
    buttons = ttk.Frame(box)
    buttons.pack(fill="x")
    events, stop = queue.Queue(), threading.Event()
    running = False

    def close():
        if running:
            stop.set()
            status.configure(text="正在取消，等待当前操作结束…")
        else:
            dialog.destroy()

    def skip():
        try:
            preference(root, "skip", tag)
        except OSError as exc:
            messagebox.showerror("无法保存偏好", str(exc), parent=dialog)
            return
        close()

    def ready(error):
        nonlocal running
        running = False
        status.configure(text=error)
        now.configure(state="normal", text="重试")
        later.configure(text="稍后提醒")
        ignore.configure(state="normal")

    def install(stage):
        if stop.is_set():
            shutil.rmtree(stage.parent, ignore_errors=True)
            ready("更新已取消")
        elif busy(app):
            status.configure(text="下载完成。当前任务结束后将自动安装并重启，可取消。")
            dialog.after(500, install, stage)
        else:
            try:
                if app.service_started_by_app and app.service_session:
                    app.close_download_service(SimpleNamespace(log=app.append_log))
                update.launch(stage, root)
            except Exception as exc:
                shutil.rmtree(stage.parent, ignore_errors=True)
                ready(str(exc))
                return
            app.close()

    def poll():
        while not events.empty():
            kind, value = events.get_nowait()
            if kind == "ready":
                install(value)
                return
            if kind == "error":
                ready(value)
                return
            label, done, total = value
            if total:
                bar.configure(value=100 * done / total)
                label += f"  {done/1048576:.1f} / {total/1048576:.1f} MB"
            status.configure(text=label)
        dialog.after(100, poll)

    def worker():
        try:
            stage = update.prepare(entry, root, stop, lambda *v: events.put(("progress", v)))
            events.put(("ready", stage))
        except Exception as exc:
            events.put(("error", str(exc)))

    def start():
        nonlocal running
        running = True
        stop.clear()
        bar.configure(value=0)
        status.configure(text="正在获取 SHA-256 校验文件…")
        now.configure(state="disabled")
        later.configure(text="取消更新")
        ignore.configure(state="disabled")
        try:
            threading.Thread(target=worker, daemon=True).start()
        except RuntimeError as exc:
            ready(str(exc))
            return
        poll()

    dialog.protocol("WM_DELETE_WINDOW", close)
    ttk.Button(buttons, text="GitHub 发布页 ↗", command=lambda: webbrowser.open(app.release_url)).pack(side="left")
    now = ttk.Button(buttons, text="立即更新", command=start)
    later = ttk.Button(buttons, text="稍后提醒", command=close)
    ignore = ttk.Button(buttons, text="跳过此版本", command=skip)
    for button in (now, later, ignore):
        button.pack(side="right", padx=3)
