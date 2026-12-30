"""Playlist UI for the optional Navidrome worker. No model or provider SDK in the host."""

import tkinter as tk
import webbrowser
from tkinter import messagebox, simpledialog, ttk
from urllib.parse import urlsplit

from extension_ui import button, table

# UI hints only. Credentials and endpoint validation stay in the component.
PROVIDERS = {
    "deepseek": ("DeepSeek", "https://api.deepseek.com", ("deepseek-flash", "deepseek-v4-pro")),
    "minimax_cn": (
        "MiniMax 国内站",
        "https://api.minimax.cn/v1",
        ("MiniMax-M4", "MiniMax-M4-Highspeed"),
    ),
    "minimax": ("MiniMax 国际站", "https://api.minimax.io/v1", ("MiniMax-M4", "MiniMax-M4-Highspeed")),
    "responses": ("OpenAI Responses / 兼容", "https://api.openai.com/v1", ("gpt-4.1-mini",)),
    "gemini": ("Gemini", "https://generativelanguage.googleapis.com/v1beta", ("",)),
    "chat": ("Chat Completions 兼容", "", ("",)),
}
LABELS = {
    "genre": "风格",
    "mood": "情绪",
    "voice": "人声",
    "language": "语言",
    "instruments": "乐器",
    "energy": "节奏与能量",
    "scene": "场景",
}


def span(row, **opts):
    label = ttk.Label(row, style="Muted.TLabel", width=1, **opts)
    label.pack(side="left", fill="x", expand=True)
    return label


def number(row, label, value, cap, px):
    ttk.Label(row, text=label).pack(side="left", padx=px(6, 4))
    box = ttk.Spinbox(row, width=4, from_=1, to=cap)
    box.set(str(value))
    box.pack(side="left")
    return box


def integer(box, cap):
    text = box.get().strip()
    if not text.isdecimal() or len(text) > 4 or not 1 <= int(text) <= cap:
        raise ValueError(f"请输入 1 至 {cap} 的整数")
    return int(text)


