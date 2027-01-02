"""Tk extension slots. The optional implementation itself runs outside the GUI."""
import hashlib
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from urllib.parse import urlsplit

import extension_host
import lan_discovery
from extension_host import Store, Worker, read_limit


ALERT = "#b6213e"
GOOD = "#18744c"
MUTED = "#666677"
TEXT = "#24242b"
LAYOUTS = {"专辑艺人 / 专辑 / 歌名": "artist", "专辑 / 歌名": "album",
           "沿用本地目录": "relative", "自定义模板": "custom"}
NAMES = dict(waiting="等待传输", offline="离线待重试", done="已入库", pending="已传输，待确认",
             conflict="文件冲突", error="需要处理", skip="已跳过")
PERMISSIONS = ("可连接指定服务器、读写歌单和评分，向验证过的目录发布 FLAC、歌词和封面。"
               "双向同步和服务器助手需另行设置。登录凭据在本机加密保存。\n\n"
               "部署或升级本机服务时才会申请 Windows 管理员权限。"
               "智能歌单默认不连接 AI。配置并确认后，所选歌曲资料或描述将发送至指定服务，可能计费。"
               "不会向 AI 上传音频。\n\n卸载组件保留连接、队列、音乐和服务器。")


def button(parent, text, command, *, accent=False, side="left", pad=0):
    widget = ttk.Button(parent, text=text, command=command, width=0,
                        style="Accent.TButton" if accent else "TButton")
    widget.pack(side=side, padx=(pad, 0) if side == "left" else (0, pad))
    return widget


def table(parent, columns, px):
    box = ttk.Frame(parent)
    box.pack(fill="both", expand=True)
    tree = ttk.Treeview(box, columns=[k for k, _, _ in columns], show="headings", height=4,
                        selectmode="browse", style="Tags.Treeview")
    for key, label, width in columns:
        tree.column(key, width=px(width), minwidth=px(60), anchor="w", stretch=True)
        tree.heading(key, text=label, anchor="w")
    bar = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    tree.pack(fill="both", expand=True)
    tree.tag_configure("done", foreground=GOOD)
    tree.tag_configure("attention", foreground=ALERT)
    return tree


