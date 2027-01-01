"""Chinese desktop front end for the local music pipeline."""
from __future__ import annotations

import dataclasses
import math
import os
import queue
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from music_core import (SERVICE_OPTIONS, STOP_LABELS, ROOT, Pipeline, Settings, parse_links, redact, scan_folder,
                        service_status, status_tags)
from freac_engine import DspOptions, resolve_profile, split_cue


def completion_summary(report):
    """Count outputs and links separately: one link can produce multiple files."""
    if report.get("fatal"):
        prefix = "已停止，且发生错误" if report.get("stopped") else "任务未完成"
    else:
        prefix = "已停止" if report.get("stopped") else "任务结束"
    parts = [prefix]
    for title, key in (("输出文件", "results"), ("下载链接", "downloads")):
        rows = report.get(key, [])
        if not rows:
            continue
        counts = dict.fromkeys(("完成", "跳过", "失败", "取消", "需检查"), 0)
        labels = {"完成": "完成", "已跳过": "跳过", "已验证并跳过": "跳过", "失败": "失败", "已取消": "取消"}
        for row in rows:
            counts[labels.get(row.get("status"), "需检查")] += 1
        parts.append(f"{title} {len(rows)}（" + "、".join(f"{label} {n}" for label, n in counts.items() if n) + "）")
    if len(parts) == 1:
        parts.append("没有输出记录")
    return " · ".join(parts)


def containing_folders(paths) -> list[str]:
    folders = (p if p.is_dir() else p.parent for p in map(Path, paths))
    return [str(folder) for folder in dict.fromkeys(folders)]


def open_folder(path):
    folder = Path(path).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(["/usr/bin/open", str(folder)])


def reveal_in_explorer(path):
    target = Path(path).expanduser().resolve()
    if target.is_file():
        subprocess.Popen(["/usr/bin/open", "-R", str(target)])
    elif target.is_dir():
        open_folder(target)
    elif target.parent.is_dir():
        open_folder(target.parent)
    else:
        raise FileNotFoundError(f"找不到文件或其所在目录：{target}")


def bind_context_menu(widget, commands, *, select=None, prepare=None):
    """Keep an existing multi-selection when the pointer is over one of its rows."""
    menu = tk.Menu(widget, tearoff=0)
    for entry in commands:
        if entry is None:
            menu.add_separator()
        else:
            label, command = entry
            menu.add_command(label=label, command=command)

    def popup(event):
        if select:
            if not select(event):
                return "break"
        else:
            row = widget.identify_row(event.y)
            if not row:
                return "break"
            if row not in widget.selection():
                widget.selection_set(row)
            widget.focus(row)
        if prepare:
            prepare(menu)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    for sequence in ("<Button-3>", "<Button-2>"):
        widget.bind(sequence, popup)
    if widget.tk.call("tk", "windowingsystem") == "aqua":
        widget.bind("<Control-Button-1>", popup)
    return menu


def focused_selection(tree):
    rows = list(tree.selection())
    focus = tree.focus()
    if focus in rows:
        rows.remove(focus)
        rows.insert(0, focus)
    return rows


def window_dpi_scale(root):
    try:
        override = float(os.environ.get("AMDL_DPI_SCALE", "0"))
        if math.isfinite(override) and override > 0:
            return override
    except ValueError:
        pass
    return 1.0


