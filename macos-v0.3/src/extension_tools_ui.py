"""Explicit user actions for the optional Mac Navidrome component."""

from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
import queue
import re
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from urllib.parse import urlsplit
import webbrowser

from extension_ui import button, table


_LAN_RANGES = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def lan_addresses(port):
    """Inspect active local interfaces without contacting a network or changing the listener."""
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("端口无效")
    info = subprocess.run(["/sbin/ifconfig", "-a"], check=True, capture_output=True, timeout=5)
    urls = []
    for record in re.split(r"(?m)(?=^[a-zA-Z][\w.-]*:)", info.stdout.decode("ascii", "ignore")):
        if not re.match(r"^(?:en|bridge|bond|vlan)\d+:", record):
            continue
        flags = re.search(r"<([^>]+)>", record.splitlines()[0])
        if not flags or not {"UP", "RUNNING"} <= set(flags[1].split(",")):
            continue
        if re.search(r"\bstatus:\s*(?!active\b)\S+", record):
            continue
        for host in re.findall(r"(?m)^\s+inet\s+(\S+)", record):
            try:
                ip = IPv4Address(host)
            except ValueError:
                continue
            if any(ip in network for network in _LAN_RANGES):
                urls.append(f"http://{ip}:{port}")
    return list(dict.fromkeys(urls))


