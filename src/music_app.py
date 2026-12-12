"""Chinese desktop front end for the local music pipeline."""
from __future__ import annotations

import ctypes
from datetime import datetime
import dataclasses
import json
from ctypes import wintypes
import math
import os
import queue
import subprocess
import sys
import threading
import uuid
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

from music_core import STOP_LABELS, redact, status_tags, SERVICE_OPTIONS, ROOT, Pipeline, Settings, parse_links, scan_folder, service_status
from freac_engine import DspOptions, resolve_profile, split_cue
import service_manager
from service_manager import inspect_environment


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


def _explorer_select_command(path):
    return f'explorer.exe /select,"{Path(path).resolve()}"'


def _win32_open_and_select(target: Path) -> bool:
    try:
        ole = ctypes.windll.ole32
        shell = ctypes.windll.shell32
        ole.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        ole.CoInitializeEx.restype = ctypes.c_long
        ole.CoUninitialize.argtypes = []
        ole.CoUninitialize.restype = None
        shell.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
        shell.ILCreateFromPathW.restype = ctypes.c_void_p
        shell.SHOpenFolderAndSelectItems.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        shell.SHOpenFolderAndSelectItems.restype = ctypes.c_long
        shell.ILFree.argtypes = [ctypes.c_void_p]
        shell.ILFree.restype = None
        hr = ole.CoInitializeEx(None, 2) & 0xffffffff
        if hr not in (0, 1, 0x80010106):
            return False
        try:
            pidl = shell.ILCreateFromPathW(str(target))
            if not pidl:
                return False
            try:
                return shell.SHOpenFolderAndSelectItems(pidl, 0, None, 0) == 0
            finally:
                shell.ILFree(pidl)
        finally:
            if hr in (0, 1):
                ole.CoUninitialize()
    except (AttributeError, OSError):
        return False


def containing_folders(paths) -> list[str]:
    folders = (p if p.is_dir() else p.parent for p in map(Path, paths))
    return [str(folder) for folder in dict.fromkeys(folders)]


def open_folder(path):
    folder = Path(path)
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(folder))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])


def reveal_in_explorer(path):
    target = Path(path).resolve()
    if target.is_dir():
        open_folder(target)
    elif target.is_file() and sys.platform == "win32":
        if not _win32_open_and_select(target):
            subprocess.Popen(_explorer_select_command(target))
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
    return menu


def focused_selection(tree):
    rows = list(tree.selection())
    focus = tree.focus()
    if focus in rows:
        rows.remove(focus)
        rows.insert(0, focus)
    return rows


