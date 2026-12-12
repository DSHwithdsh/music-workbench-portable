"""Offline release notes and per-installation startup preferences."""
import re
import sys
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

import webbrowser

from app_updater import APP_VERSION, release_page


UPDATE_ACTIONS = {"updateChanges": "查看更新内容", "updatePage": "打开下载页", "updateDetails": "查看详情"}


def enabled_update_actions(result):
    if result.get("status") == "error":
        return ("updateDetails",)
    if result.get("status") == "update_available":
        try:
            release_page(result.get("latest"))
        except (TypeError, ValueError):
            return ()
        return ("updateChanges", "updatePage")
    return ()


def perform_update_action(app, key):
    result = getattr(app, "update_result", {})
    if key not in enabled_update_actions(result):
        return
    if key == "updateDetails":
        messagebox.showinfo("检查更新", result.get("message", "检查更新失败"),
                            detail=result.get("detail", ""), parent=app.root)
    elif key == "updateChanges" and result.get("notes"):
        dialog = tk.Toplevel(app.root)
        dialog.transient(app.root)
        dialog.title(f"{result['latest']} 更新内容")
        notes_view(dialog, result["notes"])
        ttk.Button(dialog, text="关闭", command=dialog.destroy).pack(anchor="e", padx=8, pady=6)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
    else:
        # Open the verified version's release page; never launch URLs from its notes.
        page = release_page(result["latest"])
        if not webbrowser.open(page):
            messagebox.showinfo("打开发布页", "请在浏览器中打开此地址：", detail=page, parent=app.root)


def install_update_actions(app, parent):
    app.update_action_buttons = {key: ttk.Button(parent, text=title, command=lambda k=key: perform_update_action(app, k))
                                 for key, title in UPDATE_ACTIONS.items()}
    set_update_result(app, {})


def set_update_result(app, result):
    app.update_result = dict(result)
    available = enabled_update_actions(result)
    for key, widget in getattr(app, "update_action_buttons", {}).items():
        if key in available:
            widget.pack(side="right")
        else:
            widget.pack_forget()


def platform_notes(markdown, version, platform):
    lines = markdown.splitlines()
    if not lines or lines[0].strip() != f"# Music 工作台 v{version}":
        return ""
    headings = {"通用", {"win32": "Windows 安装版和便携版", "darwin": "Apple Silicon Mac"}.get(platform)}
    visible = [lines[0]]
    include = False
    for line in lines[1:]:
        if line.startswith("# "):
            break
        if line.startswith("## "):
            include = line[3:].strip() in headings
        if include:
            visible.append(line)
    if len(visible) == 1:
        return ""
    return re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", "\n".join(visible).strip())


def notes_view(parent, markdown):
    """Render headings and hanging bullets without activating links in remote notes."""
    frame = ttk.Frame(parent)
    frame.pack(fill="both", expand=True)
    view = tk.Text(frame, width=54, height=21, wrap="char", font=("PingFang SC", 13),
                   padx=16, pady=12, spacing2=3, relief="flat", bd=0, highlightthickness=0)
    bar = ttk.Scrollbar(frame, orient="vertical", command=view.yview)
    bar.pack(side="right", fill="y")
    view.configure(yscrollcommand=bar.set)
    view.tag_configure("title", font=("PingFang SC", 19, "bold"), spacing3=4)
    view.tag_configure("section", font=("PingFang SC", 15, "bold"), spacing1=12, spacing3=5)
    view.tag_configure("bullet", lmargin2=18, spacing3=5)
    view.tag_configure("body", spacing3=5)
    for line in markdown.splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", line)
        line = line.replace("**", "").replace("`", "")
        if line.startswith("# "):
            tag, line = "title", line[2:]
        elif line.startswith(("## ", "### ")):
            tag, line = "section", line.split(" ", 1)[1]
        elif line.startswith(("- ", "* ")):
            tag, line = "bullet", "•  " + line[2:]
        else:
            tag = "body"
        view.insert("end", line + "\n", tag)
    view.configure(state="disabled")
    view.pack(fill="both", expand=True)
    return view


class ReleaseNotice:
    def __init__(self, root, data_root, version=APP_VERSION):
        self.root = root
        self.data_root = Path(data_root)
        self.version = version
        self.state = self.data_root / ".release-notices"
        self.seen = self.state / (version + ".seen")
        self.disabled = self.state / "disabled"
        self.dialog = None

    def contents(self):
        name = f"CHANGELOG-v{self.version}.md"
        bundled = getattr(sys, "_MEIPASS", None)
        source = Path(__file__).resolve()
        if bundled:
            candidates = [Path(bundled) / name, Path(sys.executable).parent / name]
        else:
            candidates = [source.parents[1] / name, source.parents[2] / name]
        for path in candidates:
            if path.is_file():
                notes = platform_notes(path.read_text(encoding="utf-8-sig"), self.version, sys.platform)
                if notes:
                    return notes
        raise FileNotFoundError(name)

    def show(self, *, automatic=False):
        if automatic and (self.seen.exists() or self.disabled.exists()):
            return None
        if self.dialog is not None and self.dialog.winfo_exists():
            self.dialog.lift()
            return self.text
        try:
            notes = self.contents()
        except OSError:
            if not automatic:
                messagebox.showerror("本版更新日志", "无法读取更新日志，请检查安装目录。", parent=self.root)
            return None
        dialog = self.dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.transient(self.root)
        dialog.title(f"Music 工作台 v{self.version} 更新内容")
        page = ttk.Frame(dialog, padding=12)
        page.pack(fill="both", expand=True)
        self.text = notes_view(page, notes)
        row = ttk.Frame(page, padding=(0, 8, 0, 0))
        row.pack(fill="x")
        mute = tk.BooleanVar(dialog, value=self.disabled.exists())

        def preference():
            try:
                self.state.mkdir(parents=True, exist_ok=True)
                if mute.get():
                    self.disabled.touch()
                else:
                    self.disabled.unlink(missing_ok=True)
            except OSError:
                mute.set(self.disabled.exists())
                messagebox.showerror("更新提醒", "无法保存偏好，请检查工作台数据目录的写入权限。", parent=dialog)

        ttk.Checkbutton(row, name="mute", text="以后更新时不再自动显示", variable=mute,
                        command=preference).pack(side="left")
        no_check = self.state / "no-auto-check"
        automatic_check = tk.BooleanVar(dialog, value=not no_check.exists())

        def set_check():
            try:
                self.state.mkdir(parents=True, exist_ok=True)
                if automatic_check.get():
                    no_check.unlink(missing_ok=True)
                else:
                    no_check.touch()
            except OSError:
                automatic_check.set(not no_check.exists())
                messagebox.showerror("检查更新", "无法保存检查偏好", parent=dialog)

        ttk.Checkbutton(row, name="automatic_check", text="启动时检查更新",
                        variable=automatic_check, command=set_check).pack(side="left", padx=8)
        close = ttk.Button(row, name="close", text="关闭", command=dialog.destroy)
        close.pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        if self.root.tk.call("tk", "windowingsystem") == "aqua":
            dialog.bind("<Command-w>", lambda _: dialog.destroy())
        try:
            self.state.mkdir(parents=True, exist_ok=True)
            self.seen.touch(exist_ok=not automatic)
        except FileExistsError:
            dialog.destroy()
            return None
        except OSError:
            pass  # Display notes even if this installation cannot remember the dismissal.
        dialog.deiconify()
        close.focus_set()
        return self.text