class ExtensionCenter:
    def __init__(self, page, app):
        self.page, self.app, self.root, self.px = page, app, app.root, app.px
        px = self.px
        self.store = Store()
        self.worker = self.dialog = self.tools_window = None
        self.callbacks = {}
        self.installs = queue.Queue()
        self.component_updates = queue.Queue()
        self.checking_update = False
        self.installing = self.closed = False
        self.offset = 0
        self.profiles, self.items = {}, {}
        self.current = self.auto = ""
        self.timer = None
        self.state = tk.StringVar(self.root)
        self.notice = tk.StringVar(self.root)
        app.heading(page, "扩展中心", "可选扩展：只用下载、转码和标签整理时无需安装；需要连接本机或局域网 Navidrome 音乐服务器时在此启用。")
        style = ttk.Style(page)
        style.configure("ExtCard.TFrame", background="#f5f5f8")
        style.configure("ExtCard.TLabel", background="#f5f5f8", foreground=TEXT)
        style.configure("ExtTitle.TLabel", background="#f5f5f8", foreground=TEXT,
                        font=("Microsoft YaHei UI", 15, "bold"))
        banner = ttk.Frame(page, padding=px(16, 12), style="ExtCard.TFrame")
        banner.pack(fill="x", pady=px(0, 10))
        title = ttk.Frame(banner, style="ExtCard.TFrame")
        title.pack(fill="x")
        ttk.Label(title, text="Navidrome", style="ExtTitle.TLabel").pack(side="left")
        self.indicator = ttk.Label(title, textvariable=self.state, style="ExtCard.TLabel")
        self.indicator.pack(side="left", padx=px(12))
        self.actions = ttk.Frame(title, style="ExtCard.TFrame")
        self.actions.pack(side="right")
        ttk.Label(banner, text="部署本机服务器或连接已有曲库，管理歌单、传送 FLAC 和同步文件。",
                  style="ExtCard.TLabel", foreground=MUTED).pack(anchor="w", pady=px(5, 0))
        self.message = ttk.Label(page, textvariable=self.notice, style="Muted.TLabel", anchor="w")
        self.message.pack(side="bottom", fill="x", pady=px(6, 0))
        self.intro = ttk.Frame(page, padding=px(12, 8))
        for headline, detail in [
            ("01    安装并启用", "可选配套 ZIP 或在线安装。服务器另行部署，现有服务器可直接连接。"),
            ("02    选择服务器和曲库", "支持多个独立连接。只搜索和试听时可留空目标目录。"),
            ("03    验证目录后入库", "支持本机或局域网共享文件夹。自动入库默认关闭，不会搬运已有曲库。")]:
            ttk.Label(self.intro, text=headline, font=("Microsoft YaHei UI", 11, "bold")).pack(
                anchor="w", pady=px(14, 4))
            ttk.Label(self.intro, text=detail, style="Muted.TLabel").pack(anchor="w", padx=px(33, 0))
        self.panel = ttk.Frame(page)
        self.build_panel()
        self.render()
        self.page.bind("<Destroy>", self.shutdown, add="+")
        if app.interactive and self.active():
            self.root.after_idle(self.start)

    def active(self):
        try:
            return self.store.active()
        except Exception:
            self.note("组件配置不可用，请停用并重新安装。", True)
            return False

    def note(self, text, error=False):
        self.notice.set(text)
        self.message.configure(foreground=ALERT if error else MUTED)

    def render(self):
        for w in self.actions.winfo_children():
            w.destroy()
        self.panel.pack_forget()
        self.intro.pack_forget()
        installed = self.store.package.is_file()
        active = self.worker is not None
        ver = self.store.installed_version()
        stale = False
        if installed and not active:
            try:
                expected_digest = self.store.expected()[1]
                stale = hashlib.sha256(read_limit(self.store.package)).hexdigest() != expected_digest
            except (OSError, ValueError):
                stale = True
        status = "已启用" if active else ("未运行" if self.store.enabled.exists() else "已安装 · 未启用")
        self.state.set(f"v{ver}  ·  {status}" if installed else "未安装")
        self.indicator.configure(foreground=GOOD if active else MUTED)
        if self.installing:
            ttk.Label(self.actions, text="正在核验扩展包…", style="ExtCard.TLabel").pack(side="right")
        elif self.checking_update:
            ttk.Label(self.actions, text="正在检查组件更新…", style="ExtCard.TLabel").pack(side="right")
        elif stale:
            self.state.set(f"组件待更新 · 目标 v{ver}")
            button(self.actions, "选择 ZIP", self.install_local)
            button(self.actions, "更新组件", self.install_online, accent=True, pad=self.px(6))
            button(self.actions, "卸载", lambda: self.disable(True))
        elif not installed:
            button(self.actions, "从本地 ZIP 安装", self.install_local)
            button(self.actions, "从 GitHub 下载并安装", self.install_online, accent=True, pad=self.px(6))
        else:
            if active or self.store.enabled.exists():
                button(self.actions, "停用", self.disable)
            else:
                button(self.actions, "启用", self.enable, accent=True)
            button(self.actions, "卸载", lambda: self.disable(True), pad=self.px(6))
        if installed and not self.installing and not self.checking_update:
            button(self.actions, "检查组件更新", self.check_component_update, pad=self.px(6))
        if active:
            self.panel.pack(fill="both", expand=True)
        else:
            self.intro.pack(fill="both", expand=True)

    def install_local(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择 Navidrome 扩展包",
                                          filetypes=[("MusicWorkbench 扩展", "*.zip")])
        if path:
            self.install(Path(path))

    def install_online(self):
        self.install(None)

    def check_component_update(self):
        if self.checking_update or self.installing:
            return
        self.checking_update = True
        self.render()

        def work():
            try:
                result = extension_host.check_component_update(self.store.installed_version())
                self.component_updates.put((result, ""))
            except ValueError as exc:
                self.component_updates.put((None, str(exc)[:100]))
            except Exception:
                self.component_updates.put((None, "无法检查组件更新，请检查网络后重试。"))
        threading.Thread(target=work, daemon=True).start()
        self.schedule()

    def install_component_update(self):
        self._start_install(None)

    def install(self, path):
        source = ("将读取所选的本地 ZIP。" if path else
                  "将从工作台官方 GitHub 发布页下载扩展 ZIP，核对 SHA-256 后自动安装。")
        if self.installing or self.checking_update or not messagebox.askokcancel(
                "安装 Navidrome 扩展", source+"\n\n"+PERMISSIONS+
                "\n\n仅安装扩展，不安装服务器。安装后仍需单独启用。", parent=self.root):
            return
        self._start_install(path)

    def _start_install(self, path):
        self.installing = True
        self.render()
        self.note("正在读取安装包…" if path else "正在访问官方 GitHub 仓库…")

        def work():
            try:
                if path:
                    package = dict(data=read_limit(path))
                else:
                    cur = self.store.installed_version()
                    try:
                        package = extension_host.download_latest_package(cur)
                    except (OSError, ValueError):
                        # The pinned desktop release can only repair or install the bundled version.
                        if cur != extension_host.NAVIDROME["version"]:
                            raise
                        package = dict(data=extension_host.download_package(), version=cur,
                                       digest=extension_host.NAVIDROME_SHA256)
                self.installs.put((package, ""))
            except ValueError as exc:
                self.installs.put((None, str(exc)[:100]))
            except Exception:
                self.installs.put((None, "无法获取扩展包，请检查网络或本地文件后重试。"))
        threading.Thread(target=work, daemon=True).start()
        self.schedule()

    def enable(self):
        if not messagebox.askokcancel("启用 Navidrome 扩展", PERMISSIONS+
                                      "\n\n重新启用会恢复原有队列和自动入库设置。", parent=self.root):
            return
        try:
            self.store.enable()
            self.start()
        except Exception:
            self.note("扩展校验失败，请卸载组件后重新安装配套 ZIP。", True)

    def start(self):
        if self.closed or self.worker:
            return
        try:
            self.worker = Worker(self.store)
            self.note("正在加载本机连接和任务…")
            self.schedule()
        except Exception:
            self.note("扩展启动失败，请检查组件版本和安装目录写入权限。", True)
        self.render()

    def disable(self, uninstall=False):
        title = "卸载" if uninstall else "停用"
        if not messagebox.askyesno(title+" Navidrome 扩展",
                "暂停入库并保留本机连接、凭据与队列。不会删除歌曲或停止服务器。\n"
                "要同时清除本机数据，请先在「连接信息」中移除各连接。\n\n继续"+title+"？", parent=self.root):
            return
        self.disconnect()
        try:
            self.store.disable(uninstall)
            self.note("已"+title+"，本地成品和服务器不受影响。")
        except Exception:
            self.note(title+"失败，请检查组件目录权限。", True)
        self.render()

    def disconnect(self):
        if self.tools_window:
            self.tools_window.close(force=True)
        if self.dialog:
            self.dialog.close(force=True)
        if self.worker:
            self.worker.close()
            self.worker = None
        self.callbacks.clear()
        self.profiles.clear()
        self.current = self.auto = ""
        self.clear_rows()
        self.address.set("")
        self.details.set("")
        self.toggle_targets(False)

    def shutdown(self, event):
        if event.widget is self.page and not self.closed:
            self.closed = True
            if self.timer is not None:
                self.root.after_cancel(self.timer)
            if self.worker:
                self.worker.close()
                self.worker = None

    def call(self, op, callback=None, **params):
        if not self.worker:
            self.note("请先启用 Navidrome 扩展。", True)
            return False
        try:
            mid = self.worker.send(op, **params)
            if callback:
                self.callbacks[mid] = callback
            return True
        except Exception:
            self.note("组件繁忙或已停止，请稍后重试。", True)
            return False

    def schedule(self):
        if self.timer is None and not self.closed:
            self.timer = self.root.after(140, self.poll)

    def poll(self):
        self.timer = None
        if self.closed:
            return
        try:
            if self.checking_update and not self.component_updates.empty():
                res, error = self.component_updates.get_nowait()
                self.checking_update = False
                self.render()
                if error:
                    self.note(error, True)
                elif not res["available"]:
                    self.note(f"Navidrome 组件已是最新版本（v{res['current']}）。")
                elif messagebox.askokcancel(
                        "更新 Navidrome 组件",
                        f"发现 Navidrome 组件 v{res['version']}（当前 v{res['current']}）。\n\n"
                        "仅更新组件，无需更新桌面客户端。原连接、AI 配置、缓存与队列均会保留。\n\n立即下载并校验？",
                        parent=self.root):
                    self.install_component_update()
            if self.installing and not self.installs.empty():
                package, error = self.installs.get_nowait()
                try:
                    if error:
                        self.note(error, True)
                    else:
                        if self.worker:
                            self.disconnect()
                        if "version" in package:
                            ver = package["version"]
                            self.store.install(package["data"], version=ver, digest=package["digest"])
                            self.note(f"组件 v{ver} 已安装并通过校验，点「启用」恢复服务。")
                        else:
                            self.store.install(package["data"])
                            self.note("安装完成，SHA-256 和扩展文件均已验证。点「启用」开始设置。")
                except ValueError as e:
                    self.note(str(e)[:120], True)
                except Exception:
                    self.note("安装失败，请检查扩展文件或目录权限。", True)
                self.installing = False
                self.render()
            for _ in range(40):
                if not self.worker:
                    break
                try:
                    msg = self.worker.events.get_nowait()
                except queue.Empty:
                    break
                op, data, error = msg["op"], msg.get("value"), msg.get("error")
                callback = self.callbacks.pop(msg.get("id"), None)
                if op == "stopped":
                    self.disconnect()
                    self.render()
                    self.note(error, True)
                elif op == "progress":
                    if self.tools_window:
                        self.tools_window.progress(data)
                elif error:
                    if callback and hasattr(callback, "failure"):
                        callback.failure(error)
                    elif self.dialog and op in ("discover", "add"):
                        self.dialog.set_busy(False, error)
                    else:
                        self.note(error, True)
                elif op in ("hello", "changed"):
                    self.sync(data)
                    if op == "hello":
                        self.note("已启用。请选择现有连接或添加服务器。")
                elif callback:
                    callback(data)
        finally:
            if self.worker or self.installing or self.checking_update:
                self.schedule()


    def build_panel(self):
        px = self.px
        top = ttk.Frame(self.panel)
        top.pack(fill="x")
        ttk.Label(top, text="当前连接").pack(side="left", padx=px(0, 7))
        button(top, "添加连接", self.connect, side="right", accent=True)
        button(top, "本机服务器", lambda: self.tools("deploy"), side="right", pad=px(6))
        self.manage_button = button(top, "打开曲库与智能歌单", lambda: self.tools("library"), side="right")
        self.pick = ttk.Combobox(top, state="readonly", width=22)
        self.pick.pack(side="left", fill="x", expand=True, padx=px(0, 8))
        self.pick.bind("<<ComboboxSelected>>", lambda _: self.choose(list(self.profiles)[self.pick.current()]))
        self.address = tk.StringVar(self.root)
        self.details = tk.StringVar(self.root)
        self.alert = tk.StringVar(self.root)
        self.subtitle = ttk.Label(self.panel, textvariable=self.address, style="Muted.TLabel", width=1)
        self.subtitle.pack(fill="x", pady=px(7, 0))
        self.tabs = ttk.Notebook(self.panel, style="Studio.TNotebook")
        self.empty = ttk.Frame(self.panel)
        ttk.Label(self.empty, text="连接你的第一台服务器", font=("Microsoft YaHei UI", 13, "bold")).pack(
            pady=px(42, 8))
        ttk.Label(self.empty, text="点击「本机服务器」一键部署，也可以直接添加已有服务器的地址和登录信息。",
                  style="Muted.TLabel").pack()
        self.recover = ttk.Button(self.empty, text="清理无法读取的本机连接…", command=self.recover_data)
        self.unavailable = {}
        q, s, p = (ttk.Frame(self.tabs, padding=px(1, 8)) for _ in range(3))
        for frame, caption in ((q, "入库队列"), (s, "曲库搜索"), (p, "连接信息")):
            self.tabs.add(frame, text=caption)
        toolbar = ttk.Frame(q)
        toolbar.pack(fill="x", pady=px(0, 5))
        self.auto_button = button(toolbar, "启用自动入库", self.toggle_auto, accent=True)
        button(toolbar, "选择 FLAC…", self.select_files, pad=px(6))
        self.pause_button = button(toolbar, "暂停队列", self.pause, pad=px(6))
        button(toolbar, "重试", self.retry, pad=px(6))
        button(toolbar, "跳过所选", self.skip, pad=px(6))
        self.next = button(toolbar, "下页", lambda: self.turn(200), side="right")
        self.prev = button(toolbar, "上页", lambda: self.turn(-200), side="right", pad=px(4))
        self.hint = ttk.Label(q, textvariable=self.alert, style="Muted.TLabel", width=1)
        self.hint.pack(fill="x", pady=px(2, 4))
        self.queue = table(q, [("name", "本地文件", 147), ("status", "进度", 105),
                               ("target", "入库路径", 180), ("detail", "说明", 214)], px)
        self.queue.bind("<Double-Button-1>", lambda _: self.details_dialog())
        self.queue.bind("<Return>", lambda _: self.details_dialog())
        ttk.Label(s, text="快速搜索并试听当前连接的曲库；管理歌单、双向同步或 AI 智能歌单请点击上方「打开曲库与智能歌单」。",
                  style="Muted.TLabel").pack(anchor="w", pady=px(0, 6))
        bar = ttk.Frame(s)
        bar.pack(fill="x", pady=px(0, 4))
        self.query = ttk.Entry(bar)
        self.query.pack(side="left", fill="x", expand=True)
        self.query.bind("<Return>", lambda _: self.find())
        button(bar, "搜索", self.find, accent=True, pad=px(6))
        button(bar, "试听 25 秒", self.play, pad=px(6))
        button(bar, "停止", lambda: self.call("stop_audio", lambda _: self.note("已停止试听")), pad=px(6))
        self.results = table(s, [("title", "歌名", 210), ("artist", "艺人", 135),
                                 ("album", "专辑", 205), ("fmt", "格式", 65)], px)
        self.results.bind("<Double-Button-1>", lambda _: self.play())
        ttk.Label(p, text="查看当前服务器连接参数、测试连通性或更新账号凭据。",
                  style="Muted.TLabel").pack(anchor="w", pady=px(0, 6))
        self.info = ttk.Label(p, textvariable=self.details, justify="left", anchor="nw", wraplength=px(665))
        tools = ttk.Frame(p)
        tools.pack(side="bottom", fill="x")
        button(tools, "测试连接", self.test)
        button(tools, "更新凭据", self.relogin, pad=px(6))
        button(tools, "移除连接", self.remove, side="right")
        self.rescue = ttk.Button(tools, text="清理不可读连接…", command=self.recover_data)
        self.info.pack(fill="both", expand=True, pady=px(2, 10))
        self.toggle_targets(False)

    def toggle_targets(self, show):
        self.manage_button.configure(state="normal" if show else "disabled")
        self.tabs.pack_forget()
        self.empty.pack_forget()
        if show:
            self.tabs.pack(fill="both", expand=True, pady=self.px(6, 0))
        else:
            self.empty.pack(fill="both", expand=True)
        for widget in (self.recover, self.rescue):
            widget.pack_forget()
        if self.unavailable:
            self.recover.pack(pady=self.px(12))
            self.rescue.pack(side="left", padx=self.px(6))

    def clear_rows(self):
        self.items = {}
        for tree in (self.queue, self.results):
            tree.delete(*tree.get_children())

    def sync(self, data):
        self.profiles = {p["id"]: p for p in data["profiles"]}
        self.auto = data["auto"]
        self.unavailable = data["unavailable"]
        self.pick.configure(values=[f"{p['label']}   ·   {p['library_name']}" for p in self.profiles.values()])
        if self.current not in self.profiles:
            self.current = ""
            self.choose(self.auto if self.auto in self.profiles else next(iter(self.profiles), ""))
        else:
            self.choose(self.current)
        self.toggle_targets(bool(self.profiles))

    def choose(self, key):
        if self.current != key:
            self.clear_rows()
            if self.current:
                self.call("stop_audio")
            self.offset = 0
            self.current = key
        if not key:
            self.pick.set("尚未添加连接")
            self.address.set("无法读取部分连接，请检查 Windows 账户。" if self.unavailable else "未绑定曲库")
            self.clear_rows()
            return
        p = self.profiles[key]
        self.pick.current(list(self.profiles).index(key))
        active = key == self.auto
        auto = self.profiles.get(self.auto, {}).get("label", "已关闭")
        role = "管理员" if p["admin"] else "普通用户"
        self.address.set(f"自动入库 · {auto}      当前目录 · {p['root'] or '未设置，不传送文件'}")
        self.auto_button.configure(text="关闭自动入库" if active else "设为自动入库目标",
                                   state="normal" if p["verified"] else "disabled",
                                   style="TButton" if active else "Accent.TButton")
        self.pause_button.configure(text="继续队列" if p["paused"] else "暂停队列")
        counts = p["counts"]
        note = p["blocked"] or p["warning"] or ("已暂停，继续后处理待发送的歌曲" if p["paused"] else "")
        if not note:
            note = (" · ".join(f"{NAMES.get(k,k)} {n}" for k,n in counts.items()) + "    双击查看详情" if counts
                    else "从「我的音乐库」右键发送曲目或专辑。自动入库只处理之后下载的 FLAC。")
        self.alert.set(note)
        self.hint.configure(foreground=ALERT if p["blocked"] or p["warning"] else MUTED)
        self.details.set(
            f"{p['url']}   ·   Navidrome {p['version']}\n"
            f"{p['user']}   ·   {role}   ·   {'API 密钥' if p['kind']=='apiKey' else '密码'}\n"
            f"目标曲库    {p['library_name']}   (#{p['library']})\n"
            f"目录    {p['root'] or '未授权写入'}\n"
            f"示例    {p['example'] if p['verified'] else '只读连接'}\n"
            f"外置歌词    {'开启' if p['lyrics'] else '关闭'}      "
            f"专辑封面    {'仅缺失时添加' if p['cover'] else '关闭'}\n"
            +("可请求按目录扫描" if p["scan_target"] else "等待服务器扫描，不会请求全库扫描或提升权限。"))
        self.load_rows()

    def load_rows(self):
        key, offset = self.current, self.offset
        if not key:
            return

        def receive(rows):
            if self.current != key or self.offset != offset:
                return
            selected = self.queue.selection()
            pos = self.queue.yview()[0]
            self.items = {r["id"]:r for r in rows}
            self.queue.delete(*self.queue.get_children())
            for job, row in self.items.items():
                value = row["result"]
                style = "attention" if value in ("error", "conflict", "offline") else value
                self.queue.insert("", "end", iid=job, values=(row["title"], NAMES[value],
                                  row["destination"], row["detail"]), tags=(style,))
            if selected and selected[0] in self.items:
                self.queue.selection_set(selected[0])
            self.queue.yview_moveto(pos)
            total = sum(self.profiles[key]["counts"].values())
            self.prev.configure(state="normal" if offset else "disabled")
            self.next.configure(state="normal" if total>offset+200 else "disabled")

        self.call("rows", receive, profile=key, offset=offset)

    def turn(self, shift):
        self.offset = max(0, self.offset+shift)
        self.queue.yview_moveto(0)
        self.load_rows()

    def details_dialog(self):
        if self.queue.selection():
            row = self.items[self.queue.selection()[0]]
            messagebox.showinfo("入库详情", f"{row['title']}\n{row['destination']}\n\n"
                                f"{NAMES[row['result']]}   ·   {row['detail']}", parent=self.root)

    def tools(self, section):
        if self.tools_window:
            top = self.tools_window.top
            if top.state() == "iconic":
                top.deiconify()
            top.lift()
            top.focus_force()
            return
        from extension_tools_ui import Tools
        self.tools_window = Tools(self, section)

    def connect(self, local=None):
        if not self.dialog:
            self.dialog = ConnectionDialog(self, local)

    def toggle_auto(self):
        key = self.current
        p = self.profiles[key]
        enable = self.auto != key
        message = ("只发送之后下载并归档成功的 FLAC。不会扫描旧曲目或发送本地转码任务。"
                   f"\n\n{p['label']}  ·  {p['library_name']}\n{p['root']}\n示例路径    {p['example']}"
                   if enable else "将停止为新下载自动排队。")
        if messagebox.askokcancel("设置自动入库", message+"\n\n已排队和已开始下载的任务仍使用原目标。", parent=self.root):
            self.call("auto", lambda _: self.note("已更新自动入库设置"), profile=key if enable else "")

    def pause(self):
        self.call("pause", lambda _: self.note("队列状态已更新"), profile=self.current,
                  value=not self.profiles[self.current]["paused"])

    def retry(self):
        job = next(iter(self.queue.selection()), "")
        if not job and not messagebox.askyesno("重试", "重试当前连接的未完成任务？已传输的歌曲只重新核对。",
                                               parent=self.root):
            return
        self.call("retry", lambda n: self.note(f"已安排 {n} 条重试，暂停的队列需先继续"),
                  profile=self.current, job=job)

    def skip(self):
        key = self.current
        job = next(iter(self.queue.selection()), "")
        if not job:
            return self.note("请先选择一条未完成任务。")
        if messagebox.askokcancel("跳过任务", "停止处理此任务，不删除任何本地或服务器文件。", parent=self.root):
            self.call("skip", lambda n: self.note(f"已跳过 {n} 条"), profile=key, job=job)

    def test(self):
        self.note("正在测试连接…")
        self.call("test", lambda v: self.note("已连接 · Navidrome "+str(v["version"])), profile=self.current)

    def relogin(self):
        p = self.profiles[self.current]
        secret = simpledialog.askstring("更新凭据", f"{p['user']}  ·  {p['url']}\n请输入新的"+
                                        ("密码" if p["kind"]=="password" else "API 密钥"),
                                        show="●", parent=self.root)
        if secret:
            self.call("relogin", lambda _: self.note("凭据已更新，任务仍保留原目标。"),
                      profile=self.current, secret=secret)

    def remove(self):
        p = self.profiles[self.current]
        if messagebox.askyesno("移除连接", f"删除「{p['label']}」在本机的登录凭据、连接与全部队列记录？"
                               "\n这不会删除曲库文件。未完成任务也会从队列移除。", parent=self.root):
            self.call("remove", lambda _: self.note("已删除本机连接"), profile=self.current)

    def recover_data(self):
        for key in self.unavailable:
            if messagebox.askyesno("清除不可读数据", f"无法读取连接 {key[:8]}。请先确认当前 Windows 用户。"
                                   "\n是否永久移除此连接在本机的凭据和任务？", parent=self.root):
                self.call("remove", profile=key)

    def find(self):
        key = self.current
        self.note("正在搜索曲库…")

        def found(rows):
            if key != self.current:
                return
            self.results.delete(*self.results.get_children())
            for r in rows:
                self.results.insert("", "end", iid=r["id"], values=(r["title"],r["artist"],r["album"],r["format"]))
            self.note(f"找到 {len(rows)} 首歌曲，最多显示 80 首。")
        self.call("search", found, profile=key, query=self.query.get())

    def play(self):
        if not self.results.selection():
            return self.note("请先选一首歌。")
        self.note("正在读取试听片段…")
        self.call("play", lambda _: self.note("正在试听，最长 25 秒。"), profile=self.current,
                  song=self.results.selection()[0])

    def select_files(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="手动发送本地成品",
                                            filetypes=[("FLAC 音频","*.flac")])
        if paths:
            self.send_tracks(paths, str(Path(paths[0]).parent))

    def send_tracks(self, paths, local=None):
        self.app.show_page("extensions")
        if not paths:
            return self.note("请先在音乐库选择曲目或专辑。")
        if not self.worker or not self.current:
            return self.note("请先安装、启用组件并添加一条已验证的连接。")
        self.tabs.select(0)
        local = local or self.app.vars["output"].get()
        writable = [p for p in self.profiles.values() if p["verified"]]
        if not writable:
            return self.note("当前只有只读连接。请添加连接并选择要验证的目录。", True)
        if len(writable)==1 and self.current==writable[0]["id"]:
            return self.prepare_files(self.current, paths, local)
        view = tk.Toplevel(self.root)
        view.title("选择发送目标")
        view.transient(self.root)
        self.app.size_window(view, 570, 210, minimum=(430,190))
        box = ttk.Frame(view,padding=self.px(18))
        box.pack(fill="both",expand=True)
        ttk.Label(box,text="本次发送到",font=("Microsoft YaHei UI",11,"bold")).pack(anchor="w")
        choice = ttk.Combobox(box,state="readonly",values=[p["label"]+"  ·  "+p["library_name"] for p in writable])
        choice.pack(fill="x",pady=self.px(10,5))
        choice.current(next((i for i,p in enumerate(writable) if p["id"]==self.current),0))
        ttk.Label(box,text="此选择不会修改自动入库目标。",style="Muted.TLabel").pack(anchor="w")
        bar = ttk.Frame(box)
        bar.pack(side="bottom",fill="x")
        def next_step():
            key = writable[choice.current()]["id"]
            view.destroy()
            if key in self.profiles:
                self.choose(key)
                self.prepare_files(key, paths, local)
        button(bar,"预览路径",next_step,accent=True,side="right")
        button(bar,"取消",view.destroy,side="right",pad=self.px(6))
        view.grab_set()

    def prepare_files(self, key, paths, local):
        self.note("正在校验 FLAC 并生成发送预览…")
        self.call("preview", lambda p: self.preview_files(key, p), profile=key, paths=list(map(str, paths)),
                  local=local)

    def preview_files(self, key, plan):
        if key not in self.profiles or self.closed:
            return
        px = self.px
        p = self.profiles[key]
        view = tk.Toplevel(self.root)
        view.title("发送到 Navidrome")
        view.transient(self.root)
        self.app.size_window(view, 790, 480, minimum=(580, 350))
        box = ttk.Frame(view, padding=px(18))
        box.pack(fill="both", expand=True)
        ttk.Label(box, text=f"{p['label']}   ›   {p['library_name']}", font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
        ttk.Label(box, text=p["root"], wraplength=px(670), style="Muted.TLabel").pack(anchor="w", pady=px(3, 9))
        bar = ttk.Frame(box)
        bar.pack(side="bottom", fill="x", pady=px(9, 0))

        def accept():
            view.destroy()
            self.choose(key)
            self.call("enqueue", lambda v: self.note(f"已加入 {v['added']} 首，已有 {v['duplicates']} 条相同记录。"),
                      profile=key, token=plan["token"])
        if plan["files"]:
            button(bar, "确认发送", accept, accent=True, side="right")
        button(bar, "取消", view.destroy, side="right", pad=px(6))
        ttk.Label(bar, text=f"{len(plan['files'])} 首可发送，{len(plan['skipped'])} 首跳过。不会覆盖同名文件。",
                  style="Muted.TLabel").pack(side="left")
        tree = table(box, [("name","本地文件",160),("path","目标路径",310),("side","配套文件",150)], px)
        for item in plan["files"]:
            tree.insert("", "end", values=(item["name"],item["relative"],
                        "只核对" if item["inside"] else "、".join(item["sides"])))
        for skipped in plan["skipped"]:
            tree.insert("", "end", values=(skipped,"已跳过",""), tags=("attention",))
        view.grab_set()


class ConnectionDialog:
    def __init__(self, center, local=None):
        self.local = local or {}
        self.center = center
        self.closed = False
        self.step = 1
        self.scan_cancel = self.scan_timer = None
        self.scanning = self.url_edited = False
        self.auto_label = ""
        self.discovered = {}
        self.top = top = tk.Toplevel(center.root)
        px = center.px
        top.title("添加 Navidrome 连接")
        top.transient(center.root)
        center.app.size_window(top, 660, 538, minimum=(560, 480))
        top.protocol("WM_DELETE_WINDOW", self.close)
        body = ttk.Frame(top, padding=px(22, 16))
        body.pack(fill="both", expand=True)
        self.title = ttk.Label(body, text="1 / 2    登录服务器", font=("Microsoft YaHei UI", 15, "bold"))
        self.title.pack(anchor="w", pady=px(0, 10))
        self.bar = ttk.Frame(body)
        self.bar.pack(side="bottom", fill="x", pady=px(0, 2))
        self.message = ttk.Label(body, text="", style="Muted.TLabel", wraplength=px(510))
        self.message.pack(side="bottom", anchor="w", pady=px(6))
        self.next = button(self.bar, "登录并查找曲库", self.discover, side="right", accent=True)
        self.cancel = button(self.bar, "取消", self.close, side="right", pad=px(8))
        self.fields = ttk.Frame(body)
        self.fields.pack(fill="both", expand=True)
        self.fields.columnconfigure(1, weight=1)
        self.label = self.row(0, "连接名称")
        ttk.Label(self.fields, text="服务器地址").grid(row=1, column=0, sticky="w", padx=px(0, 12), pady=px(5))
        self.url = ttk.Combobox(self.fields, state="normal")
        self.url.grid(row=1, column=1, columnspan=1, sticky="ew", pady=px(5))
        self.url.set(self.local.get("url", "http://127.0.0.1:4533"))
        self.url.bind("<KeyRelease>", lambda _: setattr(self, "url_edited", True))
        self.url.bind("<<ComboboxSelected>>", self.on_url_selected)
        self.scan_button = ttk.Button(self.fields, text="扫描局域网", command=self.start_lan_scan, width=0)
        self.scan_button.grid(row=1, column=2, padx=px(6, 0))
        if self.local:
            self.auto_label = "本机 Navidrome"
            self.label.insert(0, self.auto_label)
        self.kind = self.row(2, "认证方式", ["用户名与密码", "API 密钥"])
        self.user = self.row(3, "用户名")
        self.secret = self.row(4, "密码或密钥")
        self.secret.configure(show="●")
        self.kind.bind("<<ComboboxSelected>>", lambda _: self.user.configure(
            state="disabled" if self.kind.current() else "normal"))
        self.tip(5, "支持自动识别局域网中的 Navidrome 地址（默认端口 4533），也可手动输入完整地址或 HTTPS 子路径。"
                    "账号和密码需手动填写。HTTP 仅应在可信局域网内使用。")
        self.label.focus_set()
        self.busy = False
        top.grab_set()
        if not self.local and getattr(center.app, "interactive", True):
            self.scan_timer = top.after(50, lambda: self.start_lan_scan(automatic=True))

    def row(self, i, text, values=None):
        px = self.center.px
        ttk.Label(self.fields, text=text).grid(row=i, column=0, sticky="w", padx=px(0, 12), pady=px(5))
        if values:
            field = ttk.Combobox(self.fields, state="readonly", values=values)
            field.current(0)
        else:
            field = ttk.Entry(self.fields)
        field.grid(row=i, column=1, columnspan=2, sticky="ew", pady=px(5))
        return field

    def tip(self, i, text):
        ttk.Label(self.fields, text=text, style="Muted.TLabel", wraplength=self.center.px(520)).grid(
            row=i, column=0, columnspan=3, sticky="w", pady=self.center.px(8, 0))

    def _update_server_label(self, server):
        if self.label.get().strip() in ("", self.auto_label):
            self.auto_label = ("本机 Navidrome" if server.host == "127.0.0.1"
                               else f"局域网 Navidrome ({server.host})")
            self.label.delete(0, "end")
            self.label.insert(0, self.auto_label)

    def on_url_selected(self, event=None):
        self.url_edited = True
        server = self.discovered.get(self.url.get())
        if server:
            self._update_server_label(server)

    def _cancel_lan_scan(self):
        if self.scan_cancel:
            self.scan_cancel.set()
        if self.scan_timer is not None:
            self.top.after_cancel(self.scan_timer)
            self.scan_timer = None
        self.scanning = False
        if not self.closed and self.step == 1 and self.scan_button.winfo_exists():
            self.scan_button.configure(text="扫描局域网", state="disabled" if self.busy else "normal")

    def start_lan_scan(self, *, automatic=False):
        if self.closed or self.step != 1 or self.scanning or self.busy:
            return
        ports = [lan_discovery.DEFAULT_PORT]
        try:
            port = urlsplit(self.url.get().strip()).port
            if port and port not in ports:
                ports.append(port)
        except ValueError:
            pass
        self._cancel_lan_scan()
        self.scan_cancel = cancel = threading.Event()
        self.scanning = True
        self.scan_button.configure(state="disabled", text="扫描中…")
        self.message.configure(text="正在自动扫描局域网内的 Navidrome 服务器…", foreground=MUTED)
        results = queue.SimpleQueue()

        def scan():
            try:
                servers = lan_discovery.discover_lan_servers(ports=tuple(ports), cancel=cancel)
                results.put((cancel, servers, None))
            except Exception as error:
                results.put((cancel, [], error))

        def poll():
            try:
                if self.closed or not self.top.winfo_exists() or cancel is not self.scan_cancel:
                    return
                try:
                    token, servers, error = results.get_nowait()
                except queue.Empty:
                    self.scan_timer = self.top.after(80, poll)
                    return
                self.scan_timer = None
                if not token.is_set():
                    self.finish_lan_scan(servers, error, automatic)
            except tk.TclError:
                return

        threading.Thread(target=scan, daemon=True).start()
        self.scan_timer = self.top.after(80, poll)

    def finish_lan_scan(self, servers, error, automatic):
        self.scanning = False
        if self.closed or self.step != 1:
            return
        if self.scan_button.winfo_exists():
            self.scan_button.configure(text="扫描局域网", state="disabled" if self.busy else "normal")
        self.discovered = {s.url: s for s in servers}
        self.url.configure(values=[s.url for s in servers])
        if servers:
            first = servers[0]
            if not self.url_edited and self.url.get().strip() in ("", "http://127.0.0.1:4533"):
                self.url.set(first.url)
                self._update_server_label(first)
                if not self.user.instate(["disabled"]):
                    self.user.focus_set()
            if len(servers) == 1:
                version = f" (v{first.version})" if first.version else ""
                text = f"已识别服务器：{first.url}{version}，请手动填写账号和密码。"
            else:
                text = f"已识别 {len(servers)} 台局域网服务器，可在地址下拉框切换，请手动填写账号和密码。"
        else:
            text = "未在局域网默认端口（4533）发现 Navidrome，可手动输入地址或点击「扫描局域网」重试。"
        if not self.busy:
            self.message.configure(text=text, foreground=MUTED)

    def set_busy(self, busy, text):
        self.busy = busy
        self.message.configure(text=text, foreground=MUTED if busy else ALERT)
        self.next.configure(state="disabled" if busy else "normal")
        self.cancel.configure(state="disabled" if busy else "normal")
        if self.step == 1 and self.scan_button.winfo_exists():
            self.scan_button.configure(state="disabled" if busy or self.scanning else "normal")

    def discover(self):
        self._cancel_lan_scan()
        label = self.label.get().strip()
        if not label or not self.secret.get():
            return self.set_busy(False, "请填写连接名称和登录信息。")
        url = self.url.get().strip()
        try:
            server = urlsplit(url)
        except ValueError:
            return self.set_busy(False, "请检查服务器地址。")
        if server.scheme == "http" and server.hostname not in ("127.0.0.1", "localhost", "::1"):
            if not messagebox.askokcancel("未加密的连接", "HTTP 无法保护账号、密钥和播放内容。"
                                          "请只在可信网络使用。继续连接？", parent=self.top):
                return
        self.label_text = label
        self.set_busy(True, "正在检查登录信息和可用曲库…")
        if not self.center.call("discover", self.connected, url=url, user=self.user.get(), secret=self.secret.get(),
                                kind="apiKey" if self.kind.current() else "password"):
            self.set_busy(False, "扩展繁忙或已停止，请稍后重试。")
        self.secret.delete(0, "end")

    def connected(self, info):
        self._cancel_lan_scan()
        if self.center.dialog is not self:
            return
        self.step = 2
        self.info = info
        px = self.center.px
        for child in self.fields.winfo_children():
            child.destroy()
        self.title.configure(text="2 / 2    选择音乐库")
        self.libraries = self.row(0, "授权曲库", [f"{p['name']}  (#{p['id']})" for p in info["folders"]])
        self.location = self.row(1, "对应目录")
        self.location.grid_configure(columnspan=1)
        if info["url"] == self.local.get("url") and len(info["folders"]) == 1:
            self.location.insert(0,self.local.get("music",""))
        ttk.Button(self.fields, text="浏览…", command=self.browse, width=0).grid(row=1, column=2, padx=px(6, 0))
        self.layout = self.row(2, "入库路径", list(LAYOUTS))
        self.template = self.row(3, "自定义模板")
        self.template.insert(0, "{album_artist}/{album}/{title}")
        self.template.configure(state="disabled")
        self.layout.bind("<<ComboboxSelected>>", lambda _: self.template.configure(
            state="normal" if LAYOUTS[self.layout.get()]=="custom" else "disabled"))
        self.lyrics, self.cover = tk.BooleanVar(self.top, True), tk.BooleanVar(self.top, True)
        group = ttk.Frame(self.fields)
        group.grid(row=4, column=0, columnspan=3, sticky="w", pady=px(5))
        ttk.Checkbutton(group, text="附带同名及多语言 LRC / TTML", variable=self.lyrics).pack(side="left")
        ttk.Checkbutton(group, text="补充缺失的专辑封面", variable=self.cover).pack(side="left", padx=px(14, 0))
        self.tip(5, "目录留空仍可试听和管理歌单。要入库，请选该曲库对应的本机或共享目录。"
                    "验证时会写入并清理一首临时测试曲，成功后留一个 32 字节的目录标记。"
                    + ("" if info["admin"] else "普通账号需要服务器在 35 秒内自动扫描。"))
        self.next.configure(text="验证并保存连接", command=self.add)
        self.set_busy(False, "")
        self.message.configure(foreground=MUTED, text=f"{info['user']}   ·   Navidrome {info['version']}   ·   "+
                               ("管理员" if info["admin"] else "普通账号"))

    def browse(self):
        path = filedialog.askdirectory(parent=self.top, title="选择与服务器音乐库对应的现有目录", mustexist=True)
        if path:
            self.location.delete(0, "end")
            self.location.insert(0, str(Path(path)))

    def add(self):
        root = self.location.get().strip()
        library = self.info["folders"][self.libraries.current()]
        if root and not messagebox.askokcancel(
                "验证目录映射", f"{self.info['url']}\n{library['name']}\n{root}\n\n"
                "允许写入临时测试曲、请求扫描并验证此目录？验证成功后仍需单独启用自动入库。", parent=self.top):
            return
        self.set_busy(True, "等待服务器识别测试曲目，通常需要几秒…" if root else "正在保存只读连接…")
        if not self.center.call("add", self.saved, token=self.info["token"], label=self.label_text,
                                library=library["id"], root=root, layout=LAYOUTS[self.layout.get()],
                                template=self.template.get(), lyrics=self.lyrics.get(), cover=self.cover.get()):
            self.set_busy(False, "扩展繁忙或已停止，请稍后重试。")

    def saved(self, data):
        if self.center.dialog is not self:
            return
        self.center.current = data["id"]
        self.center.clear_rows()
        self.center.offset = 0
        self.center.tabs.select(0)
        self.center.note("已保存此连接。只有手动设置为自动入库目标后，才会自动发送新下载。")
        self.busy = False
        self.close()

    def close(self, force=False):
        if self.closed:
            return
        if not force and self.busy and self.center.worker and self.center.worker.proc.poll() is None:
            return
        self.closed = True
        self._cancel_lan_scan()
        if not force and self.center.worker and self.center.worker.proc.poll() is None:
            self.center.call("forget")
        self.center.dialog = None
        self.top.destroy()