def enable_windows_dpi_awareness():
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    for context in (-4, -3):
        try:
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(context)):
                return
        except (AttributeError, OSError):
            pass
    for awareness in (2, 1):
        try:
            if ctypes.windll.shcore.SetProcessDpiAwareness(awareness) == 0:
                return
        except (AttributeError, OSError):
            pass
    try:
        user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def window_dpi_scale(root):
    try:
        override = float(os.environ.get("AMDL_DPI_SCALE", "0"))
        if math.isfinite(override) and override > 0:
            return override
    except ValueError:
        pass
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        try:
            dpi = user32.GetDpiForWindow(wintypes.HWND(root.winfo_id()))
        except (AttributeError, OSError):
            dpi = 0
        if not dpi:
            try:
                dpi = user32.GetDpiForSystem()
            except (AttributeError, OSError):
                pass
        if dpi:
            return max(1.0, dpi / 96)
    return max(1.0, root.winfo_fpixels("1i") / 96)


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
        self.last_report = None
        self.service_process = None
        self.service_started_by_app = False
        self.service_session = None
        self.login_stage = ""
        self.pending_otp = None
        self.last_otp_id = 0
        self.otp_dialog = None
        self.service_checking = False
        self.service_action = None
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
                     for name in ("amdl_root", "freac", "output", "workers", "storefront")}
        self.phase = tk.StringVar(value="就绪 · 粘贴链接下载，或选择已有音频转码")
        self.service = tk.StringVar(value="等待检查")
        self.service_vars = {key: tk.BooleanVar(root, value=getattr(self.settings, key))
                             for key in SERVICE_OPTIONS}
        self.service_checkboxes = []
        self._style()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self.poll)
        self.startup_open_pending = interactive and self.settings.auto_open_service_on_startup

    def px(self, value, *rest):
        if rest:
            return tuple(self.px(v) for v in (value, *rest))
        return round(value * self.dpi_scale)

    def size_window(self, window, width, height, minimum=None):
        left = top = 0
        available_w, available_h = window.winfo_screenwidth(), window.winfo_screenheight()
        if sys.platform == "win32":
            area = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0):
                left, top = area.left, area.top
                available_w, available_h = area.right - area.left, area.bottom - area.top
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
        self.root.tk.call("tk", "scaling", self.dpi_scale * 96 / 72)
        self.size_window(self.root, 1220, 780, minimum=(1040, 700))
        self._widget_styles()

    def _widget_styles(self):
        px = self.px
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10), background="#f3f6f8", foreground="#263849")
        style.configure("TNotebook", borderwidth=0)
        style.configure("TNotebook.Tab", padding=px(18, 9))
        style.configure("TButton", padding=px(12, 7))
        style.configure("Accent.TButton", background="#007f75", foreground="white", font=("Microsoft YaHei UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#00695f"), ("disabled", "#b9c8c9")])
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 22, "bold"))
        style.configure("Muted.TLabel", foreground="#5c7080", font=("Microsoft YaHei UI", 9))
        style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("Treeview", background="white", fieldbackground="white", rowheight=px(27))
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"), padding=px(5))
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
        self.service_button = ttk.Button(service_row, text="打开解密服务窗口", command=self.open_service)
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
        self.links = scrolledtext.ScrolledText(download_tab, height=4, wrap="word", font=("Segoe UI", 10), relief="flat", padx=px(8), pady=px(7))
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
        ttk.Label(convert_tab, text="保留原目录层级、文件名和内嵌标签／封面；同名 LRC 随成品复制。有损输入会跳过。", style="Muted.TLabel").pack(anchor="w", pady=px(10, 0))

        for index, (label, key) in enumerate((("AMDL 安装目录", "amdl_root"), ("freaccmd.exe", "freac"), ("音乐库输出目录", "output"))):
            ttk.Label(settings_tab, text=label).grid(row=index, column=0, sticky="w", padx=px(0, 10), pady=px(4))
            ttk.Entry(settings_tab, textvariable=self.vars[key]).grid(row=index, column=1, sticky="ew", pady=px(4))
            ttk.Button(settings_tab, text="浏览…", command=lambda k=key: self.browse_setting(k)).grid(row=index, column=2, padx=px(8, 0), pady=px(4))
        settings_tab.columnconfigure(1, weight=1)
        options = ttk.Frame(settings_tab)
        options.grid(row=3, column=0, columnspan=3, sticky="ew", pady=px(9, 0))
        ttk.Label(options, text="并行曲目数").pack(side="left")
        ttk.Spinbox(options, from_=1, to=10, width=4, textvariable=self.vars["workers"]).pack(side="left", padx=px(8, 18))
        ttk.Label(options, text="AMDL 商店地区").pack(side="left")
        ttk.Entry(options, width=5, textvariable=self.vars["storefront"]).pack(side="left", padx=px(8))
        self.save_button = ttk.Button(options, text="保存并检查路径", command=self.save_settings)
        self.save_button.pack(side="right")
        ttk.Label(settings_tab, text="地区应与账号对应。原 AMDL 的 config.yaml 继续生效；输出目录由本工具指定。", style="Muted.TLabel").grid(row=4, column=0, columnspan=3, sticky="w", pady=px(8, 0))

        self.service_options(settings_tab).grid(row=5, column=0, columnspan=3, sticky="w")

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
        self.log_view = scrolledtext.ScrolledText(outer, height=6, wrap="word", font=("Microsoft YaHei UI", 9), background="#eaf0f4", relief="flat", padx=px(8), pady=px(7), state="disabled")
        self.log_view.pack(fill="x")
        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=px(7, 0))
        ttk.Label(footer, text="原文件保留 · 成品校验后提交 · 已有成品校验后跳过 · 双击结果查看详情", style="Muted.TLabel").pack(side="left")
        ttk.Button(footer, text="日志与任务报告", command=lambda: self.open_folder(ROOT / "logs")).pack(side="right")

    def service_options(self, parent, *, card=False):
        frame = ttk.Frame(parent, style="Card.TFrame" if card else "TFrame")
        for key, label in SERVICE_OPTIONS.items():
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
            self.append_log("设置已保存，fre:ac 和 FFmpeg 路径均可用")
            self.phase.set("设置已保存，路径检查通过")
        except Exception as exc:
            messagebox.showerror("设置检查", redact(str(exc)), parent=self.root)

    def browse_setting(self, key):
        if key == "freac":
            value = filedialog.askopenfilename(title="选择 freaccmd.exe", filetypes=[("程序", "freaccmd.exe")])
        else:
            value = filedialog.askdirectory(title="选择 AMDL 安装目录" if key == "amdl_root" else "选择音乐库目录")
        if value:
            self.vars[key].set(value)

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
        self.startup_open_pending = False
        if not self.interactive or self.service_checking:
            return
        self.service_checking = True

        def check():
            self.events.put(("service", inspect_environment(ROOT)))
        threading.Thread(target=check, daemon=True).start()

    def open_service(self, action="open"):
        if not self.interactive:
            return
        self.startup_open_pending = False
        self.service_action = action
        self.refresh_service()

    def display_login(self, stage):
        labels = {
            "starting": ("正在启动登录服务", "查看登录进度"),
            "credentials": ("等待输入 Apple ID 和密码", "查看登录进度"),
            "checking": ("正在验证登录信息", "查看登录进度"),
            "otp": ("等待输入 Apple 验证码", "输入验证码"),
            "submitted": ("验证码已提交，等待登录结果", "查看登录进度"),
            "ready": ("服务运行中", "查看服务状态"),
            "cancelled": ("已取消登录", "重新登录"),
            "stopped": ("服务已停止", "打开解密服务"),
            "failed": ("登录未完成，请查看服务日志", "重试登录"),
        }
        changed = self.login_stage != stage
        self.login_stage = stage
        if stage != "otp":
            self.pending_otp = None
        description, button = labels[stage]
        if changed:
            getattr(self, "append_service_log", self.append_log)(description)
        self.service.set("解密服务：" + description)
        self.service_button.configure(text=button)
        if hasattr(self, "code_button"):
            self.code_button.configure(state="normal" if stage == "otp" else "disabled")

    def show_service_login(self):
        if self.pending_otp is not None:
            self.open_code_dialog(self.service_process, self.pending_otp)

    def service_checked(self, result):
        self.service_checking = False
        action, self.service_action = self.service_action, None
        status = result["status"]
        labels = {
            "running": ("服务运行中", "查看服务状态"),
            "port_conflict": ("仅一个服务端口被占用，请检查 10020 和 20020", "检查端口"),
            "state_error": ("服务状态异常", "查看详情"),
            "distro_ready": ("离线环境已就绪，等待登录", "打开解密服务"),
            "wsl_ready": ("WSL 已就绪，可导入离线镜像", "打开解密服务"),
            "wsl_missing": ("需启用 WSL1", "启用 WSL1"),
        }
        description, button = labels[status]
        helper_alive = self.service_process is not None and self.service_process.poll() is None
        if status == "running" and self.service_started_by_app:
            self.display_login("ready")
        elif (status in ("distro_ready", "wsl_ready", "port_conflict") and self.login_stage not in ("", "ready") and
              (helper_alive or self.login_stage in ("failed", "cancelled", "stopped"))):
            self.display_login(self.login_stage)
        else:
            self.service.set("解密服务：" + description)
            self.service_button.configure(text=button)
        if not action:
            if self.startup_open_pending:
                self.startup_open_pending = False
                if status != "running" and not self.busy:
                    self.open_service()
            return
        if not self.interactive or self.busy or getattr(self, "tagging_busy", False):
            return
        if status == "running":
            if action in ("download", "auto_download"):
                self.download_ready()
            else:
                self.append_log(description)
            return
        try:
            if (action in ("download", "auto_download") and self.service_started_by_app and helper_alive
                    and status in ("port_conflict", "wsl_ready", "distro_ready")):
                self.download_ready(wait=True)
                return
            if helper_alive:
                self.show_service_login()
                return
            if status in ("port_conflict", "state_error"):
                raise ValueError(result.get("detail", description))
            if action == "download" and status != "wsl_missing":
                if not messagebox.askyesno("打开解密服务", "下载需要解密服务。现在启动服务？"
                                           "登录成功后将自动开始下载。", parent=self.root):
                    return
            helper = ROOT / "service-tools/ServiceManager.exe"
            if getattr(sys, "frozen", False):
                if not helper.is_file():
                    raise ValueError("安装包缺少 ServiceManager.exe，请重新完整解压")
                command = [str(helper)]
            else:
                command = [sys.executable, str(Path(__file__).with_name("service_manager.py"))]
            command.append("--embedded")
            if status == "wsl_missing":
                if not messagebox.askyesno("启用 WSL1", "现在以管理员权限启用 WSL1？"
                                           "如需重启，将提示你保存工作并手动重启 Windows。",
                                           parent=self.root):
                    return
                command.extend(["--enable-wsl", "--gui"])
            else:
                command.append("--start")
                if self.login_stage == "failed" and action == "open":
                    command.append("--relogin")
            session = uuid.uuid4().hex
            self.service_process = subprocess.Popen(command, cwd=ROOT,
                env=dict(os.environ, MUSIC_WORKBENCH_ROOT=str(ROOT), MUSIC_WORKBENCH_SESSION=session,
                         MW_EMBEDDED="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                encoding="utf-8", errors="replace", bufsize=1, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.service_started_by_app = status != "wsl_missing"
            self.service_session = session
            self.last_otp_id = 0
            self.pending_otp = None
            if self.service_started_by_app:
                self.display_login("starting")
            self.read_service_output(self.service_process)
            if action in ("download", "auto_download") and self.service_started_by_app:
                self.download_ready(wait=True)
            else:
                self.append_log("已打开服务进程，可在「下载与任务」查看登录进度。")
            self.root.after(3000, self.monitor_service)
        except Exception as exc:
            messagebox.showerror("启动解密服务", str(exc), parent=self.root)

    def monitor_service(self):
        self.refresh_service()
        if self.service_process is not None and self.service_process.poll() is None:
            self.root.after(5000, self.monitor_service)

    def read_service_output(self, process):
        def read():
            with process.stdout:
                for line in process.stdout:
                    line = line.rstrip("\r\n")
                    if line.startswith(service_manager.PROMPT):
                        try:
                            prompt = json.loads(line[len(service_manager.PROMPT):])
                            self.events.put(("service_prompt", (process, prompt)))
                        except ValueError:
                            pass
                    else:
                        self.events.put(("service_log", line.removeprefix(service_manager.SERVICE_LOG)))
            self.events.put(("service_exit", (process, process.wait())))
            process.stdin.close()
        threading.Thread(target=read, daemon=True).start()

    def service_exited(self, process, code):
        if process is not self.service_process:
            return
        getattr(self, "append_service_log", self.append_log)(f"服务进程已退出（{code}）")
        if self.service_started_by_app:
            if self.login_stage == "ready":
                self.display_login("stopped")
            elif self.login_stage != "cancelled":
                self.display_login("failed")
                self.phase.set(f"登录未完成（退出码 {code}）。请查看服务日志，或在设置中更新已保存的账号后重试。")
        self.refresh_service()

    def current_helper(self, process):
        return self.interactive and process is not None and process is self.service_process and process.poll() is None

    def reply_to_service(self, process, response):
        if not self.current_helper(process):
            return False
        try:
            process.stdin.write(json.dumps(response) + "\n")
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            self.phase.set("服务已退出")
            return False

    def service_prompt(self, process, prompt):
        if not self.current_helper(process):
            return
        kind = prompt.get("kind")
        if kind == "credentials":
            self.display_login("credentials")
            user = simpledialog.askstring("Apple Music 登录", "Apple ID", parent=self.root)
            password = (simpledialog.askstring("Apple Music 登录", "密码", show="●", parent=self.root)
                        if user and self.current_helper(process) else None)
            response = {"apple_id": user, "password": password} if password else {"cancel": True}
            if self.reply_to_service(process, response):
                self.display_login("checking" if password else "cancelled")
            return
        request_id = prompt.get("request_id")
        if type(request_id) is not int or request_id < 1:
            return
        if kind == "2fa_closed" and request_id == self.pending_otp:
            self.display_login("checking")
        if kind != "2fa" or request_id <= self.last_otp_id:
            return
        self.last_otp_id = request_id
        if all(service_status().values()):
            self.display_login("ready")
            return
        self.pending_otp = request_id
        self.display_login("otp")
        # The event pump keeps processing withdrawals and exits while Tk runs the modal dialog.
        if self.otp_dialog is None:
            self.root.after_idle(self.open_code_dialog, process, request_id)

    def open_code_dialog(self, process, request_id):
        if not self.current_helper(process) or request_id != self.pending_otp or self.otp_dialog is not None:
            return
        if all(service_status().values()):
            self.display_login("ready")
            return
        self.otp_dialog = (process, request_id)
        try:
            code = simpledialog.askstring("双重认证", "请输入 Apple 验证码", show="●", parent=self.root)
        finally:
            self.otp_dialog = None
            if self.pending_otp is not None and (self.service_process is not process or self.pending_otp != request_id):
                self.root.after_idle(self.open_code_dialog, self.service_process, self.pending_otp)
        if not self.current_helper(process) or self.pending_otp != request_id:
            return
        if all(service_status().values()):
            self.display_login("ready")
            return
        if code is None:
            self.phase.set("仍在等待验证码，可点击「输入验证码」继续")
            return
        code = code.strip()
        if not code.isascii() or not code.isdecimal() or not 4 <= len(code) <= 10:
            self.phase.set("请输入 4–10 位数字，可点击「输入验证码」重新输入")
            return
        if self.reply_to_service(process, {"code": code, "request_id": request_id}):
            self.display_login("submitted")

    def get_presets(self):
        if self.mode.get() == "active":
            return (self.studio_profile(),)
        return {"both": ("flac", "aac"), "flac": ("flac",), "aac": ("aac",), "none": ()}[self.mode.get()]

    def studio_profile(self):
        profile = resolve_profile(self.settings.active_transcode_preset, self.settings.transcode_presets)
        return dataclasses.replace(profile, dsp=DspOptions.from_settings(self.settings))

    def start_download(self):
        if not self.busy and not getattr(self, "tagging_busy", False):
            action = "auto_download" if self.service_vars["auto_open_service_before_download"].get() else "download"
            self.open_service(action)

    def download_ready(self, wait=False):
        try:
            links = parse_links(self.links.get("1.0", "end"))
            settings = self.read_settings()
            settings.check(download=True)
            presets = self.get_presets()
            def work(pipe):
                if not wait or pipe.wait_for_service(service_alive=lambda: (
                        self.service_process is not None and self.service_process.poll() is None)):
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
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        stopped = service_manager.stop(ROOT, session=self.service_session)
        self.service_process = None
        self.service_started_by_app = False
        self.service_session = None
        pipe.log("已按设置自动关闭独立解密服务" if stopped else external)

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
            fatal = ""
            def log_error(message):
                try:
                    self.pipeline.log(message)
                except OSError:
                    # Disk failures must not interrupt service cleanup or the done event.
                    self.events.put(("log", redact(message)))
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
                    self.events.put(("refresh_service", None))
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
            self.start_ui_worker(worker, daemon=False)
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

    def set_controls(self, enabled):
        state = "normal" if enabled else "disabled"
        for widget in (self.download_button, self.convert_button, self.save_button, self.service_button, *self.service_checkboxes, *self.preset_buttons):
            widget.configure(state=state)
        # Settings widgets remain readable; edits apply only to the next task.

    def request_stop(self):
        if self.pipeline:
            self.pipeline.stop.set()
            self.phase.set("正在安全停止：等待进行中的下载链接／曲目完成，后续任务不再开始")
            self.stop_button.configure(state="disabled")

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
                if handle(*event):
                    return True
            except Exception as exc:
                self.root.report_callback_exception(type(exc), exc, exc.__traceback__)

    def start_ui_worker(self, target, *, daemon=True):
        threading.Thread(target=target, daemon=daemon).start()

    def poll(self):
        if not self.drain_events(self.events, self.handle_event):
            self.root.after(100, self.poll)

    def handle_event(self, kind, value):
        if kind == "log":
            self.append_log(value)
        elif kind == "service_prompt":
            self.service_prompt(*value)
        elif kind == "service_exit":
            self.service_exited(*value)
        elif kind == "service_log":
            getattr(self, "append_service_log", self.append_log)(value)
        elif kind == "queue_item" and hasattr(self, "update_queue_row"):
            self.update_queue_row(value)
        elif kind == "result_updated":
            for row, old in self.row_results.items():
                if (old["source"], old["preset"]) == (value["source"], value["preset"]):
                    self.row_results[row] = value
                    self.tree.item(row, values=(Path(value["output"]).name, value["preset"].upper(),
                                   value["status"], value["detail"]), tags=status_tags(value["status"]))
                    break
        elif kind == "refresh_service":
            self.refresh_service()
        elif kind == "service":
            self.service_checked(value)
        elif kind == "stage" and not self.pipeline.stop.is_set():
            self.stop_button.configure(text=STOP_LABELS[value])
        elif kind == "phase" and not self.pipeline.stop.is_set():
            self.phase.set(value)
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
            if not self.pipeline.stop.is_set():
                self.phase.set(f"已处理 {self.completed}/{self.total} 个输出")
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
            if value.get("fatal"):
                messagebox.showerror("任务未完成", value["fatal"], parent=self.root)
            if self.closing:
                self.root.destroy()
                return True

    def show_result(self, _event=None):
        selected = self.tree.selection()
        if selected:
            result = self.row_results[selected[0]]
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
        if self.busy:
            if messagebox.askyesno("安全退出", "任务还在进行。完成进行中的曲目或下载链接后停止并退出？", parent=self.root):
                self.closing = True
                self.request_stop()
        else:
            self.root.destroy()


def main():
    from apple_music_ui import main as open_workbench
    open_workbench()


if __name__ == "__main__":
    main()
