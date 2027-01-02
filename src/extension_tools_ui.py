"""Explicit user actions for the optional Windows Navidrome component."""

from ipaddress import IPv4Address
import os
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from urllib.parse import urlsplit
import webbrowser

from extension_ui import button, table, GOOD, ALERT, MUTED


def lan_addresses(port):
    """Match the managed firewall rule. Never contact a remote host to guess a route."""
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = """
    $ErrorActionPreference = 'Stop'
    $profiles = Get-NetConnectionProfile | Where-Object NetworkCategory -eq 'Private'
    Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.InterfaceIndex -in $profiles.InterfaceIndex -and
                       $_.AddressState -eq 'Preferred' -and -not $_.SkipAsSource } |
        Select-Object -ExpandProperty IPAddress
    """
    result = subprocess.run(
        [str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, timeout=10, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    urls = []
    for line in result.stdout.decode("ascii", errors="ignore").splitlines():
        try:
            ip = IPv4Address(line.strip())
        except ValueError:
            continue
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
            continue
        urls.append(f"http://{ip}:{port}")
    return list(dict.fromkeys(urls))


class Tools:
    def __init__(self, center, section):
        self.center, self.px = center, center.px
        self.key = center.current
        self.profile = center.profiles.get(self.key, {})
        self.busy = self.closed = self.applying = False
        self.modal = section == "deploy"
        self.top = top = tk.Toplevel(center.root)
        top.title("Navidrome · " + ("本机服务器" if section == "deploy" else self.profile["label"]))
        if self.modal:
            top.transient(center.root)
        center.app.size_window(top, 960, 660, minimum=(860, 585))
        top.protocol("WM_DELETE_WINDOW", self.close)
        shell = ttk.Frame(top, padding=self.px(18, 14))
        shell.pack(fill="both", expand=True)
        bar = ttk.Frame(shell)
        bar.pack(side="bottom", fill="x", pady=self.px(8, 0))
        button(bar, "关闭", self.close, side="right")
        self.cancel = button(bar, "取消任务", self.stop, side="right", pad=self.px(6))
        self.cancel.configure(state="disabled")
        self.message = ttk.Label(bar, style="Muted.TLabel", width=1, wraplength=self.px(630))
        self.message.pack(side="left", expand=True, fill="x")
        self.body = shell
        if section == "deploy":
            self.deployment(shell)
        else:
            self.tabs = ttk.Notebook(shell, style="Studio.TNotebook")
            self.tabs.pack(fill="both", expand=True)
            for label, build in (
                ("曲库与歌单", self.library),
                ("双向同步", self.sync_page),
                ("回收与恢复", self.trash_page),
                ("SFTP", self.sftp_page),
                ("服务器助手", self.assistant_page),
            ):
                page = ttk.Frame(self.tabs, padding=self.px(4, 10))
                self.tabs.add(page, text=label)
                build(page)
            from smart_playlist_ui import SmartPage
            page = ttk.Frame(self.tabs, padding=self.px(4, 10))
            self.tabs.add(page, text="智能歌单")
            self.smart = SmartPage(self, page)
            self.status(self.profile["library_name"] + "    ·    " + self.profile["url"])
        if self.modal:
            top.grab_set()

    def line(self, page, pad=5, bottom=False):
        box = ttk.Frame(page)
        box.pack(side="bottom" if bottom else "top", fill="x", pady=self.px(pad, 0))
        return box

    def intro(self, page, text):
        style = ttk.Style(page)
        style.configure("Intro.TFrame", background="#f5f5f8")
        style.configure("Intro.TLabel", background="#f5f5f8", foreground=MUTED, font=("Microsoft YaHei UI", 9))
        box = ttk.Frame(page, style="Intro.TFrame", padding=self.px(10, 6))
        box.pack(fill="x", pady=self.px(0, 8))
        ttk.Label(box, text=text, style="Intro.TLabel", wraplength=self.px(820), justify="left").pack(anchor="w")
        return box

    def dropdown(self, row, text):
        mb = ttk.Menubutton(row, text=text, direction="below")
        menu = tk.Menu(mb, tearoff=False)
        mb["menu"] = menu
        mb.pack(side="left", padx=self.px(6, 0))
        return menu

    def popup_row(self, event, menu):
        tree = event.widget
        item = tree.identify_row(event.y)
        if not item:
            return
        if item not in tree.selection():
            tree.selection_set(item)
        tree.focus(item)
        menu.tk_popup(event.x_root, event.y_root)

    def hint(self, page, text):
        ttk.Label(page, text=text, style="Muted.TLabel", wraplength=self.px(795), justify="left").pack(
            anchor="w", pady=self.px(4, 5)
        )

    def heading(self, page, text):
        ttk.Label(page, text=text, font=("Microsoft YaHei UI", 13, "bold")).pack(
            anchor="w", pady=self.px(2, 5)
        )

    def field(self, page, text, initial="", browse=None, secret=False):
        row = self.line(page, 6)
        ttk.Label(row, text=text, width=14).pack(side="left")
        var = tk.StringVar(self.top, initial)
        if browse:

            def choose():
                if browse == "directory":
                    path = filedialog.askdirectory(parent=self.top, mustexist=True, title=text)
                else:
                    path = filedialog.askopenfilename(
                        parent=self.top, title=text, filetypes=[("文件", browse)]
                    )
                if path:
                    var.set(path)

            button(row, "选择…", choose, side="right")
        ttk.Entry(row, textvariable=var, show="●" if secret else "").pack(
            side="left", fill="x", expand=True, padx=self.px(0, 5)
        )
        return var

    def status(self, text, error=False):
        self.message.configure(text=text, foreground=ALERT if error else MUTED)

    def close(self, force=False):
        if self.closed:
            return
        if not force and self.busy:
            self.status("任务进行中，请等待完成或先取消。")
            return
        self.closed = True
        self.center.tools_window = None
        if not force:
            self.center.call("stop_audio")
        self.top.destroy()

    def stop(self):
        if self.busy and not self.applying:
            self.center.call("cancel_action")
            self.correspond("正在取消，当前安全步骤结束后停止…", False)

    def correspond(self, text, can_cancel):
        self.status(text)
        self.cancel.configure(state="normal" if can_cancel else "disabled")

    def progress(self, data):
        stage = data.get("stage")
        if stage == "download":
            self.meter["value"] = data["percent"]
            self.correspond("正在下载官方 MSI   " + str(data["percent"]) + "%", True)
        elif stage == "verify":
            self.correspond("正在核验安装包…", True)
        elif stage == "apply":
            self.applying = True
            self.correspond("请确认 Windows 授权。正在处理本机服务，请勿中断或退出工作台。", False)
        else:
            self.correspond(data.get("detail", "正在处理…"), True)

    def request(self, op, callback=None, *, can_cancel=False, on_failure=None, **params):
        if self.busy:
            return
        self.busy = True
        self.correspond("处理中，请稍候…", can_cancel)
        if op != "deploy":
            params["profile"] = self.key

        def finish():
            self.applying = self.busy = False
            self.cancel.configure(state="disabled")

        def succeeded(data):
            if not self.closed:
                finish()
                self.status("操作完成")
                if callback:
                    try:
                        callback(data)
                    except Exception as exc:
                        self.status(f"界面更新失败（{type(exc).__name__}），请重试。", True)

        def failed(error):
            if not self.closed:
                finish()
                self.status(error, True)
                if on_failure:
                    on_failure(error)

        succeeded.failure = failed
        if not self.center.call(op, succeeded, **params):
            failed("组件未运行或连接中断，请重新启用。")

    def deployment(self, page):
        self.heading(page, "本机 Navidrome 服务器")
        self.subtitle = ttk.Label(page, style="Muted.TLabel", wraplength=self.px(800))
        self.subtitle.pack(anchor="w", pady=self.px(0, 6))
        self.fields = ttk.Frame(page)
        self.fields.pack(fill="x")
        self.port = self.field(self.fields, "监听端口", "4533")
        self.music = self.field(self.fields, "服务器曲库", "", "directory")
        self.installer = self.field(self.fields, "离线 MSI（可选）", "", "*.msi")
        self.hint(
            self.fields,
            "选择本机固定盘上已存在的独立音乐目录。全新安装默认下载 Navidrome 官方稳定版（已验证版本），首次仅本机可访问。",
        )
        self.address_row = ttk.Frame(page)
        ttk.Label(self.address_row, text="局域网地址").pack(side="left")
        self.address = ttk.Combobox(self.address_row, state="disabled")
        self.address.pack(side="left", expand=True, fill="x", padx=self.px(10))
        self.copy_address = button(self.address_row, "复制地址", self.copy_lan)
        self.detail = ttk.Label(page, style="Muted.TLabel", justify="left", wraplength=self.px(800))
        self.detail.pack(anchor="w", pady=self.px(6, 10))
        self.meter = ttk.Progressbar(page, maximum=100)
        self.meter.pack(fill="x")
        self.primary = self.line(page, 12)
        self.secondary = self.line(page, 9)
        self.foot = ttk.Label(page, style="Muted.TLabel", wraplength=self.px(790))
        self.foot.pack(anchor="w", pady=self.px(10, 0))
        self.server = {}
        self.deploy("probe")

    def deploy(self, action):
        if self.busy:
            return
        args = {
            "action": action,
            "port": self.server.get("port", 4533) if self.server.get("owned") else self.port.get(),
        }
        if action in ("install", "probe"):
            args["music"] = self.music.get().strip()
        if action == "install":
            if not args["music"]:
                self.status("选择服务器使用的本机音乐目录。", True)
                return
            args["package"] = self.installer.get().strip()
        if action == "upgrade":
            args["version"] = self.server["offer"]
        prompts = {
            "install": f"安装官方 x64 MSI，创建 Windows 服务，启动后只允许本机访问。\n\n曲库    {self.music.get()}\n端口    {args['port']}",
            "upgrade": f"将 Navidrome 从 {self.server.get('version')} 升级到 {self.server.get('offer')}。将暂停服务并备份配置和数据库，验证失败时尝试恢复。",
            "lan": "请先创建管理员并设置强密码。仅在可信专用网络使用，HTTP 未加密。将重启服务并仅为专用网络的本地子网添加入站规则。",
            "local": "将移除本组件创建的入站规则并切回本机监听。其他设备会断开。",
            "start": "启动本机 Navidrome 服务。",
            "stop": "停止服务会断开所有设备，直到下次启动服务。",
            "restart": "重启本机服务会短暂中断播放。",
            "backup": "将暂时停止本机服务，备份数据库及配置，完成后恢复原先的运行或停止状态。",
            "remove": "将先备份，再卸载本机 Navidrome 服务。保留曲库、数据库和备份。再次全新部署前需人工核对旧数据。",
        }
        if action in prompts and not messagebox.askokcancel(
            "确认本机服务器操作",
            prompts[action] + "\n\n请保持工作台打开。本操作需要管理员授权。",
            parent=self.top,
        ):
            return
        self.meter["value"] = 0
        self.request("deploy", self.show_server, can_cancel=False, **args)

    def copy_lan(self):
        try:
            self.top.clipboard_clear()
            self.top.clipboard_append(self.address.get())
        except tk.TclError:
            self.status("无法访问剪贴板，请重试。", True)
        else:
            self.status("已复制局域网地址，可在同一子网的设备上打开。")

    def show_addresses(self, data):
        self.address_row.pack_forget()
        self.address.configure(values=(), state="disabled")
        self.copy_address.configure(state="disabled")
        if not data["owned"]:
            return
        self.address_row.pack(fill="x", before=self.detail, pady=self.px(4))
        if not data["lan"]:
            self.address.set("仅本机访问。创建管理员后可点击「允许局域网」。")
            return
        if not data.get("running"):
            self.address.set("服务已停止，请先启动。")
            return
        self.address.set("正在读取专用网络地址…")
        results = queue.SimpleQueue()

        def read():
            try:
                results.put(lan_addresses(data["port"]))
            except (OSError, subprocess.SubprocessError, KeyError):
                results.put(None)

        def display():
            if self.closed or self.server is not data:
                return
            try:
                urls = results.get_nowait()
            except queue.Empty:
                self.top.after(100, display)
                return
            if urls is None:
                self.address.set("读取失败，请点击「刷新状态」重试。")
            elif not urls:
                self.address.set("未找到专用网络 IPv4 地址，请检查网络后刷新状态。")
            else:
                self.address.configure(values=urls, state="readonly")
                self.address.current(0)
                self.copy_address.configure(state="normal")

        threading.Thread(target=read, daemon=True).start()
        self.top.after(100, display)

    def show_server(self, data):
        self.server = data
        self.show_addresses(data)
        for box in (self.primary, self.secondary):
            for w in box.winfo_children():
                w.destroy()
        owned = data["owned"]
        if owned:
            self.fields.pack_forget()
            self.subtitle.configure(
                text=f"本机部署   ·   v{data['version']}   ·   本机地址 {data['url']}   ·   "
                + ("允许局域网" if data["lan"] else "仅本机")
                + ("   ·   运行中" if data.get("running") else "   ·   已停止"),
                foreground=GOOD if data.get("running") else MUTED,
            )
            self.detail.configure(
                text="\n".join(
                    f"{label}    {data[k]}"
                    for k, label in (
                        ("music", "曲库"),
                        ("program", "程序"),
                        ("data", "数据"),
                        ("backups", "备份"),
                    )
                )
            )
            button(self.primary, "打开网页 / 创建管理员", lambda: webbrowser.open(data["url"]), accent=True)
            button(self.primary, "添加本机连接", self.connect_owned, pad=self.px(6))
            button(self.primary, "检查服务器更新", lambda: self.deploy("check"), pad=self.px(6))
            if "offer" in data:
                button(
                    self.primary,
                    "升级到 " + data["offer"],
                    lambda: self.deploy("upgrade"),
                    accent=True,
                    pad=self.px(6),
                )
            for name, action in (
                ("仅本机" if data["lan"] else "允许局域网", "local" if data["lan"] else "lan"),
                ("启动", "start"),
                ("停止", "stop"),
                ("重启", "restart"),
                ("立即备份", "backup"),
                ("卸载…", "remove"),
            ):
                button(self.secondary, name, lambda op=action: self.deploy(op), pad=self.px(4))
            self.foot.configure(
                text="先在本机网页创建管理员，再添加连接。仅此向导在本机部署的实例支持直接升级，导入和远程连接不检查服务端更新。"
            )
        else:
            if not self.fields.winfo_manager():
                self.fields.pack(fill="x", before=self.detail)
            self.subtitle.configure(text="当前未托管本机服务器", foreground=MUTED)
            self.detail.configure(text=data["detail"])
            if data["mode"] == "new":
                button(self.primary, "一键部署", lambda: self.deploy("install"), accent=True)
            if data.get("alternate"):
                button(
                    self.primary,
                    "使用端口 " + str(data["alternate"]),
                    lambda: (self.port.set(str(data["alternate"])), self.deploy("probe")),
                )
            button(self.primary, "连接已有服务器", self.connect_existing, pad=self.px(6))
            self.foot.configure(text="已有服务器只需添加连接。组件不会接管、卸载或升级由其他方式安装的实例。")
        button(self.secondary, "刷新状态", lambda: self.deploy("probe"), side="right")
        self.status(data.get("detail") or "已核对本机部署记录。")

    def connect_owned(self):
        if not self.busy:
            self.close()
            self.center.connect(self.server)

    def connect_existing(self):
        if not self.busy:
            self.close()
            self.center.connect()

    def library(self, page):
        self.intro(
            page, "搜索服务器曲库、管理个人歌单；双击试听，右键曲目可执行收藏、评分、加入歌单或设为智能歌单参考。"
        )
        top = self.line(page, 0)
        self.query = tk.StringVar(self.top)
        entry = ttk.Entry(top, textvariable=self.query, width=20)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.find())
        button(top, "搜索", self.find, accent=True, pad=self.px(6))
        button(top, "我的收藏", self.stars, pad=self.px(6))
        menu = self.dropdown(top, "更多操作 ▾")
        menu.add_command(label="曲库统计", command=self.statistics)
        menu.add_command(label="扫描状态", command=self.scan_status)
        menu.add_command(label="扫描曲库", command=lambda: self.scan_status(True))
        menu.add_command(label="打开官方管理页", command=lambda: webbrowser.open(self.profile["url"] + "/"))
        menu.add_separator()
        menu.add_command(label="改名当前歌单", command=lambda: self.edit_list("rename"))
        menu.add_command(label="删除当前歌单", command=lambda: self.edit_list("delete"))
        lists = self.line(page, 8)
        self.playlists = []
        self.playlist = ttk.Combobox(lists, state="readonly", width=20)
        self.playlist.pack(side="left", fill="x", expand=True)
        self.playlist.set("先点「获取歌单」")
        self.playlist.bind("<<ComboboxSelected>>", lambda _: self.open_list())
        self.view = {}
        self.mode = ""
        button(lists, "获取歌单", lambda: self.request("manage", self.set_lists, action="lists"), pad=self.px(6))
        button(lists, "新建歌单", lambda: self.edit_list("create"), pad=self.px(6))
        bar = self.line(page, 6, True)
        for label, action in (
            ("试听", "play"),
            ("停止", "stop_audio"),
            ("加入歌单", "append"),
            ("设为参考曲", "seed"),
        ):
            button(bar, label, lambda op=action: self.track_action(op), pad=self.px(4))
        button(bar, "评分", lambda: self.track_action("rate"), side="right")
        self.rating = ttk.Combobox(
            bar, width=7, values=["清除", "1 星", "2 星", "3 星", "4 星", "5 星"], state="readonly"
        )
        self.rating.pack(side="right", padx=self.px(5))
        self.rating.current(5)
        self.tracks = table(
            page,
            [
                ("title", "歌名", 220),
                ("artist", "艺人", 130),
                ("album", "专辑", 170),
                ("fav", "收藏", 62),
                ("rating", "评分", 62),
                ("play", "播放", 66),
            ],
            self.px,
        )
        self.tracks.bind("<Double-1>", lambda _: self.track_action("play"))
        self.track_menu = tk.Menu(self.tracks, tearoff=False)
        self.track_menu.add_command(label="试听", command=lambda: self.track_action("play"))
        self.track_menu.add_command(label="停止", command=lambda: self.track_action("stop_audio"))
        self.track_menu.add_command(label="设为智能歌单参考", command=lambda: self.track_action("seed"))
        self.track_menu.add_separator()
        self.track_menu.add_command(label="收藏", command=lambda: self.track_action("star"))
        self.track_menu.add_command(label="取消收藏", command=lambda: self.track_action("unstar"))
        self.track_menu.add_separator()
        self.track_menu.add_command(label="加入当前歌单", command=lambda: self.track_action("append"))
        self.track_menu.add_command(label="移出当前歌单", command=lambda: self.track_action("drop"))
        self.tracks.bind("<Button-3>", lambda event: self.popup_row(event, self.track_menu))

    def statistics(self):
        def done(data):
            title = "统计（部分）" if data["partial"] else "曲库统计"
            self.status(
                f"{title}    {data['albums']} 张专辑    {data['songs']} 首    "
                f"{data['duration'] // 3600} 小时 {data['duration'] // 60 % 60} 分钟    专辑播放 {data['plays']} 次"
            )

        self.request("manage", done, action="stats")

    def scan_status(self, start=False):
        def done(data):
            self.status(
                f"Navidrome {data['version']}    "
                + ("扫描中" if data["scanning"] else "当前空闲")
                + f"    服务端计数 {data['count']}"
            )

        self.request("manage", done, action="scan" if start else "status")

    def set_lists(self, items):
        selected = self.list_id()
        self.playlists = items
        self.playlist.configure(values=[f"{x['name']} · {x['count']} 首 · {x['owner']}" for x in items])
        self.playlist.set("当前没有歌单")
        if items:
            self.playlist.current(next((i for i, x in enumerate(items) if x["id"] == selected), 0))
        self.status(f"已读取 {len(items)} 个歌单")

    def list_id(self):
        i = self.playlist.current()
        return self.playlists[i]["id"] if 0 <= i < len(self.playlists) else ""

    def find(self):
        text = self.query.get().strip()
        self.request("manage", lambda v: self.show_songs(v, "find", text), action="find", query=text)

    def stars(self):
        self.request("manage", lambda v: self.show_songs(v, "stars"), action="stars")

    def open_list(self):
        target = self.list_id()
        if target:
            self.request(
                "manage", lambda v: self.show_songs(v, "list", target), action="list", playlist=target
            )
        else:
            self.status("请先获取并选择歌单。")

    def show_songs(self, data, mode, ref=""):
        self.view = data
        self.mode, self.ref = mode, ref
        self.tracks.delete(*self.tracks.get_children())
        for i, row in enumerate(data["songs"]):
            self.tracks.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    row["title"],
                    row["artist"],
                    row["album"],
                    "已收藏" if row["starred"] else "",
                    row["rating"] or "—",
                    row["plays"],
                ),
            )
        self.status(
            f"显示 {len(data['songs'])} 首曲目"
            + ("    ·    只读歌单" if data.get("writable") == False else "")
        )

    def refresh_tracks(self, *args):
        if self.mode == "list":
            self.open_list()
        elif self.mode == "stars":
            self.stars()
        elif self.mode == "find":
            self.query.set(self.ref)
            self.find()

    def edit_list(self, action):
        if self.busy:
            return
        params = {}
        if action != "create":
            if self.mode != "list" or self.ref != self.list_id() or not self.view.get("writable"):
                self.status("请先查看自己拥有的普通歌单。", True)
                return
            params.update(playlist=self.ref, revision=self.view["revision"])
        if action == "delete":
            if not messagebox.askyesno(
                "删除歌单",
                f"从服务器删除「{self.playlist.get()}」？音乐文件将保留。",
                parent=self.top,
                default="no",
            ):
                return
        else:
            name = simpledialog.askstring("歌单", "请输入歌单名称", parent=self.top)
            if not name:
                return
            params["name"] = name

        def done(data):
            self.set_lists(data)
            if action == "delete":
                self.show_songs({"songs": []}, "")
            elif action == "rename":
                self.open_list()

        self.request("manage", done, action=action, **params)

    def track_action(self, action):
        if action == "stop_audio":
            self.request("stop_audio")
            return
        if not self.tracks.selection():
            self.status("请先选择曲目。", True)
            return
        row = self.view["songs"][int(self.tracks.selection()[0])]
        if action == "seed":
            self.smart.seed_from_library(row)
            return
        if action == "play":
            self.request("play", song=row["id"])
            return
        kw = dict(action=action, song=row["id"])
        if action == "rate":
            kw["rating"] = self.rating.current()
        if action in ("append", "drop"):
            if not self.list_id():
                self.status("请先获取并选择歌单。", True)
                return
            kw["playlist"] = self.list_id()
            if action == "drop":
                if self.mode != "list" or self.ref != self.list_id():
                    self.status("请先打开目标歌单。", True)
                    return
                if not messagebox.askyesno("移出歌单", f"从歌单中移出「{row['title']}」？", parent=self.top):
                    return
                kw.update(index=row["index"], revision=self.view["revision"])

            def updated(data):
                self.set_lists(data)
                if self.mode == "list":
                    self.open_list()

            self.request("manage", updated, **kw)
        else:
            self.request("manage", self.refresh_tracks, **kw)

    def sync_page(self, page):
        self.intro(
            page,
            "让本机曲库与服务器目录保持一致（仅处理 FLAC、歌词和封面）。步骤：① 选择本机目录并绑定 → "
            "② 点击「比较差异」预览变更 → ③ 确认后再同步（替换前原文件自动备份到回收区）。",
        )
        self.plan = {}
        self.binding = None
        self.local = self.field(page, "本地曲库", "", "directory")
        row = self.line(page, 8)
        button(row, "比较差异", self.compare, accent=True)
        button(row, "绑定目录", self.bind_folders, pad=self.px(6))
        menu = self.dropdown(row, "绑定管理 ▾")
        menu.add_command(label="查看当前绑定", command=self.read_binding)
        menu.add_command(label="完整哈希核验", command=lambda: self.compare(True))
        menu.add_separator()
        menu.add_command(label="解除绑定", command=self.unbind_folders)
        self.notice = ttk.Label(
            page,
            text="仅同步两个独立目录下的 FLAC、LRC、TTML 和专辑封面。首次请选择本地曲库并绑定。",
            style="Muted.TLabel",
            wraplength=self.px(800),
        )
        self.notice.pack(fill="x", pady=self.px(6))
        self.hint(page, "仅补标签保留现有字段与封面；变化超过 20 个文件或 10% 时暂停写入。")
        bar = self.line(page, 8, True)
        self.modes = {
            "本地 → 服务器": "push",
            "服务器 → 本地": "pull",
            "只补服务器空标签": "fill_server",
            "只补本地空标签": "fill_local",
            "按改名同步": "rename",
            "联动移到回收区": "trash",
        }
        self.decision = ttk.Combobox(bar, width=20, state="readonly", values=list(self.modes))
        self.decision.pack(side="left")
        self.decision.current(2)
        button(bar, "处理所选…", self.selected_sync, pad=self.px(6))
        button(bar, "同步全部新增并记录相同项…", lambda: self.apply_sync("safe"), accent=True, pad=self.px(8))
        button(bar, "下页", lambda: self.turn_plan(200), side="right")
        button(bar, "上页", lambda: self.turn_plan(-200), side="right", pad=self.px(4))
        self.diff = table(
            page, [("name", "相对路径", 390), ("kind", "差异", 190), ("detail", "详情", 180)], self.px
        )
        self.diff.configure(selectmode="extended")
        self.diff.bind("<Double-1>", self.detail_diff)
        self.diff_menu = tk.Menu(self.diff, tearoff=False)
        self.diff_menu.add_command(label="查看校验摘要", command=self.detail_diff)
        self.diff_menu.add_command(label="按当前所选方式处理…", command=self.selected_sync)
        self.diff.bind("<Button-3>", lambda event: self.popup_row(event, self.diff_menu))

    def read_binding(self):
        self.request("sync", self.binding_info, action="status")

    def binding_info(self, data):
        self.plan = {}
        self.binding = data
        self.diff.delete(*self.diff.get_children())
        if not data["bound"]:
            self.notice.configure(
                text="未绑定。请选择本地目录，使用已验证的目标曲库或单独配置 SFTP。", foreground=MUTED
            )
        else:
            self.local.set(data["local"])
            self.notice.configure(
                text=f"已记录 {data['count']} 个文件     {data['local']}   ↔   {data['remote']}",
                foreground=GOOD,
            )

    def bind_folders(self, remote=None):
        location = self.sftp_local.get().strip() if remote else self.local.get().strip()
        if not location:
            self.status("请先选择本机曲库。", True)
            return
        target = remote["host"] + ":" + remote["folder"] if remote else self.profile.get("root")
        if not target:
            self.status("此连接没有已验证的目录。可单独配置 SFTP 或重新添加带目录的连接。", True)
            return
        text = f"本地    {location}\n服务器    {target}\n\n绑定会创建目录标记。比较差异后仍需确认，才会传输文件。"
        if remote:
            text += "\n将写入并清理一首临时曲目，确认 SFTP 与授权曲库对应。"
        if messagebox.askokcancel("绑定双向同步", text, parent=self.top):
            self.request(
                "sync", self.binding_info, action="bind", local=location, remote=remote, can_cancel=True
            )

    def unbind_folders(self):
        if messagebox.askyesno(
            "解除双向绑定", "将移除同步标记和比较记录，保留音乐。回收区仍有内容时暂停解除。", parent=self.top
        ):
            self.request("sync", self.binding_info, action="unbind")

    def compare(self, full=False):
        if self.binding and self.binding.get("bound") and self.local.get().strip() != self.binding["local"]:
            self.status("所选目录与已有绑定不一致。请先查看当前绑定。", True)
            return

        def ready(data):
            self.binding_info(data)
            if data["bound"]:
                self.request("sync", self.show_plan, action="preview", full=full, can_cancel=True)
            else:
                self.status("还没有同步绑定，请先选择本地曲库。", True)

        self.request("sync", ready, action="status")

    def show_plan(self, data):
        self.plan = data
        self.diff.delete(*self.diff.get_children())
        labels = dict(
            conflict="双方不同",
            delete_conflict="删除与修改冲突",
            new_local="仅本地新增",
            new_server="仅服务器新增",
            local_changed="本地已修改",
            server_changed="服务器已修改",
            missing_local="本地消失",
            missing_server="服务器消失",
            name_conflict="名称写法不同",
            rename_local="本地已改名",
            rename_server="服务器已改名",
        )
        for x in data["rows"]:
            self.diff.insert(
                "",
                "end",
                iid=str(x["index"]),
                values=(x["path"], labels.get(x["kind"], "需确认"), x.get("renamed", "双击查看摘要")),
                tags=("attention",) if "conflict" in x["kind"] else (),
            )
        if data["blocked"]:
            text = f"已暂停写入。有 {data['missing']} 个文件消失，请检查硬盘、网络和目录授权。"
        else:
            text = (
                f"本地 {data['counts'][0]}    服务器 {data['counts'][1]}    差异 {data['total']}    "
                f"其中新增 {data['safe']}    可记录相同项 {data['equal']}    {data['elapsed']} 秒"
            )
        self.notice.configure(text=text, foreground=ALERT if data["blocked"] else GOOD)
        self.status(f"第 {data['offset'] // 200 + 1} 页，最多显示 200 项。按 Ctrl 或 Shift 可多选。")

    def detail_diff(self, event=None):
        if event is not None:
            item = self.diff.identify_row(event.y)
        else:
            item = self.diff.focus()
            selected = self.diff.selection()
            if selected and item not in selected:
                item = selected[0]
        if item and self.plan:
            row = self.plan["rows"][int(item) - self.plan["offset"]]
            messagebox.showinfo(
                "文件校验摘要",
                "本地    "
                + str(row.get("local") or "无")
                + "\n"
                + str(row["hashes"][0] or "—")
                + "\n\n服务器    "
                + str(row.get("server") or "无")
                + "\n"
                + str(row["hashes"][1] or "—")
                + "\n\n上次一致    "
                + str(row["base"] or "—"),
                parent=self.top,
            )

    def turn_plan(self, step):
        if not self.plan:
            return
        offset = self.plan["offset"] + step
        if 0 <= offset < self.plan["total"]:
            self.request("sync", self.show_plan, action="page", offset=offset, token=self.plan["token"])

    def selected_sync(self):
        self.apply_sync(self.modes[self.decision.get()])

    def apply_sync(self, mode):
        if self.busy or not self.plan or self.plan["blocked"]:
            self.status("请先完成有效的差异预览。", True)
            return
        selected = [int(i) for i in self.diff.selection()]
        if mode != "safe" and not selected:
            self.status("请选择要处理的差异。", True)
            return
        text = (
            f"双向复制 {self.plan['safe']} 个新增文件，并记录已核对的相同项。\n跳过冲突、改名和删除。"
            if mode == "safe"
            else f"对所选 {len(selected)} 项执行「{self.decision.get()}」。\n替换前会把原文件移入可恢复的回收区。"
        )
        if mode in ("push", "pull"):
            text += "\n此操作会替换完整文件。只补标签请改选「只补空标签」。"
        text += "\n\n" + self.binding["local"] + "\n↔   " + self.binding["remote"]
        if not messagebox.askokcancel("确认同步", text, parent=self.top, default="cancel"):
            return
        token = self.plan["token"]
        self.plan = {}

        def complete(data):
            self.binding_info(self.binding)
            self.status(f"已处理 {data['completed']} 项并记录 {data['recorded']} 个相同项。" + data["scan"])

        self.request(
            "sync", complete, action="apply", mode=mode, token=token, indices=selected, can_cancel=True
        )

    def trash_page(self, page):
        self.intro(
            page,
            "同步回收区：双向同步替换或删除文件前，原件会自动备份到磁盘的 .mw-trash 目录。"
            "此处核对 SHA-256 后可无损恢复，不会覆盖现有同名文件。",
        )
        self.recycle = {}
        box = self.line(page, 6)
        button(box, "刷新回收记录", self.load_trash)
        button(box, "恢复原位置", lambda: self.restore(False), accent=True, pad=self.px(8))
        button(box, "另存恢复副本", lambda: self.restore(True), pad=self.px(6))
        button(box, "下页", lambda: self.load_trash(200), side="right")
        button(box, "上页", lambda: self.load_trash(-200), side="right", pad=self.px(6))
        self.recycle_list = table(
            page, [("file", "文件", 440), ("side", "原位置", 100), ("date", "移入时间", 180)], self.px
        )

    def load_trash(self, step=0):
        offset = self.recycle.get("offset", 0) + step if step else 0
        if offset >= 0 and (not step or offset < self.recycle.get("total", 0)):
            self.request("sync", self.show_trash, action="trash", offset=offset)

    def show_trash(self, data):
        import time

        self.recycle = data
        self.recycle_list.delete(*self.recycle_list.get_children())
        for r in data["rows"]:
            self.recycle_list.insert(
                "",
                "end",
                iid=r["id"],
                values=(
                    r["path"],
                    "服务器" if int(r["side"]) else "本机",
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(r["since"])),
                ),
            )
        self.status(f"可恢复 {data['total']} 个文件    第 {data['offset'] // 200 + 1} 页")

    def restore(self, alternate):
        selected = self.recycle_list.selection()
        if selected and messagebox.askyesno(
            "恢复原件", "从回收区恢复所选文件？现有同名文件不会被覆盖。", parent=self.top
        ):
            self.plan = {}
            self.request("sync", self.show_trash, action="restore", receipt=selected[0], alternate=alternate)

    def sftp_page(self, page):
        self.intro(
            page,
            "远程 SFTP 同步（进阶可选）：本机或局域网共享目录无需配置此页。"
            "仅当 Navidrome 运行在远程 Linux / NAS 且需要 SSH 公钥双向同步时使用。",
        )
        self.hint(
            page,
            "请先添加不带文件夹的 Navidrome 连接，使用已授权的 SFTP 账号和核对过指纹的主机记录。"
            "只调用 Windows OpenSSH 的 SFTP 子系统，无需安装服务器助手。",
        )
        self.sftp_local = self.field(page, "本地曲库", "", "directory")
        self.ssh = {
            "host": self.field(page, "SFTP 主机"),
            "port": self.field(page, "端口", "22"),
            "user": self.field(page, "SSH 用户名"),
            "folder": self.field(page, "远端曲库", "/music"),
            "identity": self.field(page, "专用私钥", "", "*"),
            "hosts": self.field(page, "known_hosts", "", "*"),
        }
        row = self.line(page, 10)
        button(row, "验证并绑定", self.sftp_bind, accent=True)
        button(row, "查看双向同步", lambda: self.tabs.select(1), pad=self.px(8))
        self.hint(page, "密钥保留在本机，支持非交互公钥认证。更换密钥或信任记录后需重新验证。")

    def sftp_bind(self):
        params = {k: v.get().strip() for k, v in self.ssh.items()}
        try:
            params["port"] = int(params["port"])
        except ValueError:
            self.status("请检查 SSH 端口。", True)
            return
        self.bind_folders(params)

    def assistant_page(self, page):
        self.intro(
            page,
            "可选服务器助手（进阶可选）：日常听歌、管理歌单、智能歌单与 SFTP 均无需安装。"
            "仅用于远程安全上传 FLAC、查看脱敏日志或请求备份/重启。",
        )
        row = self.line(page, 0)
        self.toggle_pair_button = button(row, "配对设置 ▴", self.toggle_pair)
        ttk.Label(row, text="仅连接另行安装并授权的助手，证书指纹请在服务器上核对。", style="Muted.TLabel").pack(
            side="left", padx=self.px(8)
        )
        self.pair_frame = ttk.Frame(page)
        self.pair_frame.pack(fill="x")
        host = urlsplit(self.profile["url"]).hostname
        self.helper_url = self.field(self.pair_frame, "助手 HTTPS 地址", "https://" + host + ":8453")
        self.pin = self.field(self.pair_frame, "证书 SHA-256")
        self.pair_code = self.field(self.pair_frame, "一次性配对码", secret=True)
        self.device = self.field(self.pair_frame, "设备名称", "Windows 工作台")
        self.pair_actions = self.line(page, 9)
        for text, op in (
            ("配对", "pair"),
            ("配对状态", "local"),
            ("容量与权限", "status"),
            ("发送 FLAC…", "upload"),
        ):
            button(self.pair_actions, text, lambda action=op: self.helper(action), pad=self.px(4), accent=op == "pair")
        menu = self.dropdown(self.pair_actions, "运维与凭据 ▾")
        menu.add_command(label="脱敏日志", command=lambda: self.helper("logs"))
        menu.add_command(label="审计记录", command=lambda: self.helper("audit"))
        menu.add_separator()
        menu.add_command(label="请求备份…", command=lambda: self.helper("backup"))
        menu.add_command(label="请求重启…", command=lambda: self.helper("restart"))
        menu.add_separator()
        menu.add_command(label="撤销设备", command=lambda: self.helper("forget"))
        menu.add_command(label="清除本机记录", command=lambda: self.helper("clear"))
        self.hint(page, "仅在助手端明确授权后可执行对应操作。服务端升级仅在「本机服务器」中提供。")
        box = ttk.Frame(page)
        box.pack(fill="both", expand=True)
        self.output = tk.Text(box, height=4, wrap="word", padx=self.px(10), pady=self.px(8), state="disabled")
        scroll = ttk.Scrollbar(box, command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.output.pack(side="left", fill="both", expand=True)

    def toggle_pair(self):
        if self.pair_frame.winfo_manager():
            self.pair_frame.pack_forget()
            self.toggle_pair_button.configure(text="配对设置 ▾")
        else:
            self.pair_frame.pack(before=self.pair_actions, fill="x")
            self.toggle_pair_button.configure(text="配对设置 ▴")

    def helper(self, action):
        if self.busy:
            return
        args = {"action": action}
        if action == "pair":
            args.update(
                url=self.helper_url.get().strip(),
                code=self.pair_code.get().strip(),
                pin=self.pin.get().strip(),
                device=self.device.get().strip(),
            )
            self.pair_code.set("")
        if action == "upload":
            pick = filedialog.askopenfilename(
                parent=self.top, title="选择要发送的 FLAC", filetypes=[("FLAC", "*.flac")]
            )
            if not pick:
                return
            folder = simpledialog.askstring(
                "目标目录",
                "填写助手曲库下的相对目录，使用 / 分隔",
                initialvalue="MusicWorkbench",
                parent=self.top,
            )
            if folder is None:
                return
            args.update(
                file=pick, relative=(folder.strip() + "/" if folder.strip() else "") + Path(pick).name
            )
        prompts = {
            "forget": "在服务器端撤销此设备的配对，并清理工作台中的设备密钥？",
            "clear": "仅清除这台电脑上的助手凭据？如设备曾离线，请另在服务器执行 revoke 撤销授权。",
            "backup": "请确认服务器空闲。请求助手备份数据库与配置？",
            "restart": "重启会暂时中断所有设备播放。确认请求助手重启已授权服务？",
            "upload": "向配对的服务器助手发送文件？已有文件不会被覆盖。\n\n" + args.get("relative", ""),
        }
        if action in prompts and not messagebox.askyesno(
            "服务器助手", self.profile["label"] + "\n\n" + prompts[action], default="no", parent=self.top
        ):
            return
        self.request(
            "assistant", lambda data: self.helper_result(action, data), can_cancel=action == "upload", **args
        )

    def helper_result(self, action, data):
        import time

        if action == "local":
            text = "已配对    " + data["url"] + "\n设备 ID    " + data["id"] if data["paired"] else "尚未配对"
            if data["paired"]:
                self.helper_url.set(data["url"])
        elif action in ("status", "pair"):
            flags = dict(
                upload="发送文件",
                logs="脱敏日志",
                audit="审计记录",
                backup="备份",
                status="容量",
                restart="重启",
            )
            names = "、".join(flags[x] for x in data["flags"] if x in flags)
            text = (
                f"助手 v{data['version']}    可用 {data['free'] / 1024**3:.1f} / {data['total'] / 1024**3:.1f} GiB\n"
                f"授权    {names}\n" + ("设备 ID    " + data["id"] if data.get("id") else "")
            )
        elif action == "logs":
            text = "\n".join("    ".join(row) for row in data["logs"]) or "没有可显示的日志摘要。"
        elif action == "audit":
            text = "\n".join(
                time.strftime("%Y-%m-%d %H:%M", time.localtime(r["time"]))
                + f"    {r['device']}    {r['action']}    {r['result']}"
                for r in reversed(data["history"])
            )
        elif action in ("backup", "upload"):
            text = (
                ("备份已完成" if action == "backup" else "文件已校验。" + data["scan"])
                + "\nSHA-256    "
                + data["sha256"]
            )
        else:
            text = {"restart": "已重启指定服务。", "forget": "设备已撤销。", "clear": "已清理本机配对信息。"}[
                action
            ]
        self.output.configure(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.configure(state="disabled")