class DownloadEnvironmentDialog:
    """Prepare Docker off the Tk thread and return permission to start the service."""

    def __init__(self, root, *, require_confirmation=False):
        self.window = tk.Toplevel(root)
        self.window.title("一键准备下载环境")
        self.window.transient(root)
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)
        self.window.bind("<Escape>", lambda _: self.cancel())
        self.on_progress = None
        self.require_confirmation = require_confirmation
        self.events = queue.Queue()
        self.cancel_event = threading.Event()
        self.running = False
        self.ready = False
        self.installer_dmg = None
        self.install_approved = False
        self.poll_id = None

        body = ttk.Frame(self.window, padding=20)
        body.pack(fill="both", expand=True)
        self.status = tk.StringVar(self.window, value="正在检查下载环境…")
        self.detail = tk.StringVar(self.window)
        ttk.Label(body, textvariable=self.status, font=("PingFang SC", 13, "bold"),
                  wraplength=460, justify="left").pack(anchor="w")
        ttk.Label(body, textvariable=self.detail, wraplength=460, justify="left").pack(
            fill="x", pady=(8, 10))
        self.online_button = ttk.Button(body, text="改用 Docker 官网下载", command=self.use_online_installer)
        self.progress = ttk.Progressbar(body, mode="indeterminate", length=460)
        self.progress.pack(fill="x", pady=(0, 14))
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        self.copy_button = ttk.Button(actions, text="复制安装命令", command=self.copy_install_command)
        self.copy_button.pack(side="left")
        self.choose_button = ttk.Button(actions, text="选择已有 Docker.dmg", command=self.choose_installer)
        self.choose_button.pack(side="left", padx=(6, 0))
        self.cancel_button = ttk.Button(actions, text="取消", command=self.cancel)
        self.cancel_button.pack(side="right")
        self.primary = ttk.Button(actions, style="Accent.TButton", command=self.approve)
        self.primary.pack(side="right", padx=6)
        self.copy_note = ttk.Label(body, text="已复制命令。请打开“终端”，粘贴后按回车运行。")

    def run(self):
        self.window.grab_set()
        if self.require_confirmation:
            self._offer_install(download=True)
        else:
            self._start()
        self.poll_id = self.window.after(75, self._poll)
        self.window.wait_window()
        return self.ready

    def _offer_install(self, *, download=False):
        self.status.set("下载服务尚未启动" if download else "需要安装 Docker Desktop")
        self.detail.set("准备工作将启动 Docker 和下载服务。如需安装 Docker Desktop，工作台会从 Docker 官网获取 Apple Silicon 版。"
                        "你也可以选择已下载的 Docker.dmg。请按 macOS 和 Docker 窗口中的提示完成授权和首次设置。")
        self.primary.configure(state="normal", text="准备并继续下载" if download else "安装 Docker 并继续",
                               command=self.approve)
        self.choose_button.configure(state="normal")

    def approve(self):
        self.install_approved = True
        self._start()

    def choose_installer(self, picker=None):
        picker = picker or filedialog.askopenfilename
        path = picker(parent=self.window, title="选择 Apple Silicon 版 Docker Desktop 安装包",
                      filetypes=[("磁盘映像", "*.dmg")])
        if path:
            self.installer_dmg = Path(path)
            self.status.set("使用已有的 Docker 安装包")
            self.detail.set(f"{path}\n工作台将校验所选安装包，再安装并启动 Docker Desktop。")
            self.primary.configure(state="normal", text="安装并继续", command=self.approve)
            self.online_button.pack(before=self.progress, anchor="w", pady=(0, 8))
            self.copy_note.pack_forget()

    def use_online_installer(self):
        self.installer_dmg = None
        self.online_button.pack_forget()
        self.copy_note.pack_forget()
        self._offer_install(download=self.require_confirmation)

    def copy_install_command(self):
        from mac_docker_setup import copy_command
        try:
            command = copy_command(self.installer_dmg)
            self.window.clipboard_clear()
            self.window.clipboard_append(command)
            self.copy_note.pack(anchor="w", pady=(8, 0))
        except (OSError, ValueError, tk.TclError) as exc:
            messagebox.showerror("复制安装命令", str(exc), parent=self.window)

    def _start(self):
        if self.running or self.cancel_event.is_set():
            return
        self.running = True
        self.status.set("正在准备下载环境…")
        self.detail.set("正在检查 Docker。首次安装时，请留意系统授权和 Docker Desktop 的窗口。")
        self.primary.configure(text="准备中…", state="disabled")
        self.choose_button.configure(state="disabled")
        self.online_button.configure(state="disabled")
        self.progress.start(12)
        threading.Thread(target=self._prepare, daemon=True).start()

    def _prepare(self):
        # Return to the dialog for consent before passing a selected DMG into a new attempt.
        needs_consent = False

        def confirm_install():
            nonlocal needs_consent
            needs_consent = not self.install_approved
            return self.install_approved and not self.cancel_event.is_set()

        def progress(message):
            self.events.put(("progress", str(message)))

        try:
            from mac_docker_setup import prepare_docker
            prepare_docker(progress, cancel=self.cancel_event, confirm_install=confirm_install,
                           installer_dmg=self.installer_dmg)
            if not self.cancel_event.is_set():
                from mac_service import prepare
                progress("正在准备 ARM64 下载服务。首次使用需要联网获取基础镜像。")
                prepare(progress=progress, cancel=self.cancel_event)
        except Exception as exc:
            self.events.put(("offer" if needs_consent else "error", str(exc)))
        else:
            self.events.put(("ready", ""))

    def _poll(self):
        self.poll_id = None
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "progress":
                    if not self.cancel_event.is_set():
                        self.detail.set(value)
                        if self.on_progress:
                            self.on_progress(value)
                    continue
                self.running = False
                self.progress.stop()
                if self.cancel_event.is_set() or kind == "ready":
                    self.ready = kind == "ready" and not self.cancel_event.is_set()
                    self.window.destroy()
                    return
                if kind == "offer":
                    self._offer_install()
                else:
                    self.status.set("下载环境准备未完成")
                    self.detail.set(value)
                    self.primary.configure(text="重试", state="normal", command=self._start)
                    self.choose_button.configure(state="normal")
                self.online_button.configure(state="normal")
        except queue.Empty:
            pass
        self.poll_id = self.window.after(75, self._poll)

    def cancel(self):
        self.cancel_event.set()
        if self.running:
            self.status.set("正在取消…")
            self.detail.set("等待当前系统操作结束。")
            self.cancel_button.configure(state="disabled")
        else:
            if self.poll_id is not None:
                self.window.after_cancel(self.poll_id)
            self.window.destroy()