class Tools:
    def __init__(self, center, section):
        self.center, self.px = center, center.px
        self.key = center.current
        self.profile = center.profiles.get(self.key, {})
        self.busy = self.closed = self.applying = False
        self.top = top = tk.Toplevel(center.root)
        top.title("Navidrome · " + ("本机服务器" if section == "deploy" else self.profile["label"]))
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
            # Keep the selected tab at the same height as its neighbours.
            ttk.Style(top).map("Tools.Studio.TNotebook.Tab", padding=[("selected", self.px(14, 6))])
            self.tabs = ttk.Notebook(shell, style="Tools.Studio.TNotebook")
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
        top.grab_set()

    def line(self, page, pad=5, bottom=False):
        box = ttk.Frame(page)
        box.pack(side="bottom" if bottom else "top", fill="x", pady=self.px(pad, 0))
        return box

    def hint(self, page, text):
        ttk.Label(page, text=text, style="Muted.TLabel", wraplength=self.px(795), justify="left").pack(
            anchor="w", pady=self.px(4, 5)
        )

    def heading(self, page, text):
        ttk.Label(page, text=text, font=("PingFang SC", 13, "bold")).pack(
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
        self.message.configure(text=text, style="Error.Muted.TLabel" if error else "Muted.TLabel")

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
            if not self.meter.winfo_manager():
                self.meter.pack(fill="x", before=self.primary)
            self.meter["value"] = data["percent"]
            self.correspond("正在下载官方 Mac 安装包   " + str(data["percent"]) + "%", True)
        elif stage == "verify":
            self.correspond("正在核验安装包…", True)
        elif stage == "apply":
            self.applying = True
            self.correspond("正在处理本机服务，请稍候。", False)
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
            if op == "deploy":
                self.meter.pack_forget()
            self.cancel.configure(state="disabled")

        def succeeded(data):
            if not self.closed:
                finish()
                self.status("操作完成")
                if callback:
                    callback(data)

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
        self.installer = self.field(self.fields, "离线包（可选）", "", "*.tar.gz")
        self.hint(
            self.fields,
            "选择独立的音乐文件夹。可用官方 Apple Silicon 版 tar.gz，留空则自动下载并校验。首次仅本机可访问。",
        )
        self.address_row = ttk.Frame(page)
        ttk.Label(self.address_row, text="局域网地址").pack(side="left")
        self.address = ttk.Combobox(self.address_row, state="disabled", width=22)
        self.address.pack(side="left", expand=True, fill="x", padx=self.px(10))
        self.address.bind("<<ComboboxSelected>>", self.select_address)
        self.copy_address = button(self.address_row, "复制地址", self.copy_lan)
        self.switch_address = button(self.address_row, "切换地址…", lambda: self.deploy("lan"), pad=self.px(6))
        self.detail = ttk.Label(page, style="Muted.TLabel", justify="left", wraplength=self.px(800))
        self.detail.pack(anchor="w", pady=self.px(6, 10))
        self.meter = ttk.Progressbar(page, maximum=100)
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
        if self.server.get("owned"):
            args["deployment"] = self.server["deployment"]
        if action in ("install", "probe"):
            args["music"] = self.music.get().strip()
        if action == "install":
            if not args["music"]:
                self.status("选择服务器使用的本机音乐目录。", True)
                return
            args["package"] = self.installer.get().strip()
        if action == "upgrade":
            args["version"] = self.server["offer"]
        if action == "lan":
            chosen = self.address.get()
            addr = urlsplit(chosen).hostname if chosen in self.lan_urls else None
            if not addr:
                addr = simpledialog.askstring("允许局域网访问", "填写这台 Mac 的局域网 IPv4 地址。仅在可信网络使用。", parent=self.top)
            if not addr:
                return
            args["address"] = addr.strip()
        prompts = {
            "install": f"安装官方 Apple Silicon 版，创建当前用户的登录服务，首次仅本机可访问。退出工作台后服务继续运行。\n\n曲库    {self.music.get()}\n端口    {args['port']}",
            "upgrade": f"将 Navidrome 从 {self.server.get('version')} 升级到 {self.server.get('offer')}。将暂停服务并备份配置和数据库，验证失败时尝试恢复。",
            "lan": f"将服务切换到 {args.get('address', '')}，原本机地址将停用。请用新地址重新连接。HTTP 未加密，能访问此地址的设备都可连接。不会修改防火墙或路由。请先创建管理员并确认网络可信。",
            "local": "切回本机 127.0.0.1 地址。其他设备会断开，使用局域网地址的连接也需切换。",
            "start": "启动本机 Navidrome 服务。",
            "stop": "停止服务会断开所有设备，下次手动启动后恢复。",
            "restart": "重启本机服务会短暂中断播放。",
            "backup": "将暂时停止本机服务，备份数据库及配置，完成后恢复原先的运行或停止状态。",
            "remove": "将先备份，再卸载本机 Navidrome 服务。保留曲库、数据库和备份。再次全新部署前需人工核对旧数据。",
        }
        if action in prompts and not messagebox.askokcancel(
            "确认本机服务器操作",
            prompts[action] + "\n\n请保持工作台打开。只操作当前用户的服务。",
            parent=self.top,
        ):
            return
        self.meter["value"] = 0
        self.request("deploy", self.show_server, can_cancel=action in ("install", "upgrade"), **args)

    def select_address(self, event=None):
        data = self.server
        url = self.address.get()
        selected = url in self.lan_urls and data.get("running") and data.get("owned")
        active = selected and data["lan"] and url == data["url"]
        self.copy_address.configure(state="normal" if active else "disabled")
        switch = selected and data["lan"] and not active
        self.switch_address.configure(state="normal" if switch else "disabled")
        if event and selected and not active:
            self.status("选中的地址尚未启用。确认切换后才会改变监听地址。")

    def copy_lan(self):
        data, url = self.server, self.address.get()
        if (self.busy or not data.get("owned") or not data.get("lan") or not data.get("running")
                or url != data["url"] or url not in self.lan_urls):
            return
        try:
            self.top.clipboard_clear()
            self.top.clipboard_append(url)
        except tk.TclError:
            self.status("无法访问剪贴板，请重试。", True)
        else:
            self.status("已复制局域网地址。请仅在可信的局域网内分享。")

    def show_addresses(self, data):
        self.address_row.pack_forget()
        self.address.configure(state="disabled", values=())
        self.address.set("")
        self.lan_urls = ()
        self.select_address()
        if not data["owned"]:
            return
        self.address_row.pack(fill="x", before=self.detail, pady=self.px(4))
        if not data.get("running"):
            self.address.set("服务已停止，请先启动。")
            return
        self.address.set("正在读取本机网络地址…")
        results = queue.SimpleQueue()

        def read():
            try:
                results.put(lan_addresses(data["port"]))
            except (OSError, subprocess.SubprocessError, KeyError, ValueError):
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
                self.address.set("读取失败，请刷新状态。")
            elif not urls:
                self.address.set("未找到可用的私网 IPv4 地址，请检查网络后刷新状态。")
            else:
                self.lan_urls = tuple(urls)
                self.address.configure(values=urls, state="readonly")
                if not data["lan"]:
                    self.address.set("仅本机访问。选择地址后可点「允许局域网」。")
                elif data["url"] not in urls:
                    self.address.set("原地址已失效，请选择新地址后点「切换地址」。")
                else:
                    self.address.current(urls.index(data["url"]))
                self.select_address()

        threading.Thread(target=read, daemon=True).start()
        self.top.after(100, display)

    def show_server(self, data):
        self.server = data
        self.show_addresses(data)
        self.meter["value"] = 0
        for box in (self.primary, self.secondary):
            for w in box.winfo_children():
                w.destroy()
        owned = data["owned"]
        if owned:
            self.fields.pack_forget()
            self.subtitle.configure(
                text=f"本机部署   ·   v{data['version']}   ·   "
                + ("当前监听地址 " if data["lan"] else "本机地址 ") + data["url"]
                + ("   ·   运行中" if data.get("running") else "   ·   已停止"),
                style="Success.Muted.TLabel" if data.get("running") else "Muted.TLabel",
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
                text=("曲库在外置盘上。重新登录 Mac 后，请先接回磁盘再手动启动服务。" if data.get("external")
                      else "先在本机网页创建管理员，再添加连接。只有此向导部署的实例支持升级，导入和远程连接不受影响。")
            )
        else:
            if data["mode"] in ("existing", "blocked"):
                self.fields.pack_forget()
            elif not self.fields.winfo_manager():
                self.fields.pack(fill="x", before=self.detail)
            label = {"existing": "发现已有服务器", "blocked": "请先核对旧数据", "busy": "请更换监听端口"}
            self.subtitle.configure(text=label.get(data["mode"], "在这台 Mac 上安装"), style="Muted.TLabel")
            self.detail.configure(text=data["detail"])
            if data["mode"] == "new":
                button(self.primary, "一键部署", lambda: self.deploy("install"), accent=True)
            if data.get("alternate"):
                button(
                    self.primary,
                    "使用端口 " + str(data["alternate"]),
                    lambda: (self.port.set(str(data["alternate"])), self.deploy("probe")),
                )
            existing = data["mode"] == "existing"
            button(self.primary, "连接已有服务器", self.connect_existing, accent=existing, pad=0 if existing else self.px(6))
            self.foot.configure(text="已有服务器只需添加连接。组件不会接管、卸载或升级由其他方式安装的实例。")
        button(self.secondary if owned else self.primary, "刷新状态", lambda: self.deploy("probe"), side="right")
        self.status((data.get("detail") or "已核对本机部署记录。") if owned else "")

    def connect_owned(self):
        if not self.busy:
            self.close()
            self.center.connect(self.server)

    def connect_existing(self):
        if not self.busy:
            self.close()
            self.center.connect()

    def library(self, page):
        top = self.line(page, 0)
        self.query = tk.StringVar(self.top)
        entry = ttk.Entry(top, textvariable=self.query, width=20)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.find())
        for label, action in (
            ("搜索", self.find),
            ("我的收藏", self.stars),
            ("统计", self.statistics),
            ("扫描状态", self.scan_status),
            ("扫描曲库", lambda: self.scan_status(True)),
            ("官方管理页", lambda: webbrowser.open(self.profile["url"] + "/")),
        ):
            button(top, label, action, pad=self.px(4))
        lists = self.line(page, 8)
        self.playlists = []
        self.playlist = ttk.Combobox(lists, state="readonly", width=20)
        self.playlist.pack(side="left", fill="x", expand=True)
        self.playlist.set("先点「获取歌单」")
        self.playlist.bind("<<ComboboxSelected>>", lambda _: self.open_list())
        self.view = {}
        self.mode = ""
        for label, action in (
            ("获取歌单", lambda: self.request("manage", self.set_lists, action="lists")),
            ("查看", self.open_list),
            ("新建", lambda: self.edit_list("create")),
            ("改名", lambda: self.edit_list("rename")),
            ("删除歌单", lambda: self.edit_list("delete")),
        ):
            button(lists, label, action, pad=self.px(4))
        note = self.line(page, 4)
        button(note, "选作参考", lambda: self.track_action("seed"), side="right")
        ttk.Label(note, style="Muted.TLabel", text="歌单属于当前账号。结果最多显示 1000 首，可选中歌曲用于智能歌单。").pack(side="left")
        bar = self.line(page, 6, True)
        for label, action in (
            ("试听", "play"),
            ("停止", "stop_audio"),
            ("收藏", "star"),
            ("取消收藏", "unstar"),
            ("加入歌单", "append"),
            ("移出歌单", "drop"),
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
        self.plan = {}
        self.binding = None
        self.local = self.field(page, "本地曲库", "", "directory")
        row = self.line(page, 8)
        for label, action in (
            ("绑定目录", self.bind_folders),
            ("当前绑定", self.read_binding),
            ("解除绑定", self.unbind_folders),
            ("比较差异", self.compare),
            ("完整核验", lambda: self.compare(True)),
        ):
            button(row, label, action, pad=self.px(4), accent=label == "比较差异")
        self.notice = ttk.Label(
            page,
            text="仅同步两个独立目录下的 FLAC、LRC、TTML 和专辑封面。首次请选择本地曲库并绑定。",
            style="Muted.TLabel",
            wraplength=self.px(800),
        )
        self.notice.pack(fill="x", pady=self.px(6))
        self.hint(
            page, "仅补标签会保留现有字段、封面与音频。默认只报告删除。消失文件超过 20 个或基线的 10% 时暂停写入。"
        )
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
        self.diff.bind("<Command-ButtonPress-1>", self.toggle_diff)

    def toggle_diff(self, event):
        item = self.diff.identify_row(event.y)
        if item:
            self.diff.focus_set()
            self.diff.focus(item)
            self.diff.selection_toggle(item)
            return "break"

    def read_binding(self):
        self.request("sync", self.binding_info, action="status")

    def binding_info(self, data):
        self.plan = {}
        self.binding = data
        self.diff.delete(*self.diff.get_children())
        if not data["bound"]:
            self.notice.configure(
                text="未绑定。请选择本地目录，使用已验证的目标曲库或单独配置 SFTP。", style="Muted.TLabel"
            )
        else:
            self.local.set(data["local"])
            self.notice.configure(
                text=f"已记录 {data['count']} 个文件     {data['local']}   ↔   {data['remote']}",
                style="Success.Muted.TLabel",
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
        self.notice.configure(text=text, style="Error.Muted.TLabel" if data["blocked"] else "Success.Muted.TLabel")
        self.status(f"第 {data['offset'] // 200 + 1} 页，最多显示 200 项。按住 ⌘ 点选多项，按住 Shift 连选。")

    def detail_diff(self, event):
        item = self.diff.identify_row(event.y)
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
        self.recycle = {}
        self.hint(
            page,
            "原件保留在对应磁盘的 .mw-trash 目录。恢复前核对 SHA-256。已有同名文件时可另存，保留当前版本。",
        )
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
        self.heading(page, "通过 SFTP 同步")
        self.hint(
            page,
            "请先添加不带文件夹的 Navidrome 连接，使用已授权的 SFTP 账号和核对过指纹的主机记录。"
            "只调用 macOS 系统 OpenSSH 的 SFTP 子系统，无需安装服务器助手。",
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
        self.heading(page, "可选服务器助手")
        self.hint(
            page,
            "普通连接和 SFTP 均无需此助手。仅连接另行安装并授权的助手，证书指纹请在服务器上核对。"
            "不会更新其他方式安装的 Navidrome 或远端服务。",
        )
        host = urlsplit(self.profile["url"]).hostname
        self.helper_url = self.field(page, "助手 HTTPS 地址", "https://" + host + ":8453")
        self.pin = self.field(page, "证书 SHA-256")
        self.pair_code = self.field(page, "一次性配对码", secret=True)
        self.device = self.field(page, "设备名称", "Mac 工作台")
        box = self.line(page, 9)
        for text, op in (
            ("配对", "pair"),
            ("配对状态", "local"),
            ("容量与权限", "status"),
            ("脱敏日志", "logs"),
            ("审计记录", "audit"),
            ("撤销设备", "forget"),
            ("清除本机记录", "clear"),
        ):
            button(box, text, lambda action=op: self.helper(action), pad=self.px(3), accent=op == "pair")
        actions = self.line(page, 6)
        for text, op in (("发送 FLAC…", "upload"), ("请求备份…", "backup"), ("请求重启…", "restart")):
            button(actions, text, lambda action=op: self.helper(action), pad=self.px(4))
        self.hint(page, "仅在助手端明确授权后可执行对应操作。服务端升级仅在「本机服务器」中提供。")
        box = ttk.Frame(page)
        box.pack(fill="both", expand=True)
        self.output = tk.Text(box, height=4, wrap="word", relief="flat", borderwidth=0, highlightthickness=0, padx=self.px(10), pady=self.px(8), state="disabled")
        scroll = ttk.Scrollbar(box, command=self.output.yview)
        self.output.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.output.pack(side="left", fill="both", expand=True)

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