class SmartPage:
    def __init__(self, tools, page):
        self.tools, self.page = tools, page
        self.top, self.px = tools.top, tools.px
        px, line = self.px, tools.line
        self.config, self.catalog, self.seeds, self.plan = {}, None, [], None
        self.offset, self.query, self.visible = 0, "", []
        self.use_ai = tk.BooleanVar(self.top)
        header = line(page, 0)
        self.read_button = button(header, "读取曲库", self.scan, accent=True)
        button(header, "AI 设置…", self.preferences, side="right")
        self.summary = span(header, text="   从服务器读取歌名和标签即可选歌，也可以按需识别曲风。")
        self.nav = nav = line(page, 7)
        ttk.Label(nav, text="搜索或按特征筛选").pack(side="left")
        self.filter = ttk.Combobox(nav, width=12)
        self.filter.pack(side="left", fill="x", expand=True, padx=px(7))
        for event in ("<Return>", "<<ComboboxSelected>>"):
            self.filter.bind(event, lambda _: self.find())
        button(nav, "筛选", self.find)
        button(nav, "全部", lambda: self.find(reset=True), pad=px(4))
        self.back = button(nav, "上页", lambda: self.turn(-1), pad=px(12))
        self.forward = button(nav, "下页", lambda: self.turn(1), pad=px(4))
        self.page_no = ttk.Label(nav, width=12, anchor="center")
        self.page_no.pack(side="right")
        self.results = results = ttk.Frame(page)
        button(results, "返回曲库", self.show_library)
        button(results, "新建歌单…", self.save, accent=True, side="right")
        button(results, "移出预览", self.remove, side="right", pad=px(5))
        self.outcome = span(results)

        # Reserve the controls before the expandable table so short windows remain usable.
        fields = line(page, 6, True)
        ttk.Label(fields, text="选歌偏好").pack(side="left")
        button(fields, "生成预览", self.preview, side="right", accent=True)
        self.ai_check = ttk.Checkbutton(fields, text="AI 理解描述", variable=self.use_ai)
        self.ai_check.pack(side="right", padx=px(8))
        self.prompt = ttk.Entry(fields, width=12)
        self.prompt.pack(side="left", fill="x", expand=True, padx=px(8, 0))
        self.prompt.bind("<Return>", lambda _: self.preview())
        self.count = number(fields, "首数", 20, 100, px)
        self.per_artist = number(fields, "每位艺人最多", 2, 100, px)

        seedbar = line(page, 6, True)
        button(seedbar, "设为参考曲", self.use_selected)
        button(seedbar, "清空", lambda: self.set_seeds([]), pad=px(4))
        self.seed_hint = span(seedbar)
        self.set_seeds([])

        actions = line(page, 7, True)
        button(actions, "试听", self.listen)
        button(actions, "停止", lambda: tools.request("stop_audio"), pad=px(4))
        button(actions, "特征与出处", self.inspect, pad=px(4))
        self.enrich_button = button(actions, "识别所选…", self.identify, side="right")
        self.ai_hint = span(actions)
        self.limit = number(actions, "本次最多", 10, 30, px)
        ttk.Label(actions, text="首").pack(side="left", padx=px(5, 8))
        self.set_config({})
        self.note = note = line(page, 5)
        self.hint = span(
            note, text="按已有标签选歌，例如「摇滚 夜晚 -现场」。可选 1 至 3 首参考曲，双击查看出处。"
        )
        self.tree = table(
            page,
            [
                ("title", "歌名", 160),
                ("artist", "艺人", 116),
                ("tags", "特征", 220),
                ("source", "依据", 90),
                ("reason", "专辑", 140),
            ],
            px,
        )
        self.tree.configure(selectmode="extended")
        self.tree.bind("<Double-1>", lambda _: self.inspect())
        self.tree.bind("<Return>", lambda _: self.inspect())
        self.tree.bind(
            "<<TreeviewSelect>>",
            lambda _: self.enrich_button.configure(
                text="识别所选…" if self.tree.selection() else "识别本页…"
            ),
        )
        self.turn_state()
        self.ai_check.configure(state="disabled")
        tools.tabs.bind("<<NotebookTabChanged>>", self.enter, add="+")

    def enter(self, *_):
        if (
            self.tools.tabs.select() == str(self.page)
            and "configured" not in self.config
            and not self.tools.busy
        ):
            self.call("info", self.set_config)

    def call(self, action, done=None, **kwargs):
        self.tools.request(
            "mix", done, action=action, can_cancel=action in ("scan", "enrich", "preview"), **kwargs
        )

    def set_config(self, cfg):
        self.config = cfg
        if cfg.get("configured"):
            mode = "联网检索" if cfg["web"] else "模型推断"
            text = f"{mode} · {cfg['model'][:22]} · 今日余 {cfg['remaining']} 次"
            self.ai_check.configure(state="normal")
        else:
            text = "不使用 AI 也可生成歌单"
            self.use_ai.set(False)
            self.ai_check.configure(state="disabled")
        self.ai_hint.configure(text="   " + text)

    def set_seeds(self, rows):
        if self.tools.busy:
            return
        if len(rows) > 3:
            self.tools.status("一次最多选 3 首参考曲。", True)
            return
        self.seeds = rows
        hint = (
            ("参考曲  " + "、".join(s["title"] for s in rows))
            if rows
            else "可多选参考曲。参考曲本身不加入歌单。"
        )
        self.seed_hint.configure(text="   " + hint)

    def seed_from_library(self, row):
        if self.tools.busy:
            return
        self.tools.tabs.select(self.page)
        self.set_seeds([row])
        if not self.catalog:
            self.scan()
        else:
            self.show_library()

    def scan(self):
        if self.tools.busy:
            return
        self.catalog, self.plan, self.query = None, None, ""
        self.filter.set("")
        self.draw([])
        self.show_library()
        self.summary.configure(text="   正在读取当前连接的曲库…")
        self.call(
            "scan", self.loaded, on_failure=lambda _: self.summary.configure(text="   请重新读取曲库。")
        )

    def loaded(self, data, notice="", error=False):
        self.catalog = data
        if "config" in data:
            self.set_config(data["config"])
        self.read_button.configure(text="刷新曲库")
        self.filter.configure(values=data["groups"])
        self.summary.configure(
            text=f"   曲库 {data['total']} 首  ·  AI 缓存 {data['cached']} 首"
            + ("  ·  仅读取了部分曲目" if data["partial"] else "")
        )
        self.show_library()
        if notice:
            self.tools.status(notice, error)
        elif data["total"] == 0:
            self.tools.status("当前曲库没有可用歌曲。请先检查连接和服务器扫描状态。")
        else:
            self.tools.status(
                "选择曲目可以识别曲风。未选择时，「识别本页」只处理当前页中符合条件的歌曲。"
            )

    def show_library(self):
        if self.tools.busy:
            return
        self.plan = None
        self.results.pack_forget()
        if not self.nav.winfo_manager():
            self.nav.pack(before=self.note, fill="x", pady=self.px(7, 0))
        self.hint.configure(
            text="从已读曲库中选歌。例如「+摇滚 夜晚 -现场」表示必须摇滚、偏好夜晚、排除现场。"
        )
        self.enrich_button.configure(state="normal")
        self.draw((self.catalog or {}).get("songs", []))
        self.turn_state()

    def turn_state(self):
        data = self.catalog or {}
        self.offset, total = data.get("offset", 0), data.get("matches", 0)
        self.back.configure(state="normal" if self.offset > 0 else "disabled")
        self.forward.configure(state="normal" if self.offset + 80 < total else "disabled")
        self.page_no.configure(text=f"{self.offset // 80 + 1} / {max(1, (total + 79) // 80)} 页")

    def find(self, reset=False):
        if not self.catalog:
            self.tools.status("请先读取曲库。", True)
            return
        if not self.tools.busy:
            if reset:
                self.filter.set("")
            self.query = self.filter.get().strip()
            self.call("page", self.loaded, query=self.query)

    def turn(self, delta):
        self.call("page", self.loaded, query=self.query, offset=max(0, self.offset + 80 * delta))

    def draw(self, rows):
        self.visible = rows
        self.tree.delete(*self.tree.get_children())
        self.tree.heading("reason", text="入选原因" if self.plan else "专辑")
        for i, row in enumerate(rows):
            self.tree.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    row["title"],
                    row["artist"],
                    row["tags"] or "—",
                    row["source"],
                    row["reason"] if self.plan else row["album"],
                ),
            )
        self.tree.yview_moveto(0)
        self.enrich_button.configure(text="识别本页…")

    def selected(self):
        rows = [self.visible[int(k)] for k in self.tree.selection()]
        if not rows:
            self.tools.status("请先在表格中选曲。", True)
        return rows

    def use_selected(self):
        if rows := self.selected():
            self.set_seeds(rows)

    def listen(self):
        if rows := self.selected():
            self.call("play", song=rows[0]["id"])

    def inspect(self):
        if rows := self.selected():
            self.call("detail", self.detail, song=rows[0]["id"])

    def identify(self):
        if self.tools.busy or self.plan:
            return
        if not self.catalog:
            self.tools.status("请先读取曲库。", True)
            return
        if not self.config.get("configured"):
            self.preferences()
            return
        try:
            limit = integer(self.limit, 30)
        except ValueError as exc:
            self.tools.status(str(exc), True)
            return
        ids = [s["id"] for s in (self.selected() if self.tree.selection() else self.visible)]
        self.call("prepare", self.confirm, ids=ids, limit=limit)

    def confirm(self, data):
        cfg = data["config"]
        self.set_config(cfg)
        tracks = data["tracks"]
        mode = "联网检索" if cfg["web"] else "模型推断"
        title = f"{mode}  ·  {len(tracks)} 首  ·  最多 {data['requests']} 次请求"
        _, body, dismiss = self.dialog("确认发送曲目资料", 680, 426)
        self.tools.heading(body, title)
        self.tools.hint(
            body,
            f"{cfg['model']}   ·   {cfg['base']}\n"
            "仅发送下列文字资料，不上传音频。请求可能计费，已提交的请求无法撤回。",
        )
        actions = self.tools.line(body, 10, True)

        def run():
            dismiss()
            self.call("enrich", self.enriched, token=data["token"], on_failure=self.refresh_after_error)

        button(actions, "确认发送", run, side="right", accent=True)
        button(actions, "取消", dismiss, side="right", pad=self.px(6))
        listing = table(
            body,
            [
                ("title", "歌名", 165),
                ("artist", "艺人", 124),
                ("album", "专辑", 154),
                ("year", "年份", 65),
                ("duration", "秒", 64),
            ],
            self.px,
        )
        for row in tracks:
            listing.insert("", "end", values=[row.get(k, "—") for k in listing["columns"]])

    def refresh_after_error(self, error):
        def done(cfg):
            self.set_config(cfg)
            self.tools.status(error, True)

        self.call("info", done)

    def enriched(self, result):
        self.set_config(result["config"])
        notice = f"已识别 {result['added']} 首，依据不足 {result['skipped']} 首。{result['error']}"

        def updated(data):
            if not data["songs"] and self.offset:
                self.call(
                    "page", lambda d: self.loaded(d, notice, bool(result["error"])), query=self.query
                )
            else:
                self.loaded(data, notice, bool(result["error"]))

        self.call("page", updated, query=self.query, offset=self.offset)

    def preview(self):
        if self.tools.busy:
            return
        if not self.catalog:
            self.tools.status("请先读取曲库。", True)
            return
        try:
            count = integer(self.count, 100)
            per_artist = integer(self.per_artist, 100)
        except ValueError as exc:
            self.tools.status(str(exc), True)
            return
        text = self.prompt.get().strip()
        ai = self.use_ai.get()
        if ai:
            if not text or len(text) > 400:
                self.tools.status("请用 1 至 400 个字描述歌单。", True)
                return
            cfg = self.config
            if not messagebox.askyesno(
                "确认理解歌单描述",
                f"向 {cfg['base']} 的 {cfg['model']} 发送以下文字？\n\n{text}\n\n"
                "只发送这段描述，调用 1 次，可能计费。请勿填写个人资料。"
                "若描述中指定了数量，以描述为准。",
                parent=self.top,
                default="no",
            ):
                return
        if self.plan:
            self.show_library()
        self.call(
            "preview",
            self.generated,
            text=text,
            count=count,
            per_artist=per_artist,
            seeds=[s["id"] for s in self.seeds],
            use_ai=ai,
            on_failure=self.refresh_after_error,
        )

    def generated(self, result):
        self.set_config(result["config"])
        self.plan = result
        self.nav.pack_forget()
        self.results.pack(before=self.note, fill="x", pady=self.px(7, 0))
        self.enrich_button.configure(state="disabled")
        rules = result["rules"]
        label = "   ".join(
            title + " " + "、".join(rules[k])
            for k, title in (("require", "必须"), ("prefer", "偏好"), ("exclude", "排除"))
            if rules[k]
        )
        self.hint.configure(text=label or "按参考曲的共有特征选歌。")
        self.render_plan()

    def render_plan(self):
        songs, count = self.plan["songs"], self.plan["count"]
        self.draw(songs)
        n = len(songs)
        self.outcome.configure(
            text=f"   预览 {n} / {count} 首   ·   每位艺人最多 {self.plan['per_artist']} 首"
        )
        self.tools.status(
            (f"比目标少 {count - n} 首，可放宽条件或补充曲目特征。" if n < count else "")
            + "双击查看特征和出处。确认新建前不会写入服务器。"
        )

    def remove(self):
        if not self.tools.busy and self.plan and (rows := self.selected()):
            gone = {r["id"] for r in rows}
            self.plan["songs"] = [r for r in self.visible if r["id"] not in gone]
            self.render_plan()

    def save(self):
        if self.tools.busy or not self.plan:
            return
        if not self.visible:
            self.tools.status("没有可保存的歌曲。", True)
            return
        name = simpledialog.askstring("新建普通歌单", "输入新歌单名称", parent=self.top)
        if not name or not name.strip():
            return
        name = " ".join(name.split())
        if not messagebox.askyesno(
            "确认新建歌单",
            f"在「{self.tools.profile['label']}」创建「{name}」？\n"
            f"将按预览顺序保存 {len(self.visible)} 首歌曲，不覆盖已有歌单。",
            parent=self.top,
            default="no",
        ):
            return

        def saved(data):
            self.show_library()
            self.tools.status(
                f"已创建并核对「{data['name']}」的 {data['count']} 首歌曲，可在「曲库与歌单」中获取。"
            )

        self.call(
            "save", saved, name=name, token=self.plan["token"], ids=[r["id"] for r in self.visible]
        )

    def dialog(self, title, width, height):
        dlg = tk.Toplevel(self.top)
        dlg.title(title)
        dlg.transient(self.top)
        self.tools.center.app.size_window(dlg, width, height, minimum=(width - 40, height - 30))
        body = ttk.Frame(dlg, padding=self.px(18, 12))
        body.pack(fill="both", expand=True)

        def dismiss(*_):
            dlg.destroy()
            if not self.tools.closed:
                self.top.grab_set()

        dlg.protocol("WM_DELETE_WINDOW", dismiss)
        dlg.bind("<Escape>", dismiss)
        dlg.grab_set()
        return dlg, body, dismiss

    def detail(self, data):
        dlg, body, dismiss = self.dialog("特征与出处", 680, 500)
        ai = data["ai"] or {}
        button(self.tools.line(body, 5, True), "关闭", dismiss, side="right")
        fields = [
            data["title"] + "  ·  " + data["artist"],
            data["album"],
            "曲库标签及版本信息    " + ("、".join(data["native"]) or "暂无"),
            data["source"] + "    " + ai.get("model", ""),
        ]
        if ai:
            fields.extend(
                label + "    " + "、".join(ai["tags"][key])
                for key, label in LABELS.items()
                if ai["tags"].get(key)
            )
            fields.append("AI 结果仅供参考，保存在本机，不修改音频标签。")
        links = self.tools.line(body, 6, True)
        for i, url in enumerate(ai.get("sources", []), 1):
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.hostname:
                continue

            def visit(link=url):
                if messagebox.askyesno(
                    "打开外部来源", f"是否用浏览器打开此链接？\n\n{link}", parent=dlg, default="no"
                ):
                    webbrowser.open(link)

            ttk.Button(links, text=f"来源 {i}    {parts.hostname[:50]}", command=visit).pack(fill="x")
        box = ttk.Frame(body)
        box.pack(fill="both", expand=True)
        view = tk.Text(
            box,
            wrap="word",
            font=("PingFang SC", 12),
            relief="flat",
            padx=self.px(8),
            pady=self.px(6),
            spacing3=self.px(5),
            width=1,
            height=4,
        )
        bar = ttk.Scrollbar(box, orient="vertical", command=view.yview)
        view.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        view.pack(fill="both", expand=True)
        view.insert("end", "\n".join(x for x in fields if x))
        view.configure(state="disabled")

    def preferences(self):
        self.call("info", self.settings)

    def settings(self, cfg):
        self.set_config(cfg)
        dlg, body, dismiss = self.dialog("智能歌单 · AI 设置", 660, 520)
        px, tools = self.px, self.tools
        tools.heading(body, "选择 AI 服务")
        tools.hint(
            body,
            "只对当前连接生效。保存后不会自动请求。每次发送前可核对内容，API 费用按服务商规则计算。",
        )
        provider = ttk.Combobox(
            tools.line(body), state="readonly", values=[v[0] for v in PROVIDERS.values()]
        )
        provider.pack(fill="x")
        provider.current(list(PROVIDERS).index(cfg.get("provider", "deepseek")))
        row = tools.line(body, 8)
        ttk.Label(row, text="基础地址", width=12).pack(side="left")
        base = ttk.Entry(row)
        base.pack(side="left", fill="x", expand=True)
        row = tools.line(body, 8)
        ttk.Label(row, text="模型", width=12).pack(side="left")
        model = ttk.Combobox(row)
        model.pack(side="left", fill="x", expand=True)
        row = tools.line(body, 8)
        ttk.Label(row, text="API Key", width=12).pack(side="left")
        secret = ttk.Entry(row, show="●")
        secret.pack(side="left", fill="x", expand=True)
        tools.hint(body, "密钥在本机加密保存，由 macOS 钥匙串保护。同一服务和地址可留空沿用，切换地址请重新填写。")
        row = tools.line(body)
        web = tk.BooleanVar(dlg)
        allow = ttk.Checkbutton(row, text="联网检索曲风", variable=web)
        allow.pack(side="left")
        daily = number(row, "每天最多请求", cfg.get("daily", 30), 500, px)
        usage = ttk.Label(row, text=f"次    ·    已用 {cfg['used']} 次")
        usage.pack(side="left", padx=px(6))
        info = ttk.Label(body, style="Muted.TLabel", wraplength=px(556), justify="left")
        info.pack(fill="x", pady=px(8, 2))

        def kind():
            return list(PROVIDERS)[provider.current()]

        def preset(event=None):
            code = kind()
            _, url, choices = PROVIDERS[code]
            same = code == cfg.get("provider")
            base.configure(state="normal")
            base.delete(0, "end")
            base.insert(0, cfg["base"] if same else url)
            if code in ("deepseek", "minimax", "minimax_cn", "gemini"):
                base.configure(state="readonly")
            model.configure(state="readonly" if code == "deepseek" else "normal", values=choices)
            model.set(cfg["model"] if same else choices[0])
            secret.delete(0, "end")
            web.set(same and cfg["web"])
            allow.configure(state="normal" if code in ("responses", "deepseek") else "disabled")
            info.configure(
                text={
                    "deepseek": "开启后每首最多请求两次，分别用于搜索和分析。搜索另计费，缺少依据的歌曲将跳过。",
                    "responses": "联网检索需要模型支持 web_search，并在回复中提供可点击的来源。",
                    "chat": "请填写可信的 HTTPS 基础地址（不含 /chat/completions）和模型。仅支持文本推断。",
                }.get(code, "此模式使用文本推断，不提供联网出处。")
                + " 缓存保留 90 天，可随时清除。"
            )

        preset()
        provider.bind("<<ComboboxSelected>>", preset)
        actions = tools.line(body, 6, True)
        alert = ttk.Label(body, wraplength=px(550), style="Error.Muted.TLabel")
        alert.pack(fill="x", pady=px(4, 0))

        def save(test=False):
            if tools.busy:
                return
            try:
                limit = integer(daily, 500)
            except ValueError as error:
                alert.configure(text=str(error))
                return
            if not model.get().strip() or not base.get().strip():
                alert.configure(text="请填写服务地址和模型名称。")
                return

            if test and not messagebox.askyesno(
                "测试 AI 接口",
                f"将向 {base.get().strip()} 的 {model.get().strip()} 发送一段固定示例。\n\n"
                "「选一些摇滚歌曲，不要现场版」\n\n消耗 1 次请求，可能计费。不读取曲库，不调用联网检索。"
                "\n测试不会保存设置，继续吗？",
                default="no",
                parent=dlg,
            ):
                return

            def complete(current):
                self.set_config(current)
                if test:
                    if dlg.winfo_exists():
                        usage.configure(text=f"次    ·    已用 {current['used']} 次")
                        alert.configure(
                            text="模型已返回有效的选歌规则。点击「保存设置」后生效。", style="Success.Muted.TLabel"
                        )
                    return
                if dlg.winfo_exists():
                    dismiss()
                tools.status("AI 设置已加密保存。仅在确认发送后调用。")

            def failed(error):
                if dlg.winfo_exists():
                    alert.configure(text=error, style="Error.Muted.TLabel")
                if test:

                    def refresh(current):
                        self.set_config(current)
                        if dlg.winfo_exists():
                            usage.configure(text=f"次    ·    已用 {current['used']} 次")
                        tools.status(error, True)

                    self.call("info", refresh)

            alert.configure(text="正在测试…" if test else "正在保存…", style="Muted.TLabel")
            self.call(
                "test" if test else "configure",
                complete,
                on_failure=failed,
                provider=kind(),
                base=base.get().strip(),
                secret=secret.get().strip(),
                model=model.get().strip(),
                web=web.get(),
                daily=limit,
            )

        def erase(what):
            if tools.busy:
                return
            note = (
                "清除本机此连接的所有 AI 特征和出处？不影响音乐或服务器歌单。"
                if what == "clear"
                else "移除此连接保存的 API Key 并停用 AI？已识别的特征会保留。"
            )
            if not messagebox.askyesno("确认操作", note, parent=dlg, default="no"):
                return
            dismiss()
            if what == "forget":
                self.call("forget", self.set_config)
            else:

                def cleared(_):
                    self.catalog = None
                    self.set_seeds([])
                    self.show_library()
                    self.filter.set("")
                    self.filter.configure(values=[])
                    self.summary.configure(text="   已清除特征缓存，请重新读取曲库。")

                self.call("clear", cleared)

        button(actions, "保存设置", save, accent=True, side="right")
        button(actions, "取消", dismiss, side="right", pad=px(5))
        button(actions, "测试接口…", lambda: save(True), side="right", pad=px(5))
        button(actions, "清除缓存", lambda: erase("clear"))
        if cfg.get("configured"):
            button(actions, "移除密钥", lambda: erase("forget"), pad=px(5))
