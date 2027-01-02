"""Playlist UI for the optional Navidrome worker. No model or provider SDK in the host."""

import re
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from urllib.parse import urlsplit

from extension_ui import GOOD, MUTED, button, table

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
    "bpm": "BPM / 节奏",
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
        self.preview_request = None
        header = line(page, 0)
        self.read_button = button(header, "刷新曲库", self.scan, accent=True)
        button(header, "AI 设置…", self.preferences, side="right")
        self.batch_enrich_button = button(header, "批量识别曲库…", self.batch_identify, side="right", pad=px(6))
        self.summary = span(header, text="   刷新曲库后即可选歌")

        fields = line(page, 8)
        ttk.Label(fields, text="想听什么").pack(side="left")
        self.prompt = ttk.Entry(fields, width=12)
        self.prompt.pack(side="left", fill="x", expand=True, padx=px(8, 0))
        self.prompt.bind("<Return>", lambda _: self.preview())
        self.count = number(fields, "首数", 20, 100, px)
        button(fields, "智能生成", self.preview, accent=True, pad=px(8))
        chips_row = line(page, 5)
        self.hotspots_button = button(chips_row, "AI 整理热词", self.generate_hotspots, side="right", pad=px(6))
        self.chips = ttk.Frame(chips_row)
        self.chips.pack(side="left", fill="x", expand=True)
        self.set_chips([])

        bar = line(page, 8)
        self.advanced_button = button(bar, "高级选项 ▾", self.toggle_advanced, side="right")
        self.nav = nav = ttk.Frame(bar)
        nav.pack(side="left", fill="x", expand=True, padx=px(0, 8))
        ttk.Label(nav, text="曲库列表").pack(side="left")
        self.filter = ttk.Combobox(nav, width=12)
        self.filter.pack(side="left", fill="x", expand=True, padx=px(7))
        for event in ("<Return>", "<<ComboboxSelected>>"):
            self.filter.bind(event, lambda _: self.find())
        button(nav, "搜索", self.find)
        button(nav, "全部", lambda: self.find(reset=True), pad=px(4))
        self.back = button(nav, "上页", lambda: self.turn(-1), pad=px(12))
        self.page_no = ttk.Label(nav, width=10, anchor="center")
        self.page_no.pack(side="left")
        self.forward = button(nav, "下页", lambda: self.turn(1))
        self.results = results = ttk.Frame(bar)
        button(results, "曲库列表", self.show_library)
        self.save_button = button(results, "新建歌单…", self.save, accent=True, side="right")
        self.append_button = button(results, "追加到歌单…", self.append_to_playlist, side="right", pad=px(5))
        self.export_button = button(results, "导出 M3U8…", self.export_m3u8, side="right", pad=px(5))
        button(results, "移出", self.remove, side="right", pad=px(5))
        self.outcome = span(results)

        self.advanced_frame = advanced = ttk.Frame(page)
        options = line(advanced)
        self.per_artist = number(options, "每位艺人最多", 2, 100, px)
        ttk.Label(options, text="生成方式").pack(side="left", padx=px(14, 5))
        self.mode = ttk.Combobox(
            options, state="readonly", width=21,
            values=("自动（AI 精选优先）", "仅本地模糊匹配", "AI 仅拆解标签规则"),
        )
        self.mode.current(0)
        self.mode.pack(side="left")
        # Retain the old programmatic rule toggle without a second visible mode selector.
        self.use_ai = tk.BooleanVar(self.top)
        self.ai_check = ttk.Checkbutton(options, variable=self.use_ai)
        self.use_ai.trace_add("write", self.sync_rule_mode)
        self.mode.bind("<<ComboboxSelected>>", lambda _: self.use_ai.set(self.mode.current() == 2))
        self.ai_hint = span(options)
        seedbar = line(advanced)
        self.seed_hint = span(seedbar)
        button(seedbar, "清空参考曲", lambda: self.set_seeds([]), pad=px(4))
        self.set_seeds([])
        actions = line(advanced)
        ttk.Label(actions, text="识别曲目特征").pack(side="left")
        self.limit = number(actions, "本次最多", 10, 30, px)
        self.enrich_button = button(actions, "识别所选…", self.identify, pad=px(6))
        self.set_config({})

        self.note = line(page, 5)
        self.hint = span(self.note)
        self.sources_button = ttk.Button(self.note, width=0, command=self.show_sources)
        self.tree = table(
            page,
            [
                ("title", "歌名", 185),
                ("artist", "艺人", 135),
                ("tags", "已有特征", 165),
                ("reason", "专辑", 255),
            ],
            px,
        )
        self.tree.configure(selectmode="extended")
        self.tree.bind("<Double-1>", lambda _: self.inspect())
        self.tree.bind("<Return>", lambda _: self.inspect())
        self.menu = tk.Menu(self.tree, tearoff=False)
        self.tree.bind("<Button-3>", self.context_menu)
        self.tree.bind(
            "<<TreeviewSelect>>",
            lambda _: self.enrich_button.configure(
                text="识别所选…" if self.tree.selection() else "识别本页…"
            ),
        )
        self.show_library()
        tools.tabs.bind("<<NotebookTabChanged>>", self.enter, add="+")

    def sync_rule_mode(self, *_):
        if self.use_ai.get():
            self.mode.current(2)
        elif self.mode.current() == 2:
            self.mode.current(0)

    def set_chips(self, groups, hotspots=None):
        for child in self.chips.winfo_children():
            child.destroy()
        dynamic = [t.strip() for t in (hotspots or []) if isinstance(t, str) and t.strip()]
        if dynamic:
            items = list(dict.fromkeys(dynamic))[:9]
            self.hotspots_button.configure(text="刷新 AI 热词")
        else:
            examples = ("春节喜庆", "开车动感", "深夜放松")
            items = list(dict.fromkeys((*examples, *groups[:6])))
            self.hotspots_button.configure(text="AI 整理热词")
        for label in items:
            short = label if len(label) <= 10 else label[:9] + "…"
            chip = ttk.Button(
                self.chips, text=short, width=0, padding=self.px(5, 2),
                command=lambda term=label: self.set_prompt(term),
            )
            chip.pack(side="left", padx=self.px(0, 4))

    def set_prompt(self, term):
        self.prompt.delete(0, "end")
        self.prompt.insert(0, term)
        self.prompt.focus_set()

    def toggle_advanced(self):
        if self.advanced_frame.winfo_manager():
            self.advanced_frame.pack_forget()
            self.advanced_button.configure(text="高级选项 ▾")
        else:
            self.advanced_frame.pack(before=self.note, fill="x")
            self.advanced_button.configure(text="高级选项 ▴")

    def context_menu(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid or self.tools.busy:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        self.tree.focus(iid)
        menu = self.menu
        menu.delete(0, "end")
        menu.add_command(label="试听", command=self.listen)
        menu.add_command(label="停止", command=lambda: self.tools.request("stop_audio"))
        menu.add_command(label="特征与出处", command=self.inspect)
        menu.add_separator()
        if self.plan:
            menu.add_command(label="移出预览", command=self.remove)
            menu.add_command(label="新建歌单…", command=self.save)
            menu.add_command(label="追加到已有歌单…", command=self.append_to_playlist)
            menu.add_command(label="导出 M3U8…", command=self.export_m3u8)
        else:
            menu.add_command(label="设为参考曲", command=self.use_selected)
            menu.add_command(label="识别此曲特征…", command=lambda: self.identify_one(iid))
        menu.tk_popup(event.x_root, event.y_root)

    def identify_one(self, iid):
        self.tree.selection_set(iid)
        self.identify()

    def enter(self, *_):
        if (
            self.tools.tabs.select() == str(self.page)
            and "configured" not in self.config
            and not self.tools.busy
        ):
            self.call("info", self.set_config)

    def call(self, action, done=None, **kwargs):
        self.tools.request(
            "mix", done, action=action, can_cancel=action in ("scan", "enrich", "preview", "curate", "hotspots"), **kwargs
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
            else "参考曲  未选择（右键可选 1 至 3 首，参考曲本身不加入歌单）"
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
        self.set_chips([], [])
        self.show_library()
        self.summary.configure(text="   正在读取当前连接的曲库…")
        self.call(
            "scan", self.loaded, on_failure=lambda _: self.summary.configure(text="   请重新读取曲库。")
        )

    def loaded(self, data, notice="", error=False):
        self.catalog = data
        if "config" in data:
            self.set_config(data["config"])
        self.read_button.configure(style="TButton")
        self.filter.configure(values=data["groups"])
        self.set_chips(data["groups"], data.get("hotspots"))
        self.summary.configure(
            text=f"   曲库 {data['total']} 首  ·  AI 缓存 {data['cached']} 首"
            + (f"  ·  含 BPM {data['with_bpm']} 首" if data.get("with_bpm") else "")
            + ("  ·  仅读取了部分曲目" if data["partial"] else "")
        )
        self.show_library()
        if notice:
            self.tools.status(notice, error)
        elif data["total"] == 0:
            self.tools.status("当前曲库没有可用歌曲。请先检查连接和服务器扫描状态。")
        else:
            self.tools.status("双击歌曲可查看特征与出处。")

    def show_library(self):
        if self.tools.busy:
            return
        self.plan = None
        self.results.pack_forget()
        self.sources_button.pack_forget()
        if not self.nav.winfo_manager():
            self.nav.pack(side="left", fill="x", expand=True, padx=self.px(0, 8))
        self.hint.configure(
            text="输入「春节」「120 BPM」「快节奏」等即可选歌。预览后可新建歌单、追加到已有歌单或导出 M3U8。"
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
        self.tree.heading("tags", text="来源" if self.plan else "已有特征")
        self.tree.heading("reason", text="推荐理由" if self.plan else "专辑")
        for i, row in enumerate(rows):
            self.tree.insert(
                "",
                "end",
                iid=str(i),
                values=(
                    row["title"],
                    row["artist"],
                    row["source"] if self.plan else row["tags"] or "—",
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
            if self.seeds == rows:
                self.tools.status("已设参考曲    " + "、".join(row["title"] for row in rows))

    def listen(self):
        if rows := self.selected():
            self.call("play", song=rows[0]["id"])

    def inspect(self):
        if rows := self.selected():
            self.call("detail", self.detail, song=rows[0]["id"])

    def batch_identify(self):
        if self.tools.busy or self.plan:
            return
        if not self.catalog:
            self.tools.status("请先读取曲库。", True)
            return
        if not self.config.get("configured"):
            self.preferences()
            return

        dlg, body, dismiss = self.dialog("批量识别曲库特征", 640, 380)
        tools, px = self.tools, self.px
        total = self.catalog.get("total", 0)
        cached = self.catalog.get("cached", 0)
        uncached = self.catalog.get("uncached", max(0, total - cached))
        selected_ids = [self.visible[int(k)]["id"] for k in self.tree.selection()]
        tools.heading(body, "批量识别 BPM、曲风与氛围特征")
        tools.hint(body, f"曲库 {total} 首  ·  已缓存 {cached} 首  ·  未识别 {uncached} 首")
        scope_var = tk.StringVar(dlg, value="library")
        ttk.Radiobutton(
            body, text="识别未标记曲库（自动跳过已缓存）", variable=scope_var, value="library",
        ).pack(anchor="w")
        ttk.Radiobutton(
            body, text="仅识别当前选中曲目", variable=scope_var, value="ids",
            state="normal" if selected_ids else "disabled",
        ).pack(anchor="w", pady=px(4, 0))
        limit_box = number(tools.line(body, 8), "本次最多识别", min(250, max(1, uncached or 250)), 2000, px)
        limit = tk.StringVar(dlg, value=limit_box.get())
        limit_box.configure(textvariable=limit)
        batch_web = tk.BooleanVar(dlg, value=False)
        ttk.Checkbutton(
            body, variable=batch_web, state="normal" if self.config.get("web") else "disabled",
            text="本次批量识别启用联网搜索（可能按次计费；不勾选则纯模型分批识别，更省更快）",
        ).pack(anchor="w", pady=px(8, 0))
        estimate = ttk.Label(body, style="Muted.TLabel", wraplength=px(590), justify="left")
        estimate.pack(fill="x", pady=px(8, 0))
        actions = tools.line(body, 6, True)
        alert = ttk.Label(body, foreground="#b6213e")
        alert.pack(fill="x", pady=px(4, 0))

        def update_estimate(*_):
            alert.configure(text="")
            try:
                limit_val = integer(limit_box, 2000)
            except ValueError as exc:
                estimate.configure(text="")
                alert.configure(text=str(exc))
                return
            pool = uncached if scope_var.get() == "library" else len(selected_ids)
            target = min(limit_val, pool) if pool else 0
            cfg = self.config
            use_web = bool(batch_web.get() and cfg.get("web"))
            if use_web and cfg.get("provider") == "deepseek":
                batch_size, reqs = 1, target * 2
            else:
                if use_web:
                    batch_size = int(cfg.get("enrich_web_batch") or 10)
                else:
                    batch_size = int(cfg.get("enrich_batch") or 25)
                reqs = (target + batch_size - 1) // batch_size if target else 0
            estimate.configure(
                text=f"约 {batch_size} 首/批 · 预计消耗 {reqs} 次请求 · 今日剩余 {cfg.get('remaining', 0)} 次\n"
                "仅发送歌名/艺人/专辑/年份等文字资料，不修改音频文件，可随时取消续跑。"
            )

        def start():
            try:
                limit_val = integer(limit_box, 2000)
            except ValueError as exc:
                alert.configure(text=str(exc))
                return
            scope = scope_var.get()
            if scope == "ids" and not selected_ids:
                alert.configure(text="请先在表格中选曲。")
                return
            use_web = bool(batch_web.get() and self.config.get("web"))
            dismiss()
            self.call(
                "prepare", self.run_prepared_batch, ids=selected_ids if scope == "ids" else [],
                limit=limit_val, batch=True, scope=scope, use_web=use_web, on_failure=self.refresh_after_error,
            )

        traces = [(var, var.trace_add("write", update_estimate)) for var in (scope_var, limit, batch_web)]

        def remove_traces(event):
            if event.widget == dlg:
                for var, trace in traces:
                    var.trace_remove("write", trace)

        dlg.bind("<Destroy>", remove_traces)
        update_estimate()
        button(actions, "开始识别", start, side="right", accent=True)
        button(actions, "取消", dismiss, side="right", pad=px(6))

    def run_prepared_batch(self, data):
        if "config" in data:
            self.set_config(data["config"])
        self.call("enrich", self.enriched, token=data["token"], on_failure=self.refresh_after_error)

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
        if result.get("added", 0) > 0 and not result.get("error"):
            notice += " 可点「AI 整理热词」更新曲库热词。"

        def updated(data):
            if not data["songs"] and self.offset:
                self.call(
                    "page", lambda d: self.loaded(d, notice, bool(result["error"])), query=self.query
                )
            else:
                self.loaded(data, notice, bool(result["error"]))

        self.call("page", updated, query=self.query, offset=self.offset)

    def generate_hotspots(self):
        if self.tools.busy:
            return
        if not self.catalog:
            self.tools.status("请先读取曲库。", True)
            return
        if not self.config.get("configured"):
            self.preferences()
            return
        cfg = self.config
        provider = cfg["provider"]
        if not messagebox.askyesno(
            "AI 整理曲库热词",
            f"{PROVIDERS[provider][0]} · {cfg['model']}\n{cfg['base']}\n\n"
            f"将汇总当前曲库（{self.catalog['total']} 首）的高频流派、已识别特征、艺人与节奏统计，"
            "调用 1 次 AI 生成动态热词芯片。\n"
            "仅发送高频统计词，不发送完整歌单、音频或文件路径。继续吗？",
            parent=self.top, default="no",
        ):
            self.tools.status("已取消整理热词。")
            return
        self.call("hotspots", self.hotspots_ready, on_failure=self.refresh_after_error)

    def hotspots_ready(self, data):
        if not isinstance(data, dict):
            raise ValueError("invalid hotspots")
        if isinstance(data.get("config"), dict):
            self.set_config(data["config"])
        hotspots = data.get("hotspots") or []
        if self.catalog is not None:
            self.catalog["hotspots"] = hotspots
        self.set_chips((self.catalog or {}).get("groups", []), hotspots)
        self.tools.status(f"已根据曲库高频特征生成 {len(hotspots)} 个动态热词，点击即可填入搜索。")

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
        cfg = self.config
        rule_mode = self.mode.current() == 2
        automatic = self.mode.current() == 0 and cfg.get("configured") and bool(text)
        if len(text) > 400 or (not text and rule_mode):
            self.tools.status("请用 1 至 400 个字描述歌单。", True)
            return
        if not text and not self.seeds:
            self.tools.status("请输入歌单描述，或选择参考曲。", True)
            return
        args = dict(
            text=text, count=count, per_artist=per_artist, seeds=[s["id"] for s in self.seeds],
            on_failure=self.refresh_after_error,
        )
        if automatic:
            total = self.catalog["total"]
            chunk = cfg.get("curate_chunk", 250)
            web = bool(cfg.get("web"))
            provider = cfg["provider"]
            batches = max(1, (total + chunk - 1) // chunk) + int(web and provider == "deepseek")
            mode = "联网检索 + AI 精选" if web else "AI 曲库语义精选"
            if not messagebox.askyesno(
                "确认智能生成",
                f"{PROVIDERS[provider][0]} · {cfg['model']}\n{cfg['base']}\n\n"
                f"{mode} · 曲库 {total} 首 · 预计调用 {batches} 次，可能计费。\n"
                "将发送歌单描述和曲库资料（只发送歌名/艺人/年份/流派，不传音频和路径）。",
                parent=self.top, default="no",
            ):
                self.tools.status("已取消智能生成。")
                return
        elif rule_mode:
            if not cfg.get("configured"):
                self.tools.status("请先在 AI 设置中配置接口，或选择本地模糊匹配。", True)
                return
            if not messagebox.askyesno(
                "确认理解歌单描述",
                f"向 {cfg['base']} 的 {cfg['model']} 发送以下文字？\n\n{text}\n\n"
                "只发送这段描述，调用 1 次，可能计费。请勿填写个人资料。"
                "若描述中指定了数量，以描述为准。",
                parent=self.top, default="no",
            ):
                self.tools.status("已取消智能生成。")
                return
        if self.plan:
            self.show_library()
        # The user may edit the prompt or change modes while the worker is running.
        self.preview_request = (text, not automatic and not rule_mode)
        if automatic:
            self.call("curate", self.generated, use_web=web, **args)
        else:
            self.call("preview", self.generated, use_ai=rule_mode, fuzzy=not rule_mode, **args)

    def generated(self, result):
        if not isinstance(result, dict):
            raise ValueError("invalid plan")
        text, local = self.preview_request or (self.prompt.get().strip(), self.mode.current() != 2)
        self.preview_request = None
        if isinstance(result.get("config"), dict):
            self.set_config(result["config"])
        self.plan = result
        self.nav.pack_forget()
        self.results.pack(side="left", fill="x", expand=True, padx=self.px(0, 8))
        self.results.lift()
        self.enrich_button.configure(state="disabled")
        self.sources_button.pack_forget()
        rules = result.get("rules") or {"require": [], "prefer": [], "exclude": []}
        if result.get("mode") == "curate":
            label = result.get("summary") or "AI 精选 · " + "、".join(rules.get("prefer") or [])
            if result.get("sources"):
                self.sources_button.configure(text=f"联网来源 {len(result['sources'])} 条")
                self.sources_button.pack(side="right")
        else:
            label = "   ".join(
                title + " " + "、".join(values)
                for k, title in (("require", "必须"), ("prefer", "偏好"), ("exclude", "排除"))
                if (values := rules.get(k) or [])
            )
        self.hint.configure(text=label or "按参考曲的共有特征选歌。")
        self.render_plan()
        if not result["songs"] and result.get("mode") != "curate" and local and self.config.get("configured"):
            notice = (
                f"本地未找到匹配「{text}」，可切换「自动（AI 精选优先）」直接按氛围精选。"
                if text else "本地未找到与参考曲相似的歌曲，可输入想听的氛围后再试。"
            )
            self.hint.configure(text=notice)
            self.tools.status(notice)

    def render_plan(self):
        songs, count = self.plan["songs"], self.plan["count"]
        self.draw(songs)
        n = len(songs)
        self.outcome.configure(
            text=f"  预览 {n}/{count} 首 · 每位艺人最多 {self.plan['per_artist']} 首"
        )
        if self.plan.get("warning"):
            self.tools.status(self.plan["warning"], True)
        else:
            self.tools.status(
                (f"比目标少 {count - n} 首，可放宽条件或补充曲目特征。" if n < count else "")
                + "双击查看特征和出处。确认新建或追加前不会写入服务器。"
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

    def append_to_playlist(self):
        if self.tools.busy or not self.plan:
            return
        if not self.visible:
            self.tools.status("没有可追加的歌曲。", True)
            return
        self.call("playlists", self.choose_append_target)

    def choose_append_target(self, lists):
        if not isinstance(lists, list):
            raise ValueError("invalid playlists")
        if not lists:
            self.tools.status("当前没有可写入的自建普通歌单，请先点「新建歌单…」。", True)
            return

        dlg, body, dismiss = self.dialog("追加到已有歌单", 540, 300)
        self.tools.heading(body, "选择要追加的歌单")
        self.tools.hint(body, "仅显示你创建的普通歌单，重复歌曲会自动跳过。")
        combo = ttk.Combobox(
            body, state="readonly",
            values=[f"{p['name']}（{p.get('count', 0)} 首）" for p in lists],
        )
        combo.pack(fill="x", pady=self.px(8))
        combo.current(0)

        def done(data):
            self.show_library()
            skipped = int(data.get("skipped") or 0)
            skip_note = f"（跳过重复 {skipped} 首）" if skipped else ""
            self.tools.status(
                f"已向「{data['name']}」追加 {data['added']} 首{skip_note}，现共 {data['total']} 首。"
            )

        def confirm():
            target = lists[combo.current()]
            dismiss()
            if messagebox.askyesno(
                "确认追加歌曲",
                f"向「{self.tools.profile['label']}」的「{target['name']}」追加 {len(self.visible)} 首预览歌曲？\n"
                "重复歌曲会自动跳过，保留当前预览顺序。",
                parent=self.top, default="no",
            ):
                self.call(
                    "append", done, token=self.plan["token"], playlist=target["id"],
                    ids=[r["id"] for r in self.visible],
                )

        actions = self.tools.line(body, 5, True)
        button(actions, "追加到所选歌单", confirm, accent=True, side="right")
        button(actions, "取消", dismiss, side="right", pad=self.px(5))

    def export_m3u8(self):
        if self.tools.busy or not self.plan:
            return
        if not self.visible:
            self.tools.status("没有可导出的歌曲。", True)
            return
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", self.prompt.get().strip())
        stem = " ".join(stem.split())[:40].rstrip(". ") or "智能歌单"
        target = filedialog.asksaveasfilename(
            title="导出 M3U8 歌单", initialfile=f"{stem}.m3u8", defaultextension=".m3u8",
            filetypes=[("M3U8 歌单", "*.m3u8"), ("所有文件", "*.*")], parent=self.top,
        )
        if not target:
            return
        playlist_name = stem

        def done(data):
            if not isinstance(data, dict) or not isinstance(data.get("content"), str):
                raise ValueError("invalid m3u8")
            try:
                Path(target).write_text(data["content"], encoding="utf-8", newline="\n")
            except OSError as exc:
                self.tools.status(f"导出失败：{exc}", True)
                return
            parts = []
            for key, label in (
                ("local_paths", "本机路径"), ("relative_paths", "相对路径"), ("fallback_paths", "回退名称"),
            ):
                if count := data.get(key):
                    parts.append(f"{label} {count} 首")
            self.tools.status(
                f"已导出 {data['count']} 首至 {Path(target).name}"
                + (f"（{'，'.join(parts)}）" if parts else "") + "。"
            )

        self.call(
            "export_m3u8", done, token=self.plan["token"],
            ids=[r["id"] for r in self.visible], name=playlist_name,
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
            if not self.tools.closed and getattr(self.tools, "modal", False):
                self.top.grab_set()

        dlg.protocol("WM_DELETE_WINDOW", dismiss)
        dlg.bind("<Escape>", dismiss)
        dlg.grab_set()
        return dlg, body, dismiss

    def show_sources(self):
        if not self.plan or not self.plan.get("sources"):
            return
        dlg, body, dismiss = self.dialog("选歌参考来源", 590, 320)
        button(self.tools.line(body, 5, True), "关闭", dismiss, side="right")
        self.tools.hint(body, self.plan.get("summary") or "联网选歌参考")
        self.source_links(dlg, body, self.plan["sources"], "选歌")

    def source_links(self, dlg, parent, urls, label):
        for i, url in enumerate(urls, 1):
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.hostname:
                continue

            def visit(link=url):
                if messagebox.askyesno(
                    "打开外部来源", f"是否用浏览器打开此链接？\n\n{link}", parent=dlg, default="no"
                ):
                    webbrowser.open(link)

            ttk.Button(parent, text=f"{label}来源 {i}    {parts.hostname[:50]}", command=visit).pack(fill="x")

    def detail(self, data):
        dlg, body, dismiss = self.dialog("特征与出处", 680, 500)
        ai = data["ai"] or {}
        curated = data.get("curated") or {}
        labels = {**LABELS, **(self.config.get("tag_labels") or {})}
        button(self.tools.line(body, 5, True), "关闭", dismiss, side="right")
        fields = [
            data["title"] + "  ·  " + data["artist"],
            data["album"],
            f"推荐理由    {curated['reason']}  ·  {curated['model']}" if curated else "",
        ]
        if data.get("bpm"):
            fields.append(f"BPM    {data['bpm']}" + (f"（{data['bpm_source']}）" if data.get("bpm_source") else ""))
        fields.append("曲库标签及版本信息    " + ("、".join(data["native"]) or "暂无"))
        fields.append(data["source"] + "    " + ai.get("model", ""))
        if ai:
            fields.extend(
                label + "    " + "、".join(ai["tags"][key])
                for key, label in labels.items()
                if key != "bpm" and ai["tags"].get(key)
            )
            fields.append("AI 结果仅供参考，保存在本机，不修改音频标签。")
        links = self.tools.line(body, 6, True)
        self.source_links(dlg, links, curated.get("sources", []), "选歌")
        self.source_links(dlg, links, ai.get("sources", []), "特征")
        box = ttk.Frame(body)
        box.pack(fill="both", expand=True)
        view = tk.Text(
            box,
            wrap="word",
            font=("Microsoft YaHei UI", 10),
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
        web_providers = tuple(cfg.get("web_providers") or ("responses", "deepseek", "minimax", "minimax_cn"))
        minimax_hint = (
            "开启联网后将调用 MiniMax Responses API 服务端 web_search 工具（可能按次计费）。"
            "已自动采用低思考深度提速；大曲库也可选 MiniMax-M4-Highspeed。"
            "主题选歌默认联网，批量识别曲库时可单独勾选是否联网。"
        )
        dlg, body, dismiss = self.dialog("智能歌单 · AI 设置", 690, 550)
        px, tools = self.px, self.tools
        tools.heading(body, "选择 AI 服务")
        tools.hint(
            body,
            "仅当前连接生效，调用前会请你确认。MiniMax、DeepSeek 和 OpenAI Responses 支持联网检索。\n"
            "Gemini 和 Chat 直接按曲库语义精选，不联网检索。",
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
        tools.hint(body, "密钥由 Windows 在本机加密保存。同一服务和地址可留空沿用，切换地址请重新填写。")
        row = tools.line(body)
        web = tk.BooleanVar(dlg)
        allow = ttk.Checkbutton(row, text="联网检索（主题歌单与曲风）", variable=web)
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
            web.set(bool(same and cfg.get("web") and code in web_providers))
            allow.configure(state="normal" if code in web_providers else "disabled")
            info.configure(
                text={
                    "deepseek": "开启后，精选歌单先检索一次主题，再分批选歌。单曲特征识别每首最多请求两次。搜索另计费。",
                    "minimax": minimax_hint,
                    "minimax_cn": minimax_hint,
                    "responses": "联网检索需要模型支持 web_search，并在回复中提供可点击的来源。",
                    "chat": "请填写可信的 HTTPS 基础地址（不含 /chat/completions）和模型。仅支持文本推断。",
                }.get(code, "此模式使用文本推断，不提供联网出处。")
                + " 缓存保留 90 天，可随时清除。"
            )

        preset()
        provider.bind("<<ComboboxSelected>>", preset)
        actions = tools.line(body, 6, True)
        alert = ttk.Label(body, wraplength=px(550), foreground="#b6213e")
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
                            text="模型已返回有效的选歌规则。点击「保存设置」后生效。", foreground=GOOD
                        )
                    return
                if dlg.winfo_exists():
                    dismiss()
                tools.status("AI 设置已加密保存。仅在确认发送后调用。")

            def failed(error):
                if dlg.winfo_exists():
                    alert.configure(text=error, foreground="#b6213e")
                if test:

                    def refresh(current):
                        self.set_config(current)
                        if dlg.winfo_exists():
                            usage.configure(text=f"次    ·    已用 {current['used']} 次")
                        tools.status(error, True)

                    self.call("info", refresh)

            alert.configure(text="正在测试…" if test else "正在保存…", foreground=MUTED)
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
                    self.set_chips([], [])
                    self.read_button.configure(style="Accent.TButton")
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