class MusicApp:
    def __init__(self, root, *, interactive=True):
        self.root = root
        self.interactive = interactive
        self.root.title("AMDL × fre:ac · 音乐工作台")
        self.root.configure(bg="#f3f6f8")
        self.events = queue.Queue()
        self.pipeline = None
        self.busy = False
        self.total = 0
        self.completed = 0
        self.closing = False
        self.exit_cleanup_running = False
        self.ui_workers = set()
        self.last_report = None
        self.service_process = None
        self.service_started_by_app = False
        self.service_session = None
        self.setup_dialog = None
        self.service_state = "unknown"
        self.service_port_state = None
        self.controls_enabled = True
        self.service_action_text = tk.StringVar(root)
        self.set_service_environment_prepared(self.has_existing_service())
        try:
            self.settings = Settings.load()
        except Exception as exc:
            self.settings = Settings()
            self.events.put(("log", f"设置读取失败，已使用默认路径：{exc}"))
        self.mode = tk.StringVar(value="both")
        self.source_mode = tk.StringVar(value="folder")
        self.source_folder = tk.StringVar(value=str(ROOT / "Music/ALAC"))
        self.file_selection = []
        self.vars = {name: tk.StringVar(value=str(getattr(self.settings, name)))
                     for name in ("output", "workers", "storefront")}
        self.phase = tk.StringVar(value="就绪 · 粘贴链接下载，或选择已有音频转码")
        self.service = tk.StringVar(value="等待检查")
        self.service_vars = {key: tk.BooleanVar(root, value=getattr(self.settings, key))
                             for key in SERVICE_OPTIONS}
        self.service_checkboxes = []
        self._style()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        if self.root.tk.call("tk", "windowingsystem") == "aqua":
            self.root.createcommand("::tk::mac::Quit", self.close)
        self.root.after(100, self.poll)

    def px(self, value, *rest):
        if rest:
            return tuple(self.px(v) for v in (value, *rest))
        return round(value * self.dpi_scale)

    def size_window(self, window, width, height, minimum=None):
        left = top = 0
        available_w, available_h = window.winfo_screenwidth(), window.winfo_screenheight()
        # Leave room for native window borders and the caption.
        max_w = max(1, available_w - self.px(20))
        max_h = max(1, available_h - self.px(48))
        width, height = min(self.px(width), max_w), min(self.px(height), max_h)
        geometry = f"{width}x{height}"
        if window is self.root:
            geometry += f"+{left + (max_w - width) // 2}+{top + (max_h - height) // 2}"
        window.geometry(geometry)
        if minimum:
            window.minsize(min(self.px(minimum[0]), max_w), min(self.px(minimum[1]), max_h))

    def _style(self):
        self.dpi_scale = window_dpi_scale(self.root)
        self.size_window(self.root, 1220, 780, minimum=(1040, 700))
        self._widget_styles()

    def _widget_styles(self):
        px = self.px
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("PingFang SC", 10), background="#f3f6f8", foreground="#263849")
        style.configure("TNotebook", borderwidth=0)
        style.configure("TNotebook.Tab", padding=px(18, 9))
        style.configure("TButton", padding=px(12, 7))
        style.configure("Accent.TButton", background="#007f75", foreground="white", font=("PingFang SC", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#00695f"), ("disabled", "#b9c8c9")])
        style.configure("Title.TLabel", font=("PingFang SC", 22, "bold"))
        style.configure("Muted.TLabel", foreground="#5c7080", font=("PingFang SC", 9))
        style.configure("TLabelframe.Label", font=("PingFang SC", 10, "bold"))
        style.configure("Treeview", background="white", fieldbackground="white", rowheight=px(27))
        style.configure("Treeview.Heading", font=("PingFang SC", 9, "bold"), padding=px(5))
        style.configure("TProgressbar", background="#007f75", troughcolor="#dfe8ec")

    def _build(self):
        px = self.px
        outer = ttk.Frame(self.root, padding=px(22, 16))
        outer.pack(fill="both", expand=True)
        title = ttk.Frame(outer)
        title.pack(fill="x")
        ttk.Label(title, text="音乐工作台", style="Title.TLabel").pack(side="left")
        ttk.Label(title, text="AMDL 下载  →  fre:ac 转码  →  音频校验", style="Muted.TLabel").pack(side="left", padx=px(18), pady=px(10, 0))
        service_row = ttk.Frame(outer)
        service_row.pack(fill="x", pady=px(10, 12))
        ttk.Label(service_row, textvariable=self.service).pack(side="left")
        self.service_button = ttk.Button(service_row, textvariable=self.service_action_text, command=self.service_action)
        self.service_button.pack(side="right")
        ttk.Button(service_row, text="刷新状态", command=self.refresh_service).pack(side="right", padx=px(7))

        self.tabs = ttk.Notebook(outer)
        self.tabs.pack(fill="x")
        download_tab = ttk.Frame(self.tabs, padding=px(15))
        convert_tab = ttk.Frame(self.tabs, padding=px(15))
        settings_tab = ttk.Frame(self.tabs, padding=px(15))
        self.tabs.add(download_tab, text="下载并转换")
        self.tabs.add(convert_tab, text="本地音频转码")
        self.tabs.add(settings_tab, text="路径与设置")

        ttk.Label(download_tab, text="Apple Music 专辑／歌单／单曲链接（每行一个）").pack(anchor="w")
        self.links = scrolledtext.ScrolledText(download_tab, height=4, wrap="word", font=("PingFang SC", 10), relief="flat", padx=px(8), pady=px(7))
        self.links.pack(fill="x", pady=px(7))
        row = ttk.Frame(download_tab)
        row.pack(fill="x")
        ttk.Label(row, text="下载 ALAC 原始无损；单曲链接会自动识别。", style="Muted.TLabel").pack(side="left")
        self.download_button = ttk.Button(row, text="开始下载并处理", style="Accent.TButton", command=self.start_download)
        self.download_button.pack(side="right")

        source_row = ttk.Frame(convert_tab)
        source_row.pack(fill="x")
        ttk.Radiobutton(source_row, text="整个文件夹（含子目录）", variable=self.source_mode, value="folder").pack(side="left")
        ttk.Radiobutton(source_row, text="指定音频文件", variable=self.source_mode, value="files").pack(side="left", padx=px(16))
        self.source_entry = ttk.Entry(convert_tab, textvariable=self.source_folder)
        self.source_entry.pack(fill="x", pady=px(9))
        row = ttk.Frame(convert_tab)
        row.pack(fill="x")
        ttk.Button(row, text="选择文件夹", command=self.choose_source_folder).pack(side="left")
        ttk.Button(row, text="选择音频文件…", command=self.choose_files).pack(side="left", padx=px(8))
        self.selection_label = ttk.Label(row, text="尚未选择单独文件", style="Muted.TLabel")
        self.selection_label.pack(side="left")
        self.convert_button = ttk.Button(row, text="开始转码", style="Accent.TButton", command=self.start_convert)
        self.convert_button.pack(side="right")
        ttk.Label(convert_tab, text="按歌名命名，保留原目录层级和内嵌标签／封面；同名 LRC 随成品复制。有损输入会跳过。", style="Muted.TLabel").pack(anchor="w", pady=px(10, 0))

        ttk.Label(settings_tab, text="音乐库位置").grid(row=0, column=0, sticky="w", padx=px(0, 10), pady=px(4))
        ttk.Entry(settings_tab, textvariable=self.vars["output"]).grid(row=0, column=1, sticky="ew", pady=px(4))
        ttk.Button(settings_tab, text="浏览…", command=self.browse_library).grid(row=0, column=2, padx=px(8, 0), pady=px(4))
        settings_tab.columnconfigure(1, weight=1)
        options = ttk.Frame(settings_tab)
        options.grid(row=1, column=0, columnspan=3, sticky="ew", pady=px(9, 0))
        ttk.Label(options, text="并行曲目数").pack(side="left")
        ttk.Spinbox(options, from_=1, to=10, width=4, textvariable=self.vars["workers"]).pack(side="left", padx=px(8, 18))
        ttk.Label(options, text="AMDL 商店地区").pack(side="left")
        ttk.Entry(options, width=5, textvariable=self.vars["storefront"]).pack(side="left", padx=px(8))
        self.save_button = ttk.Button(options, text="保存设置", command=self.save_settings)
        self.save_button.pack(side="right")
        ttk.Label(settings_tab, text="商店地区应与账号对应。", style="Muted.TLabel").grid(row=2, column=0, columnspan=3, sticky="w", pady=px(8, 0))

        self.service_options(settings_tab).grid(row=3, column=0, columnspan=3, sticky="w")

        preset = ttk.LabelFrame(outer, text="输出方案", padding=px(12, 8))
        preset.pack(fill="x", pady=px(12, 7))
        self.preset_buttons = []
        for text, value in (("FLAC + AAC-LC 256k", "both"), ("仅 FLAC（等级 6）", "flac"), ("仅 AAC-LC 256k", "aac"), ("仅下载 ALAC", "none")):
            button = ttk.Radiobutton(preset, text=text, value=value, variable=self.mode)
            button.pack(side="left", padx=px(0, 15))
            self.preset_buttons.append(button)
        output_row = ttk.Frame(outer)
        output_row.pack(fill="x", pady=px(0, 10))
        ttk.Label(output_row, text="音乐库：", style="Muted.TLabel").pack(side="left")
        ttk.Label(output_row, textvariable=self.vars["output"], style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Button(output_row, text="打开音乐库", command=self.open_output).pack(side="right")

        self.tree = ttk.Treeview(outer, columns=("file", "preset", "status", "detail"), show="headings", height=5)
        for column, label, width in (("file", "曲目", 290), ("preset", "格式", 80), ("status", "状态", 125), ("detail", "校验／说明", 420)):
            self.tree.heading(column, text=label)
            self.tree.column(column, width=px(width), minwidth=px(60))
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.show_result)
        self.tree.tag_configure("failed", foreground="#b53b3b")
        self.tree.tag_configure("ok", foreground="#007f75")
        self.row_results = {}

        progress_row = ttk.Frame(outer)
        progress_row.pack(fill="x", pady=px(10, 3))
        self.phase_label = ttk.Label(progress_row, textvariable=self.phase, wraplength=px(790))
        self.phase_label.pack(side="left", fill="x", expand=True)
        self.stop_button = ttk.Button(progress_row, text="完成当前曲目后停止", command=self.request_stop, state="disabled")
        self.stop_button.pack(side="right")
        self.progress = ttk.Progressbar(outer, mode="determinate")
        self.progress.pack(fill="x", pady=px(4, 8))
        self.log_view = scrolledtext.ScrolledText(outer, height=6, wrap="word", font=("PingFang SC", 9), background="#eaf0f4", relief="flat", padx=px(8), pady=px(7), state="disabled")
        self.log_view.pack(fill="x")
        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=px(7, 0))
        ttk.Label(footer, text="原文件保留 · 成品校验后提交 · 已有成品校验后跳过 · 双击结果查看详情", style="Muted.TLabel").pack(side="left")
        ttk.Button(footer, text="日志与任务报告", command=lambda: self.open_folder(ROOT / "logs")).pack(side="right")

    def service_options(self, parent, *, card=False):
        frame = ttk.Frame(parent, style="Card.TFrame" if card else "TFrame")
        for key, label in SERVICE_OPTIONS.items():
            if key == "auto_open_service_on_startup":
                continue
            widget = ttk.Checkbutton(frame, text=label, variable=self.service_vars[key],
                                     style="Card.TCheckbutton" if card else "TCheckbutton")
            widget.pack(anchor="w")
            self.service_checkboxes.append(widget)
        return frame

    def read_settings(self):
        data = {key: variable.get().strip() for key, variable in self.vars.items()}
        data["workers"] = int(data["workers"])
        data.update({key: var.get() for key, var in self.service_vars.items()})
        return dataclasses.replace(self.settings, **data)

    def save_settings(self):
        try:
            settings = self.read_settings()
            settings.check()
            settings.save()
            self.settings = settings
            self.append_log("设置已保存")
            self.phase.set("设置已保存")
        except Exception as exc:
            messagebox.showerror("设置检查", redact(str(exc)), parent=self.root)

    def browse_library(self):
        value = filedialog.askdirectory(title="选择音乐库目录")
        if value:
            self.vars["output"].set(value)

    def choose_source_folder(self):
        value = filedialog.askdirectory(title="选择已有无损音频目录")
        if value:
            self.source_folder.set(value)
            self.source_mode.set("folder")

    def choose_files(self):
        values = filedialog.askopenfilenames(title="选择音频文件", filetypes=[("音频文件", "*.m4a *.flac *.wav *.wv *.ape *.aif *.aiff *.alac *.mp3 *.aac *.ogg *.opus"), ("所有文件", "*.*")])
        if values:
            self.file_selection = [Path(value) for value in values]
            self.source_mode.set("files")
            self.selection_label.configure(text=f"已选 {len(values)} 个文件")

    def refresh_service(self):
        if self.interactive:
            self.show_service_ports(service_status())
            self.log_service(self.service.get())

    @staticmethod
    def has_existing_service():
        # Read installation hints only. Opening a local page must never contact Docker.
        from mac_docker_setup import find_cli
        from mac_service import read_state
        try:
            return bool(read_state() and (ROOT / "service-runtime/account").is_dir() and find_cli())
        except (OSError, ValueError, TypeError, AttributeError):
            return False

    def set_service_environment_prepared(self, prepared):
        self.service_environment_prepared = prepared
        if self.service_state in ("ready", "partial"):
            label = "查看服务状态"
        else:
            label = "打开解密服务" if prepared else "一键准备下载环境"
        self.service_action_text.set(label)
        self.update_service_button_state()

    def update_service_button_state(self):
        can_open = self.controls_enabled or self.service_state in ("ready", "partial")
        for name in ("service_button", "settings_service_button", "queue_service_button"):
            button = getattr(self, name, None)
            if button is not None:
                button.configure(state="normal" if can_open else "disabled")

    def service_action(self):
        if self.service_state in ("ready", "partial"):
            from mac_service_window import show_status
            show_status(self.root, port_state=self.service_port_state)
        elif self.controls_enabled:
            self.open_service()

    def show_service_ports(self, ports):
        self.service_port_state = dict(ports)
        if ports and all(ports.values()):
            state, detail, symbol, style = "ready", "下载服务已就绪", "✓", "Ready.Service.TLabel"
        elif any(ports.values()):
            state, detail, symbol, style = "partial", "仅一个端口已就绪", "!", "Partial.Service.TLabel"
        else:
            state, detail, symbol, style = "offline", "下载服务尚未启动", "○", "Idle.Service.TLabel"
        self.service_state = state
        self.service.set(detail)
        if hasattr(self, "service_dot"):
            self.service_dot.configure(text=symbol, style=style)
            self.service_status_label.configure(style=style)
        self.set_service_environment_prepared(state == "ready" or self.has_existing_service())

    def log_service(self, text):
        getattr(self, "append_service_log", self.append_log)(text)

    def smoke_download_environment(self):
        """Exercise the installed app's real Tk controls without starting a setup job."""
        import tempfile
        from mac_docker_setup import copy_command

        dialog = DownloadEnvironmentDialog(self.root, require_confirmation=True)
        example = Path(tempfile.gettempdir()) / "测试 'Apple Silicon' Docker.dmg"
        dialog.choose_button.configure(command=lambda: dialog.choose_installer(lambda **_: str(example)))
        try:
            old_text = self.root.clipboard_get()
        except tk.TclError:
            old_text = None
        failures = []

        def exercise():
            try:
                if self.service_button.cget("text") != self.service_action_text.get() or dialog.primary.instate(["disabled"]):
                    raise RuntimeError("服务入口状态异常或准备按钮不可用")
                dialog.copy_button.invoke()
                if self.root.clipboard_get() != copy_command():
                    raise RuntimeError("在线安装命令复制失败")
                dialog.choose_button.invoke()
                dialog.copy_button.invoke()
                if dialog.installer_dmg != example or self.root.clipboard_get() != copy_command(example):
                    raise RuntimeError("本地 DMG 选择或命令复制失败")
                dialog.online_button.invoke()
                dialog.copy_button.invoke()
                if dialog.installer_dmg is not None or self.root.clipboard_get() != copy_command():
                    raise RuntimeError("未能切换回在线安装")
            except Exception as exc:
                failures.append(exc)
            finally:
                dialog.cancel()

        dialog.window.after_idle(exercise)
        try:
            if dialog.run() or not dialog.cancel_event.is_set() or dialog.window.winfo_exists():
                raise RuntimeError("准备窗口取消后未正常关闭")
            if failures:
                raise failures[0]
        finally:
            self.root.clipboard_clear()
            if old_text is not None:
                self.root.clipboard_append(old_text)

    def open_service(self, *, require_confirmation=False):
        if self.closing or not self.interactive:
            return False
        if self.setup_dialog is not None:
            self.setup_dialog.window.lift()
            return False
        try:
            ports = service_status()
            if all(ports.values()):
                self.log_service("端口已就绪，继续使用现有服务。")
                self.show_service_ports(ports)
                return True
            if self.service_started_by_app and self.service_session.exists():
                return True
            if any(ports.values()):
                raise ValueError("只有一个服务端口就绪，请先检查已有服务")
            self.setup_dialog = DownloadEnvironmentDialog(self.root, require_confirmation=require_confirmation)
            self.setup_dialog.on_progress = self.log_service
            try:
                if not self.setup_dialog.run():
                    return False
            finally:
                self.setup_dialog = None
            if self.closing:
                return False
            ports = service_status()
            if all(ports.values()):
                self.show_service_ports(ports)
                return True
            if any(ports.values()):
                raise ValueError("只有一个服务端口就绪，请先检查已有服务")
            from mac_runtime import launch_service
            session = ROOT / "service-runtime" / ("launch-" + uuid.uuid4().hex)
            session.parent.mkdir(parents=True, exist_ok=True)
            session.touch(exist_ok=False)
            try:
                self.service_process = launch_service(session.name)
            except OSError:
                session.unlink(missing_ok=True)
                session.with_suffix(".command").unlink(missing_ok=True)
                raise
            self.service_session = session
            self.service_started_by_app = True
            self.service.set("已打开登录终端，等待服务就绪")
            self.log_service("下载环境已准备。请在终端中登录 Apple Music。")
            return True
        except Exception as exc:
            messagebox.showerror("启动解密服务", str(exc), parent=self.root)
            return False

    def get_presets(self):
        if self.mode.get() == "active":
            return (self.studio_profile(),)
        return {"both": ("flac", "aac"), "flac": ("flac",), "aac": ("aac",), "none": ()}[self.mode.get()]

    def studio_profile(self):
        profile = resolve_profile(self.settings.active_transcode_preset, self.settings.transcode_presets)
        return dataclasses.replace(profile, dsp=DspOptions.from_settings(self.settings))

    def start_download(self):
        if not self.interactive or self.busy or getattr(self, "tagging_busy", False):
            return
        try:
            links = parse_links(self.links.get("1.0", "end"))
            settings = self.read_settings()
            settings.check(download=True)
            presets = self.get_presets()
            ports = service_status()
            self.show_service_ports(ports)
            wait = not all(ports.values())
            if wait and not self.open_service(require_confirmation=not settings.auto_open_service_before_download):
                return
            def work(pipe):
                if wait:
                    if not pipe.wait_for_service():
                        return
                    self.events.put(("service_ports", {10020: True, 20020: True}))
                pipe.download(links, presets)
            self.start(settings, work, downloading=True)
        except Exception as exc:
            messagebox.showerror("下载任务", str(exc), parent=self.root)

    def start_convert(self):
        try:
            settings = self.read_settings()
            settings.check()
            presets = (self.studio_profile(),) if hasattr(self, "studio_mode") else self.get_presets()
            if not presets:
                raise ValueError("本地转码请先选择 FLAC 或 AAC 输出方案")
            if hasattr(self, "studio_mode") and self.studio_mode.get() == "cue":
                sheet = self.cue_sheet
                if sheet is None:
                    raise ValueError("请先选择 CUE 文件并检查音轨预览")
                profile = presets[0]
                folder = settings.effective_transcode_output / profile.folder / sheet.path.stem
                def work(pipe):
                    split_cue(sheet, folder, profile, pipeline=pipe)
            elif self.source_mode.get() == "folder":
                source_root = Path(self.source_folder.get().strip()).resolve()
                # Scanning can be expensive; perform it in the worker below.
                def work(pipe):
                    files = scan_folder(source_root, settings.effective_transcode_output)
                    pipe.log(f"扫描完成：{len(files)} 个音频文件")
                    pipe.convert(files, source_root, presets)
            else:
                files = list(self.file_selection)
                if not files:
                    raise ValueError("请先选择音频文件")
                source_root = Path(os.path.commonpath([str(path.parent) for path in files]))
                def work(pipe):
                    pipe.convert(files, source_root, presets)
            self.start(settings, work)
        except Exception as exc:
            messagebox.showerror("本地转码", str(exc), parent=self.root)

    def close_download_service(self, pipe):
        external = "解密服务为外部已有实例，保留运行未自动关闭"
        if not self.service_started_by_app:
            pipe.log(external)
            return
        process = self.service_process
        from mac_service import stop_session
        stopped = stop_session(self.service_session)
        if process is not None and process.poll() is None:
            process.terminate()
        self.service_process = None
        self.service_started_by_app = False
        self.service_session = None
        detail = "已按设置自动关闭独立解密服务" if stopped else external
        if stopped:
            self.events.put(("service_ports", {10020: False, 20020: False}))
        pipe.log(detail)
        self.events.put(("service_log", detail))

    def start(self, settings, work, downloading=False, *, pipeline=None, pending=()) -> bool:
        if self.closing or self.busy:
            return False
        try:
            settings.save()
        except OSError as exc:
            detail = f"任务未启动：保存设置失败，{redact(str(exc))}"
            if pipeline is not None:
                for item in pending:
                    pipeline.record_failed_download(item, detail)
            self.progress.stop()
            self.stop_button.configure(state="disabled")
            self.set_controls(True)
            self.phase.set(detail)
            self.append_log(detail)
            messagebox.showerror("任务未启动", detail, parent=self.root)
            return False
        self.settings = settings
        self.pipeline = pipeline or Pipeline(settings, lambda kind, value: self.events.put((kind, value)))
        if downloading and getattr(self, "extensions", None) is not None:
            from mac_vault import KeychainUnavailable
            self.pipeline.on_archived = None
            try:
                if getattr(self.extensions, "keychain_issue", "") or getattr(self.extensions, "starting", False):
                    self.append_log("Navidrome 尚未就绪，请到扩展中心查看。本次仅在本地归档。")
                else:
                    self.pipeline.on_archived = self.extensions.store.on_archive(settings.output)
            except KeychainUnavailable:
                self.append_log("本次无法自动读取 Navidrome 钥匙串记录，仍会在本地归档。"
                                "完成后可从音乐库手动发送 FLAC。")
            except Exception:
                self.append_log("扩展未就绪，仍会完成本地归档。")
        self.busy = True
        self.completed = self.total = 0
        self.tree.delete(*self.tree.get_children())
        self.row_results.clear()
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(15)
        self.phase.set("正在下载；停止将在当前链接完成后生效" if downloading else "正在扫描并校验源音频…")
        self.set_controls(False)
        self.stop_button.configure(state="normal", text="当前链接完成后停止" if downloading else "完成当前曲目后停止")
        destination = settings.output if downloading else settings.effective_transcode_output
        self.append_log(f"任务 {self.pipeline.id} 开始。输出目录：{destination}")

        def worker():
            def log_error(message):
                try:
                    self.pipeline.log(message)
                except OSError:
                    self.events.put(("log", redact(message)))

            fatal = ""
            try:
                work(self.pipeline)
            except Exception as exc:
                fatal = str(exc)
                log_error("任务错误：" + fatal)
            finally:
                if downloading and settings.auto_close_service_after_download:
                    try:
                        self.close_download_service(self.pipeline)
                    except Exception as exc:
                        log_error(f"自动关闭解密服务失败：{exc}")
                try:
                    report = self.pipeline.finish(fatal)
                    self.events.put(("done", report))
                except Exception as exc:
                    # Redact each cause independently so one sensitive error cannot hide the other.
                    report = self.pipeline.report_snapshot(fatal)
                    detail = f"无法写入报告：{redact(str(exc))}"
                    report["fatal"] = "；".join(filter(None, (report["fatal"], detail)))
                    report["report_write_failed"] = True
                    self.events.put(("done", report))
        try:
            self.start_ui_worker(worker)
        except RuntimeError:
            # No worker will send completion. Keep queue updates ahead of done.
            fatal = "任务线程未能启动，请稍后重试"
            for item in pending:
                self.pipeline.record_failed_download(item, fatal)
            if downloading and getattr(self, 'service_started_by_app', False):
                fatal += "。本应用启动的下载服务仍在运行"
            report = self.pipeline.report_snapshot(fatal)
            report['start_failed'] = True
            self.events.put(('done', report))
            return False
        return True

    def start_ui_worker(self, target):
        """Track work started from the Tk thread, including short-lived media subprocesses."""
        if self.closing:
            return None
        self.ui_workers = {thread for thread in self.ui_workers if thread.is_alive()}
        worker = threading.Thread(target=target, daemon=False)
        worker.start()
        self.ui_workers.add(worker)
        return worker

    def set_controls(self, enabled):
        enabled = enabled and not self.closing
        self.controls_enabled = enabled
        state = "normal" if enabled else "disabled"
        for widget in (self.download_button, self.convert_button, self.save_button, *self.service_checkboxes, *self.preset_buttons):
            widget.configure(state=state)
        self.update_service_button_state()
        # Settings widgets remain readable; edits apply only to the next task.

    def request_stop(self):
        pipe = self.pipeline
        if not self.busy or pipe is None:
            return
        if not pipe.stop.is_set() or self.closing:
            pipe.stop.set()
            self.phase.set("正在安全停止：等待进行中的下载链接／曲目完成，后续任务不再开始")
            self.stop_button.configure(state="disabled" if self.closing else "normal", text="立即强制停止…")
        elif messagebox.askyesno("强制停止任务", "立即终止本次任务的工具进程？当前曲目可能需要重做。",
                                 parent=self.root, default="no"):
            # The modal confirmation can run timers and complete the old job.
            if self.busy and self.pipeline is pipe and not self.closing:
                pipe.force_stop()
                self.stop_button.configure(state="disabled")
                self.phase.set("正在强制停止本次任务…")

    def append_log(self, text):
        self.log_view.configure(state="normal")
        try:
            stamp = datetime.now().strftime("%H:%M:%S")
            self.log_view.insert("end", "".join(f"[{stamp}] {line}\n" for line in (text.splitlines() or [""])))
            if int(self.log_view.index("end-1c").split(".")[0]) > 1500:
                self.log_view.delete("1.0", "300.0")
            if not getattr(self, "log_scroll_paused", False):
                self.log_view.see("end")
        finally:
            self.log_view.configure(state="disabled")

    def toggle_log_scroll(self):
        self.log_scroll_paused = not self.log_scroll_paused
        self.log_scroll_button.configure(text="恢复自动滚动" if self.log_scroll_paused else "暂停自动滚动")
        if not self.log_scroll_paused:
            self.log_view.see("end")

    def copy_task_log(self):
        text = self.log_view.get("1.0", "end-1c")
        self.copy_lines((text,), "已复制任务日志")

    def drain_events(self, events, handle):
        for _ in range(250):
            try:
                event = events.get_nowait()
            except queue.Empty:
                break
            try:
                handle(*event)
            except Exception as exc:
                self.root.report_callback_exception(type(exc), exc, exc.__traceback__)

    def poll(self):
        closed = False
        try:
            self.drain_events(self.events, self.handle_event)
            closed = self.closing and self.finish_close()
        finally:
            if not closed:
                try:
                    if self.root.winfo_exists():
                        delay = 100
                        if not (self.closing or self.busy or getattr(self, 'preparing_download', False)):
                            if self.root.state() in ('iconic', 'withdrawn'):
                                delay = 500
                        self.root.after(delay, self.poll)
                except tk.TclError:
                    pass

    def handle_event(self, kind, value):
        if kind == "log":
            self.append_log(value)
        elif kind == "service_log":
            getattr(self, "append_service_log", self.append_log)(value)
        elif kind == "service_ports":
            self.show_service_ports(value)
        elif kind == "exit_cleanup":
            self.exit_cleanup_running = False
            if value:
                self.close_failed(value)
            else:
                self.service_session = self.service_process = None
                self.service_started_by_app = False
        elif kind == "queue_item" and hasattr(self, "update_queue_row"):
            self.update_queue_row(value)
        elif kind == "result_updated":
            for row, old in self.row_results.items():
                if (old["source"], old["preset"]) == (value["source"], value["preset"]):
                    self.row_results[row] = value
                    self.tree.item(row, values=(Path(value["output"] or value["source"]).name, value["preset"].upper(),
                                   value["status"], value["detail"]), tags=status_tags(value["status"]))
                    break
        elif kind == "phase":
            if not (self.busy and self.pipeline and self.pipeline.stop.is_set()):
                self.phase.set(value)
        elif kind == "stage" and value in STOP_LABELS and self.busy and not self.pipeline.stop.is_set():
            self.stop_button.configure(text=STOP_LABELS[value])
        elif kind == "download_progress":
            name = value.get("name", "")
            number = value.get("track_num", value.get("tracknum", ""))
            count = value.get("total_tracks", value.get("totaltracks", ""))
            quality = value.get("streamgroup", value.get("codec", "ALAC"))
            if name and not self.pipeline.stop.is_set():
                self.phase.set(f"下载 {number}/{count} · {name} · {quality}")
        elif kind == "total":
            self.total = value
            self.progress.stop()
            self.progress.configure(mode="determinate", maximum=max(1, value), value=self.completed)
        elif kind == "result":
            self.completed += 1
            item = self.tree.insert("", "end", values=(Path(value["source"]).name, value["preset"].upper(), value["status"], value["detail"]), tags=status_tags(value["status"]))
            self.row_results[item] = value
            self.tree.see(item)
            self.progress.configure(value=self.completed)
            if not (self.busy and self.pipeline and self.pipeline.stop.is_set()):
                progress = f"{self.completed}/{self.total}" if self.total else str(self.completed)
                self.phase.set(f"已处理 {progress} 个输出")
        elif kind == "done":
            self.busy = False
            self.last_report = value
            self.progress.stop()
            self.progress.configure(mode="determinate", maximum=max(1, self.total), value=self.completed)
            self.set_controls(True)
            self.stop_button.configure(state="disabled")
            summary = completion_summary(value)
            self.phase.set(summary)
            self.append_log(summary)
            if not value.get("report_write_failed") and not value.get("start_failed"):
                self.append_log(f"详细报告：{self.pipeline.report_path}")
            if value.get("fatal") and not self.closing:
                messagebox.showerror("任务未完成", value["fatal"], parent=self.root)

    def show_result(self, _event=None):
        selected = self.tree.selection()
        if selected:
            self.show_result_by_id(selected[0])

    def show_result_by_id(self, iid):
        result = self.row_results.get(iid)
        if result:
            messagebox.showinfo("曲目结果", f"源文件：{result['source']}\n\n输出：{result['output']}\n\n{result['status']}\n{result['detail']}", parent=self.root)

    def open_folder(self, path):
        try:
            open_folder(path)
        except Exception as exc:
            messagebox.showerror("打开目录", str(exc), parent=self.root)

    def reveal_in_explorer(self, path):
        try:
            reveal_in_explorer(path)
        except OSError as exc:
            messagebox.showerror("打开所在文件夹", str(exc), parent=self.root)

    def copy_lines(self, lines, notice="已复制到剪贴板"):
        text = "\n".join(map(str, lines))
        if text:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            if notice:
                self.phase.set(notice)

    def copy_folders(self, paths):
        self.copy_lines(containing_folders(paths), "已复制所在文件夹路径")

    def open_output(self):
        value = self.vars["output"].get().strip()
        if value:
            self.open_folder(Path(value))

    def close(self):
        if self.closing:
            return
        tools = getattr(getattr(self, "extensions", None), "tools_window", None)
        if tools and tools.busy:
            tools.top.lift()
            tools.status("扩展任务仍在运行，请等待完成或取消后再退出。", True)
            return
        if self.busy and not messagebox.askyesno("安全退出", "任务还在进行。完成进行中的曲目或下载链接后停止并退出？", parent=self.root):
            return
        self.closing = True
        self.title_before_close = self.root.title()
        self.root.title("音乐工作台 · 正在安全退出…")
        self.phase.set("正在结束工作台任务…")
        self.set_controls(False)
        if self.busy:
            self.request_stop()
        if self.setup_dialog is not None:
            self.setup_dialog.cancel()
        try:
            self.cancel_page_work()
        except Exception as exc:
            self.close_failed(str(exc))
            return
        self.finish_close()

    def close_failed(self, detail):
        if getattr(self, "update_helper", None):
            self.update_helper.stdin.close()
            self.update_helper = None
        self.closing = False
        self.root.title(self.title_before_close)
        self.phase.set("退出未完成，请再次关闭窗口以重试")
        self.set_controls(not self.busy and not getattr(self, "tagging_busy", False))
        messagebox.showerror("安全退出未完成", detail + "\n请再次关闭窗口以重试。", parent=self.root)

    def cancel_page_work(self):
        pass

    def finish_close(self):
        if (self.busy or self.setup_dialog is not None or getattr(self, "tagging_busy", False)
                or getattr(self, "preparing_download", False) or self.exit_cleanup_running
                or any(thread.is_alive() for thread in self.ui_workers)):
            return False
        if self.service_started_by_app and self.service_session is not None:
            session = self.service_session
            launcher = self.service_process
            self.exit_cleanup_running = True
            self.phase.set("正在关闭本次启动的下载服务…")
            def cleanup():
                try:
                    from mac_service import stop_session
                    stop_session(session)
                    if launcher is not None:
                        launcher.wait(timeout=10)
                except Exception as exc:
                    self.events.put(("exit_cleanup", str(exc) or type(exc).__name__))
                else:
                    self.events.put(("exit_cleanup", ""))
            threading.Thread(target=cleanup, daemon=False).start()
            return False
        for timer in self.root.tk.call("after", "info"):
            self.root.tk.call("after", "cancel", timer)
        self.root.destroy()
        return True


def main():
    from apple_music_ui import main as open_workbench
    open_workbench()


if __name__ == "__main__":
    main()
