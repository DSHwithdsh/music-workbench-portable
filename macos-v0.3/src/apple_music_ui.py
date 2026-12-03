"""Apple Music inspired desktop shell; keeps the verified pipeline UI controller."""
import dataclasses
import json
import queue
import re
import subprocess
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from urllib.parse import urldefrag, urlsplit
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

import app_updater
from music_library_ui import LibraryBrowser
from freac_engine import DspOptions, delete_custom_preset, parse_cue, profiles, save_custom_preset
from music_app import MusicApp, bind_context_menu, focused_selection
from music_catalog import STOREFRONTS, artwork_png, extract_apple_music_url, item_url, lookup
from music_core import (AUTOMATION_OPTIONS, CONFIG, FOLDER_LAYOUT_LABELS, ROOT, Pipeline, Settings,
                        download_item, failed_download_urls, parse_links, service_status)
from music_organizer import apply_legacy_plan, plan_legacy_task_folders

RED = "#fa243c"
INK = "#1d1d1f"
MUTED = "#86868b"
SIDE = "#f5f5f7"
BORDER = "#e5e5ea"


CARD = "#f7f7fa"
CARD_EDGE = "#e6e6eb"
BAR = "#fbfbfd"
SECONDARY = "#6e6e73"
SELECTED = "#fdecef"
FONT = "PingFang SC"


def card(parent, **options):
    return tk.Frame(parent, bg=CARD, highlightbackground=CARD_EDGE, **options)


class Pill(tk.Canvas):
    """Draw a rounded surface behind ordinary, keyboard-accessible Tk controls."""
    def __init__(self, parent, surface, fill, outline, px):
        super().__init__(parent, bg=surface, width=1, height=1, highlightthickness=0)
        self.radius = px(12)
        self.shape = self.create_polygon(0, 0, 0, 0, 0, 0, smooth=True, splinesteps=20, fill=fill, outline=outline)
        self.bind("<Configure>", self.resize)

    def resize(self, event):
        w, h = event.width - 1, event.height - 1
        r = min(self.radius, h / 2, w / 2)
        self.coords(self.shape, r, 0, w-r, 0, w, 0, w, r, w, h-r, w, h,
                    w-r, h, r, h, 0, h, 0, h-r, 0, r, 0, 0)


class ResultTable(ttk.Treeview):
    """Color both live controller results and restored history by their displayed status."""
    def insert(self, parent, index, iid=None, **options):
        status = options["values"][2]
        if "跳过" in status:
            options["tags"] = ("skipped",)
        return super().insert(parent, index, iid, **options)


def catalog_download(song, url):
    return download_item(dict(url=url, title=song.get("trackName") or song.get("collectionName", ""),
                              artist=song.get("artistName", ""), album=song.get("collectionName", ""),
                              trackCount=song.get("trackCount", 0)))


def collection_tracks(url, settings):
    """Read the bundled downloader's metadata-only response for a playlist or partial catalog."""
    if settings is None or not settings.downloader.is_file():
        return []
    try:
        run = subprocess.run([str(settings.downloader), "-json-output", "-storefront", settings.storefront, url],
                             cwd=settings.downloader.parent, stdin=subprocess.DEVNULL, capture_output=True,
                             timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode:
            return []
        output = run.stdout.decode("utf-8-sig", "replace")
        start = re.search(r'\{\s*"(?:albumData|tracks)"\s*:', output)
        if not start:
            return []
        payload, _ = json.JSONDecoder().raw_decode(output[start.start():])
        rows = []
        for entry in payload["tracks"]:
            track = entry.get("trackData", entry)
            fields = track["attributes"]
            if not str(track["id"]).isdigit():
                return []
            rows.append(dict(trackId=track["id"], trackName=fields["name"], artistName=fields.get("artistName", ""),
                             collectionName=fields.get("albumName", ""), kind="song"))
        return rows
    except (KeyError, TypeError, ValueError, OSError, subprocess.TimeoutExpired):
        return []


def resolve_download_items(urls, cached, country, retry, settings=None):
    items = {}
    for queued_url in urls:
        url, fragment = urldefrag(queued_url)
        selector = re.fullmatch(r"mw-track-(\d+)", fragment) if retry else None
        item = download_item(cached.get(url, url))
        songs = []
        if item["kind"] == "album" or (item["kind"] == "song" and not item.get("title")):
            try:
                catalog = lookup(url, country)
                songs = [s for s in catalog["items"] if s.get("kind") == "song" and s.get("trackId")]
                if item["kind"] == "song":
                    song = next((s for s in songs if str(s["trackId"]) == str(item["adamId"])), None)
                    if song:
                        item = catalog_download(song, url)
                else:
                    header = next((s for s in catalog["items"] if s.get("wrapperType") == "collection"), {})
                    count = header.get("trackCount") or item.get("trackCount")
                    if header:
                        item = catalog_download(header, url)
                    if not count or int(count) != len({s["trackId"] for s in songs}):
                        songs = []
            except (RuntimeError, OSError, TypeError, KeyError, ValueError):
                pass  # A partial/unavailable public catalog must still allow the original URL.
        if item["kind"] in ("album", "playlist"):
            songs = songs or collection_tracks(url, settings)
            if selector:
                number = int(selector[1])
                expected = cached.get(queued_url, {}).get("title")
                song = songs[number-1] if 0 < number <= len(songs) else {}
                if not song or (expected and expected != song.get("trackName")):
                    raise ValueError("暂时无法确认失败曲目的目录 ID，请稍后重试：" + (expected or url))
                songs = [song]
            if songs:
                region = urlsplit(url).path.strip("/").split("/")[0]
                for song in songs:
                    link = item_url(song, region if re.fullmatch("[a-z]{2}", region) else country, track=True)
                    items[link] = dict(catalog_download(song, link), retry=retry)
                continue
        items[url] = dict(item, retry=retry)
    return list(items.values())


class AppleMusicApp(MusicApp):
    def __init__(self, root, *, interactive=True):
        self.preparing_download = False
        self.download_request = None
        self.queue_rows = {}
        self.catalog_by_url = {}
        self.release_url = None
        self.updating = False
        self.catalog_events = queue.Queue()
        self.query = tk.StringVar(root)
        self.search_type = tk.StringVar(root, value="综合")
        self.catalog_country = tk.StringVar(root, value="cn")
        self.catalog_note = tk.StringVar(root, value="搜索歌曲、艺人或专辑，或粘贴 Apple Music 链接。")
        self.catalog_items = {}
        self.current_item = None
        self.current_url = ""
        self.catalog_mode = "search"
        self.catalog_generation = 0
        self.art_generation = 0
        self.art_image = None
        super().__init__(root, interactive=interactive)
        if CONFIG.exists() and getattr(self.settings, "storefront", ""):
            self.catalog_country.set(self.settings.storefront)
        self.result_country = self.catalog_country.get()
        self.root.title(f"Music 工作台 v{app_updater.APP_VERSION} · 标签与歌词")
        if interactive:
            self.root.after(500, self.load_recent)
            self.root.after(1200, self.check_updates)

    def _widget_styles(self):
        px = self.px
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("PingFang SC", 10), background="white", foreground=INK)
        style.configure("TFrame", background="white")
        style.configure("TLabel", background="white")
        style.configure("TButton", background="#f0f0f3", borderwidth=0, padding=px(11, 6))
        style.map("TButton", background=[("active", "#e7e7eb")])
        style.configure("Accent.TButton", background=RED, foreground="white", font=("PingFang SC", 10, "bold"))
        style.map("Accent.TButton", background=[("disabled", "#f3aeb6"), ("pressed", "#e01d34"), ("active", "#e01d34")], foreground=[("disabled", "white")])
        style.configure("Muted.TLabel", foreground=MUTED, background="white", font=("PingFang SC", 9))
        style.configure("Heading.TLabel", font=("PingFang SC", 25, "bold"))
        style.configure("Treeview", background="white", fieldbackground="white", rowheight=px(42), borderwidth=0, font=("PingFang SC", 10))
        style.configure("Treeview.Heading", background="white", foreground=SECONDARY, font=("PingFang SC", 9), borderwidth=0, padding=px(8, 9))
        style.map("Treeview", background=[("selected", "#fdecef")], foreground=[("selected", "#c8102e")])
        style.configure("Bar.TFrame", background=BAR)
        style.configure("Bar.TLabel", background=BAR, foreground=SECONDARY)
        style.configure("Bar.TRadiobutton", background=BAR)
        style.configure("Card.TFrame", background=CARD)
        style.configure("Card.TCheckbutton", background=CARD)
        style.map("Card.TCheckbutton", background=[("disabled", CARD), ("active", CARD)])
        style.configure("Tags.Treeview", rowheight=px(40))
        style.configure("Studio.TNotebook", background="white", borderwidth=0, tabmargins=px(0, 2, 0, 4))
        style.configure("Studio.TNotebook.Tab", padding=px(14, 6), background=CARD, foreground=SECONDARY)
        style.map("Studio.TNotebook.Tab", background=[("selected", SELECTED)], foreground=[("selected", "#ac1832")])
        style.configure("TProgressbar", background=RED, troughcolor="#f0f0f3", borderwidth=0)
        style.configure("TEntry", padding=px(7), fieldbackground="#f5f5f7", bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
        style.configure("TRadiobutton", background="white", padding=px(0, 3))
        style.configure("TCombobox", padding=px(5))

    def _build(self):
        px = self.px
        self.root.configure(bg="white")
        shell = tk.Frame(self.root, bg="white")
        shell.pack(fill="both", expand=True)
        sidebar = tk.Frame(shell, bg=SIDE, width=px(202), highlightbackground=BORDER, highlightthickness=px(1))
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        brand = tk.Frame(sidebar, bg=SIDE)
        brand.pack(fill="x", padx=px(22), pady=px(17, 5))
        tk.Label(brand, text="♫", font=("PingFang SC Symbol", 29), fg=RED, bg=SIDE).pack(side="left")
        tk.Label(brand, text="Music", font=("PingFang SC", 24, "bold"), fg=INK, bg=SIDE).pack(side="left", padx=px(5))
        self.nav_buttons = {}
        self.nav_markers = {}
        groups = (
            ("探索", (("discover", "⌕   搜索发现"),)),
            ("资料库", (("library", "♫   我的音乐库"), ("tags", "✎   标签与歌词"))),
            ("工作台", (("queue", "↓   下载与任务"), ("convert", "⇄   本地转码"), ("settings", "⚙   设置"))),
        )
        for group, items in groups:
            tk.Label(sidebar, text=group, bg=SIDE, fg=SECONDARY, font=(FONT, 9)).pack(anchor="w", padx=px(22), pady=px(9, 3))
            for key, text in items:
                row = Pill(sidebar, SIDE, SIDE, SIDE, px)
                row.pack(fill="x", padx=px(10), pady=px(1))
                marker = tk.Frame(row, width=px(3), bg=SIDE)
                marker.place(x=px(4), rely=0.5, anchor="w", width=px(3), relheight=0.52)
                button = tk.Button(row, text=text, anchor="w", relief="flat", borderwidth=0,
                                   bg=SIDE, fg=INK, activebackground=SELECTED, activeforeground=RED,
                                   font=(FONT, 11), padx=px(10), pady=px(5), cursor="hand2",
                                   command=lambda k=key: self.show_page(k))
                button.pack(fill="x", padx=px(10), pady=px(2))
                button.bind("<Enter>", lambda e, k=key: self.paint_nav(k, hover=True))
                button.bind("<Leave>", lambda e, k=key: self.paint_nav(k))
                self.nav_buttons[key] = button
                self.nav_markers[key] = marker
        service_box = card(sidebar, highlightthickness=px(1), padx=px(10), pady=px(10))
        service_box.pack(side="bottom", fill="x", padx=px(10), pady=px(12))
        title = tk.Frame(service_box, bg=CARD)
        title.pack(fill="x")
        self.service_dot = tk.Label(title, text="●", bg=CARD, fg="#b77900")
        self.service_dot.pack(side="left")
        tk.Label(title, text="解密服务", font=(FONT, 10, "bold"), bg=CARD, fg=INK).pack(side="left")
        tk.Label(service_box, textvariable=self.service, wraplength=px(155), justify="left",
                 bg=CARD, fg=SECONDARY, font=(FONT, 9)).pack(anchor="w", pady=px(3, 7))
        self.service_button = ttk.Button(service_box, text="一键准备下载环境", command=self.open_service)
        self.service_button.pack(fill="x", pady=px(0, 4))
        ttk.Button(service_box, text="刷新服务状态", command=self.refresh_service).pack(fill="x")

        self.update_badge = Pill(sidebar, SIDE, SELECTED, SELECTED, px)
        self.release_button = tk.Button(self.update_badge, text="发现新版本 ↗", relief="flat", bg=SELECTED,
                                        fg="#ad1733", activebackground=SELECTED, borderwidth=0, cursor="hand2",
                                        command=lambda: webbrowser.open(self.release_url) if self.release_url else None)
        self.release_button.pack(padx=px(10), pady=px(2))
        main = ttk.Frame(shell)
        main.pack(side="left", fill="both", expand=True)
        search_bar = ttk.Frame(main, style="Bar.TFrame", padding=px(24, 12))
        search_bar.pack(fill="x")
        field = Pill(search_bar, BAR, "#f0f0f5", BORDER, px)
        field.pack(side="left", fill="x", expand=True, padx=px(0, 8))
        tk.Label(field, text="⌕", bg="#f0f0f5", fg=SECONDARY, font=(FONT, 16)).pack(side="left", padx=px(12, 4), pady=px(2))
        self.search_entry = tk.Entry(field, textvariable=self.query, font=(FONT, 11), fg=INK,
                                     bg="#f0f0f5", relief="flat", highlightthickness=0)
        self.search_entry.pack(side="left", fill="both", expand=True, padx=px(0, 12), pady=px(3))
        self.search_entry.bind("<Return>", lambda event: self.search_catalog())
        self.search_hint = tk.Label(self.search_entry, text="搜索歌曲、艺人、专辑或链接",
                                    bg="#f0f0f5", fg=MUTED, font=(FONT, 10), cursor="xterm")
        def update_hint(*_):
            if self.query.get() or self.root.focus_get() == self.search_entry:
                self.search_hint.place_forget()
            else:
                self.search_hint.place(x=0, rely=0.5, anchor="w")
        self.search_hint.bind("<Button-1>", lambda e: self.search_entry.focus_set())
        self.search_entry.bind("<FocusIn>", update_hint)
        self.search_entry.bind("<FocusOut>", update_hint)
        self.query.trace_add("write", update_hint)
        update_hint()
        ttk.Combobox(search_bar, textvariable=self.search_type, values=("综合", "歌曲", "专辑"), width=5, state="readonly").pack(side="left", padx=px(4))
        country_choices = STOREFRONTS
        saved_country = self.settings.storefront
        if CONFIG.exists() and re.fullmatch(r"[a-z]{2}", saved_country or "") and saved_country not in country_choices:
            country_choices += (saved_country,)
        self.country_box = ttk.Combobox(search_bar, textvariable=self.catalog_country, values=country_choices,
                                        width=4, state="readonly")
        self.country_box.pack(side="left", padx=px(4))
        self.search_button = ttk.Button(search_bar, text="搜索 / 解析", style="Accent.TButton", command=self.search_catalog)
        self.search_button.pack(side="left", padx=px(8, 0))
        tk.Frame(main, bg=BORDER, height=px(1)).pack(fill="x")

        bottom = ttk.Frame(main, style="Bar.TFrame", padding=px(24, 8))
        self.workflow_footer = bottom
        bottom.pack(side="bottom", fill="x")
        options = ttk.Frame(bottom, style="Bar.TFrame")
        options.pack(fill="x")
        ttk.Label(options, text="下载输出", style="Bar.TLabel").pack(side="left", padx=px(0, 12))
        self.preset_buttons = []
        for text, value in (("FLAC + AAC", "both"), ("FLAC", "flac"), ("AAC-LC 256k", "aac"), ("仅 ALAC", "none")):
            button = ttk.Radiobutton(options, style="Bar.TRadiobutton", text=text, variable=self.mode, value=value)
            button.pack(side="left", padx=px(0, 15))
            self.preset_buttons.append(button)
        self.active_output = tk.StringVar()
        active = ttk.Radiobutton(options, style="Bar.TRadiobutton", textvariable=self.active_output,
                                 variable=self.mode, value="active")
        active.pack(side="left")
        self.preset_buttons.append(active)
        ttk.Button(options, text="打开音乐库", command=self.open_output).pack(side="right")
        self.phase_label = ttk.Label(bottom, textvariable=self.phase, wraplength=px(750), style="Bar.TLabel")
        self.phase_label.pack(anchor="w", pady=px(3, 0))
        progress_row = ttk.Frame(bottom, style="Bar.TFrame")
        progress_row.pack(fill="x")
        track = tk.Frame(progress_row, height=px(6), bg=BAR)
        track.pack(side="left", fill="x", expand=True, padx=px(0, 12))
        self.progress = ttk.Progressbar(track, mode="determinate")
        self.progress.place(relwidth=1, relheight=1)
        self.stop_button = ttk.Button(progress_row, text="完成当前曲目后停止", command=self.request_stop, state="disabled")
        self.stop_button.pack(side="right")
        self.footer_separator = tk.Frame(main, bg=BORDER, height=px(1))
        self.footer_separator.pack(side="bottom", fill="x")

        body = ttk.Frame(main)
        self.body_container = body
        body.pack(fill="both", expand=True)
        self.pages = {}
        for key in self.nav_buttons:
            page = ttk.Frame(body, padding=px(28, 20, 28, 12))
            self.pages[key] = page
        self.build_discover(self.pages["discover"])
        self.build_queue(self.pages["queue"])
        self.build_convert(self.pages["convert"])
        self.build_settings(self.pages["settings"])
        self.build_library(self.pages["library"])
        from music_tags_ui import TagPanel
        self.tag_panel = TagPanel(self.pages["tags"], self)
        self.tag_panel.pack(fill="both", expand=True)
        self.show_page("discover")

    def heading(self, parent, text, subtitle=""):
        px = self.px
        ttk.Label(parent, text=text, style="Heading.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(parent, text=subtitle, style="Muted.TLabel").pack(anchor="w", pady=px(6, 18))

    def build_discover(self, page):
        px = self.px
        self.heading(page, "搜索发现", "从喜欢的专辑开始，下载无损原音，整理你的音乐库。")
        hero = ttk.Frame(page)
        hero.pack(fill="x", pady=px(0, 17))
        cover_box = tk.Frame(hero, width=px(192) + 2 * px(1), height=px(192) + 2 * px(1), bg="#fff2f4", highlightbackground=BORDER, highlightthickness=px(1))
        cover_box.pack(side="left", anchor="n", padx=px(0, 22))
        cover_box.pack_propagate(False)
        self.cover = tk.Label(cover_box, borderwidth=0, padx=0, pady=0, text="♫", bg="#fff2f4", fg=RED, font=("PingFang SC Symbol", 66))
        self.cover.pack(fill="both", expand=True)
        album = ttk.Frame(hero)
        album.pack(side="left", fill="both", expand=True)
        self.album_kind = ttk.Label(album, text="APPLE MUSIC", foreground=RED, background=SELECTED, padding=px(7, 2), font=("PingFang SC", 9, "bold"))
        self.album_kind.pack(anchor="w", pady=px(3, 6))
        self.album_title = ttk.Label(album, text="发现下一张好专辑", font=("PingFang SC", 24, "bold"), wraplength=px(600))
        self.album_title.pack(anchor="w", fill="x")
        album.bind("<Configure>", lambda event: self.album_title.configure(wraplength=max(px(250), event.width - px(10))))
        self.album_artist = ttk.Label(album, text="输入歌名、艺人名，或粘贴链接", foreground=RED, font=("PingFang SC", 12))
        self.album_artist.pack(anchor="w", pady=px(6, 3))
        self.album_detail = ttk.Label(album, text="ALAC 无损原音 · FLAC 归档 · AAC 便携副本", style="Muted.TLabel")
        self.album_detail.pack(anchor="w", pady=px(0, 10))
        actions = ttk.Frame(album)
        actions.pack(anchor="w")
        self.album_download_button = ttk.Button(actions, text="↓ 下载整张专辑", style="Accent.TButton", command=self.download_album, state="disabled")
        self.album_download_button.pack(side="left", padx=px(0, 8))
        self.track_download_button = ttk.Button(actions, text="下载选中曲目", command=self.download_tracks, state="disabled")
        self.track_download_button.pack(side="left", padx=px(0, 8))
        ttk.Button(actions, text="在 Apple Music 中打开 ↗", command=self.open_apple).pack(side="left")
        ttk.Label(page, textvariable=self.catalog_note, style="Muted.TLabel", wraplength=px(900)).pack(anchor="w", pady=px(0, 6))
        frame = ttk.Frame(page)
        frame.pack(fill="both", expand=True)
        self.catalog_tree = ttk.Treeview(frame, columns=("number", "title", "artist", "album", "time"), show="headings", selectmode="extended")
        for key, text, width in (("number", "#", 40), ("title", "名称", 310), ("artist", "艺人", 160), ("album", "专辑", 180), ("time", "时长", 65)):
            self.catalog_tree.heading(key, text=text, anchor="e" if key == "time" else "w")
            self.catalog_tree.column(key, width=px(width), minwidth=px(35), anchor="e" if key == "time" else "w", stretch=key in ("title", "album"))
        self.catalog_tree.tag_configure("odd", background="#ffffff")
        self.catalog_tree.tag_configure("even", background="#fafafa")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.catalog_tree.yview)
        scroll.pack(side="right", fill="y")
        self.catalog_tree.pack(side="left", fill="both", expand=True)
        self.catalog_tree.configure(yscrollcommand=scroll.set)
        self.catalog_tree.bind("<<TreeviewSelect>>", self.select_catalog)
        self.catalog_tree.bind("<Double-1>", self.expand_album)
        self.catalog_menu = bind_context_menu(self.catalog_tree, [
            ("下载选中曲目 / 专辑", lambda: self.queue_links(self.selected_catalog_links())),
            ("查看曲目 / 在 Apple Music 中打开", self.view_catalog_selection),
            ("复制 Apple Music 链接", lambda: self.copy_lines(self.selected_catalog_links()))])
        ttk.Label(page, text="双击专辑查看曲目 · Ctrl / Shift 多选歌曲 · 目录来自 Apple 的公开搜索接口", style="Muted.TLabel").pack(side="bottom", before=frame, anchor="w", pady=px(6, 0))

    def build_queue(self, page):
        px = self.px
        self.heading(page, "下载与任务")
        link_card = card(page, highlightthickness=px(1), padx=px(10), pady=px(8))
        link_card.pack(fill="x")
        self.links = scrolledtext.ScrolledText(link_card, height=2, font=("PingFang SC", 10), wrap="word", relief="flat", borderwidth=0, padx=px(9), pady=px(8))
        self.links.pack(fill="x")
        row = ttk.Frame(page)
        row.pack(fill="x", pady=px(10, 12))
        self.download_button = ttk.Button(row, text="↓ 开始下载并处理", style="Accent.TButton", command=self.start_download)
        self.download_button.pack(side="left")
        self.retry_button = ttk.Button(row, text="仅重试失败项", command=self.retry_failed, state="disabled")
        self.retry_button.pack(side="left", padx=px(5))
        self.tag_results_button = ttk.Button(row, text="本次成品自动匹配", command=self.open_tag_results)
        self.tag_results_button.pack(side="left", padx=px(9))
        ttk.Button(row, text="打开所在文件夹", command=self.reveal_queue_selection).pack(side="left")
        ttk.Button(row, text="查看日志和报告", command=lambda: self.open_folder(ROOT / "logs")).pack(side="right")
        self.links.bind("<<Modified>>", self.preview_links)
        logs = ttk.Frame(page)
        logs.pack(side="bottom", fill="x")
        bar = ttk.Frame(logs)
        bar.pack(fill="x")
        self.log_toggle = ttk.Button(bar, text="▸ 服务日志面板", command=self.toggle_service_log)
        self.log_toggle.pack(side="left")
        ttk.Button(bar, text="发送验证码", command=self.quick_code).pack(side="left", padx=px(5))
        self.service_log = scrolledtext.ScrolledText(logs, height=3, bg=CARD, fg=SECONDARY, relief="flat",
                                                     font=(FONT, 9), padx=px(8), state="disabled")
        self.log_view = scrolledtext.ScrolledText(logs, height=2, wrap="word", font=(FONT, 9),
                                                  background=CARD, foreground=SECONDARY, relief="flat", state="disabled")
        self.log_view.pack(fill="x")
        self.queue_tabs = ttk.Notebook(page, style="Studio.TNotebook")
        self.queue_tabs.pack(fill="both", expand=True)
        downloads, frame = ttk.Frame(self.queue_tabs), ttk.Frame(self.queue_tabs)
        self.queue_tabs.add(downloads, text="下载队列")
        self.queue_tabs.add(frame, text="转码与成品")
        self.queue_tree = ttk.Treeview(downloads, columns=("title", "quality", "progress", "status"), show="headings", height=3)
        for key, title, width in (("title", "曲目/链接", 330), ("quality", "音质规格", 165), ("progress", "进度", 75), ("status", "状态", 100)):
            self.queue_tree.heading(key, text=title, anchor="w")
            self.queue_tree.column(key, width=px(width), minwidth=px(45), stretch=key == "title")
        scrollbar = ttk.Scrollbar(downloads, command=self.queue_tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.queue_tree.configure(yscrollcommand=scrollbar.set)
        self.queue_tree.pack(fill="both", expand=True)
        self.queue_tree.tag_configure("失败", foreground="#c51c35")
        self.queue_tree.tag_configure("已跳过", foreground=SECONDARY)
        self.queue_tree.bind("<Double-1>", self.queue_detail)
        self.queue_menu = bind_context_menu(self.queue_tree, [
            ("打开所在文件夹（定位文件）", self.reveal_queue_selection),
            ("仅重试此失败项", self.retry_selected),
            ("复制任务链接", lambda: self.copy_lines(focused_selection(self.queue_tree)))],
            prepare=lambda menu: menu.entryconfigure(1, state="normal" if self.retryable_selection() else "disabled"))
        self.tree = ResultTable(frame, columns=("file", "preset", "status", "detail"), show="headings", height=4)
        for key, text, width in (("file", "曲目", 260), ("preset", "格式", 70), ("status", "状态", 120), ("detail", "校验 / 说明", 300)):
            self.tree.heading(key, text=text)
            self.tree.column(key, width=px(width), minwidth=px(50))
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.tag_configure("failed", foreground="#d70015")
        self.tree.tag_configure("ok", foreground="#248a3d")
        self.tree.tag_configure("skipped", foreground=SECONDARY)
        self.tree.bind("<Double-1>", self.show_result)
        self.result_menu = bind_context_menu(self.tree, [("打开所在文件夹（定位文件）", self.reveal_queue_selection)])
        self.row_results = {}

    def reveal_queue_selection(self):
        results = self.queue_tabs.index("current") == 1
        rows = focused_selection(self.tree if results else self.queue_tree)
        if not rows:
            self.open_output()
            return
        item = (self.row_results if results else self.queue_rows)[rows[0]]
        if item.get("output") and item["status"] in ("完成", "已跳过", "已验证并跳过"):
            self.reveal_in_explorer(item["output"])
        else:
            self.phase.set("所选任务尚无已归档的成品。")

    def retryable_selection(self):
        row = self.queue_rows.get(self.queue_tree.focus())
        return failed_download_urls([row]) if row and not self.activity_busy() else []

    def retry_selected(self):
        urls = self.retryable_selection()
        if urls:
            self.start_download(urls, retry=True)

    def queue_detail(self, event):
        key = self.queue_tree.identify_row(event.y)
        if key:
            row = self.queue_rows[key]
            messagebox.showinfo("下载任务", row.get("detail") or row["url"], parent=self.root)

    def update_queue_row(self, data):
        url = data["url"]
        row = self.queue_rows.setdefault(url, {"url": url, "progress": 0, "status": "等待中"})
        row.update(data)
        values = (row.get("title") or url, row.get("quality") or "—", f'{row["progress"]}%', row["status"])
        if self.queue_tree.exists(url):
            self.queue_tree.item(url, values=values, tags=(row["status"],))
        else:
            self.queue_tree.insert("", "end", iid=url, values=values, tags=(row["status"],))
        self.update_retry()

    def update_retry(self):
        enabled = not self.activity_busy() and failed_download_urls(self.queue_rows.values())
        self.retry_button.configure(state="normal" if enabled else "disabled")

    def retry_failed(self):
        urls = failed_download_urls(self.queue_rows.values())
        if urls:
            self.start_download(urls, retry=True)

    def preview_links(self, _event=None):
        if self.links.edit_modified():
            self.links.edit_modified(False)
            if self.activity_busy():
                return
            try:
                urls = parse_links(self.links.get("1.0", "end"))
            except ValueError:
                urls = []
            for key in list(self.queue_rows):
                if self.queue_rows[key]["status"] == "等待中" and key not in urls:
                    self.queue_tree.delete(key)
                    del self.queue_rows[key]
            for url in urls:
                if url not in self.queue_rows:
                    self.update_queue_row(download_item(self.catalog_by_url.get(url, url)))

    def toggle_service_log(self):
        if self.service_log.frame.winfo_manager():
            self.service_log.pack_forget()
            self.log_view.pack(fill="x")
            self.log_toggle.configure(text="▸ 服务日志面板")
        else:
            self.log_view.pack_forget()
            self.service_log.pack(fill="x")
            self.log_toggle.configure(text="▾ 服务日志面板")

    def quick_code(self):
        session = self.service_session
        if not self.service_started_by_app or session is None or not session.is_file():
            messagebox.showinfo("发送验证码", "请在启动该服务的终端窗口输入验证码。", parent=self.root)
            return
        code = simpledialog.askstring("双重认证", "请输入 6 位 Apple 验证码", show="●", parent=self.root)
        if code is None:
            return
        code = code.strip()
        if not re.fullmatch(r"[0-9]{6}", code):
            messagebox.showerror("发送验证码", "请输入 6 位数字。", parent=self.root)
            return
        from mac_service import send_verification_code
        try:
            send_verification_code(session, code)
        except (OSError, RuntimeError, ValueError):
            messagebox.showerror("发送验证码", "请在启动该服务的终端窗口输入验证码。", parent=self.root)
        else:
            self.append_service_log("验证码已发送。请在终端查看登录结果。")

    def append_service_log(self, line):
        view = self.service_log
        view.configure(state="normal")
        view.insert("end", line + "\n")
        if int(view.index("end-1c").split(".")[0]) > 1200:
            view.delete("1.0", "200.0")
        view.see("end")
        view.configure(state="disabled")

    def build_convert(self, page):
        px = self.px
        top = ttk.Frame(page)
        top.pack(fill="x", pady=px(0, 8))
        ttk.Label(top, text="本地转码", style="Heading.TLabel").pack(side="left")
        self.studio_mode = tk.StringVar(value="batch")
        for text, value in (("整轨 CUE 自动分轨", "cue"), ("文件 / 文件夹批量转码", "batch")):
            ttk.Radiobutton(top, text=text, variable=self.studio_mode, value=value,
                            command=self.switch_studio_mode).pack(side="right", padx=px(5))

        panel = card(page, highlightthickness=px(1), padx=px(14), pady=px(9))
        panel.pack(fill="x")
        tk.Label(panel, text="编码与质量", font=(FONT, 11, "bold"), fg=INK, bg=CARD).pack(anchor="w")
        row = tk.Frame(panel, bg=CARD)
        row.pack(fill="x", pady=px(5, 0))
        self.profile_box = ttk.Combobox(row, state="readonly", width=16)
        self.profile_box.pack(side="left")
        self.profile_box.bind("<<ComboboxSelected>>", self.select_profile)
        self.quality_label = tk.Label(row, bg=SELECTED, fg="#ac1832", font=(FONT, 9), padx=px(7))
        self.quality_label.pack(side="left", padx=px(8))
        self.delete_preset_button = ttk.Button(row, text="删除自定义预设", command=self.remove_preset)
        self.delete_preset_button.pack(side="right")
        ttk.Button(row, text="保存为自定义预设", command=self.preset_dialog).pack(side="right", padx=px(6))

        dsp = card(page, highlightthickness=px(1), padx=px(14), pady=px(8))
        dsp.pack(fill="x", pady=px(7, 8))
        tk.Label(dsp, text="Hi-Res DSP", bg=CARD, fg=INK, font=(FONT, 11, "bold")).pack(anchor="w")
        row = tk.Frame(dsp, bg=CARD)
        row.pack(fill="x", pady=px(4, 2))
        self.dsp_inputs = {}
        for key, title, choices in (
            ("sample_rate", "采样率", {"original": "保持原样", "48000": "48 kHz", "44100": "44.1 kHz"}),
            ("bit_depth", "位深", {"original": "保持原样", "24": "24-bit", "16": "16-bit"}),
            ("loudness", "响度", {"none": "关闭", "replaygain": "ReplayGain", "ebu_r128": "EBU R128"}),
        ):
            tk.Label(row, text=title, bg=CARD, fg=SECONDARY).pack(side="left", padx=px(0, 4))
            box = ttk.Combobox(row, state="readonly", values=list(choices.values()), width=10)
            box.pack(side="left", padx=px(0, 13))
            self.dsp_inputs[key] = (box, choices)
            box.bind("<<ComboboxSelected>>", self.select_dsp)
        tk.Label(dsp, text="位深作用于编码前的 PCM。Opus 固定 48 kHz；ReplayGain 写入播放增益标签。",
                 font=(FONT, 9), fg=SECONDARY, bg=CARD).pack(anchor="w")

        actions = ttk.Frame(page)
        actions.pack(fill="x", pady=px(0, 6))
        self.convert_button = ttk.Button(actions, style="Accent.TButton", command=self.start_convert)
        self.convert_button.pack(side="right")
        self.batch_buttons = ttk.Frame(actions)
        ttk.Button(self.batch_buttons, text="选择文件夹", command=self.choose_source_folder).pack(side="left")
        ttk.Button(self.batch_buttons, text="选择音频文件…", command=self.choose_files).pack(side="left", padx=px(6))
        self.cue_button = ttk.Button(actions, text="选择 CUE 文件…", command=self.choose_cue)

        self.batch_panel = ttk.Frame(page)
        self.selection_label = ttk.Label(self.batch_panel, style="Muted.TLabel")
        self.selection_label.pack(anchor="w")
        self.source_entry = ttk.Entry(self.batch_panel, textvariable=self.source_folder)
        self.source_entry.pack(fill="x", pady=px(4))
        self.source_mode.trace_add("write", lambda *_: self.update_source_view())
        self.update_source_view()

        self.cue_sheet = None
        self.cue_panel = ttk.Frame(page)
        self.cue_label = ttk.Label(self.cue_panel, text="选择包含 INDEX 01 的单文件 CUE。", style="Muted.TLabel")
        self.cue_label.pack(fill="x", pady=px(0, 4))
        frame = ttk.Frame(self.cue_panel)
        frame.pack(fill="both", expand=True)
        self.cue_tree = ttk.Treeview(frame, columns=("number", "title", "artist", "start", "duration"),
                                     show="headings", height=2)
        for key, label, width in (("number", "音轨", 58), ("title", "曲名", 225), ("artist", "艺人", 150),
                                  ("start", "起始", 88), ("duration", "时长", 88)):
            self.cue_tree.heading(key, text=label, anchor="w")
            self.cue_tree.column(key, width=px(width), minwidth=px(45), stretch=key in ("title", "artist"))
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.cue_tree.yview)
        scroll.pack(side="right", fill="y")
        self.cue_tree.configure(yscrollcommand=scroll.set)
        self.cue_tree.pack(fill="both", expand=True)
        self.refresh_profiles()
        self.switch_studio_mode()

    def update_source_view(self):
        if self.source_mode.get() == "files":
            self.source_entry.pack_forget()
            self.selection_label.configure(text=f"已选 {len(self.file_selection)} 个文件")
        else:
            self.selection_label.configure(text="输入文件夹（包含子目录）")
            self.source_entry.pack(fill="x", pady=self.px(4))

    def switch_studio_mode(self):
        for widget in (self.batch_panel, self.cue_panel, self.batch_buttons, self.cue_button):
            widget.pack_forget()
        cue = self.studio_mode.get() == "cue"
        (self.cue_button if cue else self.batch_buttons).pack(side="left")
        (self.cue_panel if cue else self.batch_panel).pack(fill="both", expand=True)
        self.convert_button.configure(text="开始分轨并转码" if cue else "开始批量转码")

    def choose_cue(self):
        value = filedialog.askopenfilename(parent=self.root, title="选择整轨 CUE", filetypes=[("CUE", "*.cue")])
        if not value:
            return
        try:
            probe = Pipeline(self.read_settings()).probe
            try:
                sheet = parse_cue(value, probe)
            except FileNotFoundError:
                audio = filedialog.askopenfilename(parent=self.root, title="选择 CUE 引用的整轨音频",
                    initialdir=str(Path(value).parent), filetypes=[("整轨音频", "*.flac *.wav *.ape *.wv *.m4a")])
                if not audio:
                    return
                sheet = parse_cue(value, probe, audio)
            self.cue_tree.delete(*self.cue_tree.get_children())
            self.cue_sheet = sheet
            self.cue_label.configure(text=f"{sheet.title} · {len(sheet.tracks)} 轨 · {sheet.audio.name}")
            def stamp(seconds):
                minutes, rest = divmod(round(seconds * 1000), 60000)
                return f"{minutes:02}:{rest / 1000:06.3f}"
            for track in sheet.tracks:
                self.cue_tree.insert("", "end", values=(f"{track.number:02}", track.title, track.performer,
                                     stamp(track.start_sec), stamp(track.end_sec - track.start_sec)))
        except (OSError, ValueError) as exc:
            messagebox.showerror("读取 CUE", str(exc), parent=self.root)

    def refresh_profiles(self):
        self.profile_list = list(profiles(self.settings.transcode_presets).values())
        self.profile_box.configure(values=[p.name for p in self.profile_list])
        p = self.studio_profile()
        self.profile_box.set(p.name)
        self.quality_label.configure(text=p.quality)
        self.delete_preset_button.configure(state="normal" if p.id.startswith("custom_") else "disabled")
        self.active_output.set("自定义预设: " + (p.name if len(p.name) <= 12 else p.name[:11] + "…"))
        for key, (box, choices) in self.dsp_inputs.items():
            box.set(choices[getattr(p.dsp, key)])

    def persist_studio(self, settings):
        try:
            settings.save()
            self.settings = settings
        except OSError as exc:
            messagebox.showerror("保存转码设置", str(exc), parent=self.root)
        self.refresh_profiles()

    def select_profile(self, _event=None):
        p = self.profile_list[self.profile_box.current()]
        settings = dataclasses.replace(self.settings, active_transcode_preset=p.id)
        if p.id.startswith("custom_"):
            for key, value in dataclasses.asdict(p.dsp).items():
                setattr(settings, "dsp_" + key, value)
        self.persist_studio(settings)

    def select_dsp(self, _event=None):
        changes = {"dsp_" + key: list(choices)[box.current()] for key, (box, choices) in self.dsp_inputs.items()}
        self.persist_studio(dataclasses.replace(self.settings, **changes))

    def preset_dialog(self):
        p = self.studio_profile()
        dialog = tk.Toplevel(self.root)
        dialog.title("保存为自定义预设")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        px = self.px
        body = ttk.Frame(dialog, padding=px(16))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="预设名称").grid(row=0, column=0, sticky="w", padx=px(0, 12))
        name = ttk.Entry(body, width=24)
        name.grid(row=0, column=1, sticky="ew")
        name.focus_set()
        value = None
        if p.compression is not None:
            field, label, choices = "compression", "FLAC 压缩等级", range(9)
        elif p.bitrate is not None:
            field, label, choices = "bitrate", "码率（kb/s）", ()
        elif p.vbr_quality is not None:
            field, label, choices = "vbr_quality", "VBR 质量", range(10)
        if any(v is not None for v in (p.compression, p.bitrate, p.vbr_quality)):
            ttk.Label(body, text=label).grid(row=1, column=0, sticky="w", pady=px(7))
            value = ttk.Combobox(body, values=list(choices), width=18, state="readonly" if choices else "normal")
            value.set(str(getattr(p, field)))
            value.grid(row=1, column=1, sticky="ew")
        ttk.Label(body, text="同时保存当前 DSP 设置。", style="Muted.TLabel").grid(row=2, columnspan=2, sticky="w", pady=px(6))
        def save():
            try:
                settings = dataclasses.replace(self.settings)
                changes = {field: int(value.get())} if value is not None else {}
                save_custom_preset(settings, name.get(), p, **changes)
                settings.save()
                self.settings = settings
                self.refresh_profiles()
                dialog.destroy()
            except (ValueError, OSError) as exc:
                messagebox.showerror("保存预设", str(exc), parent=dialog)
        actions = ttk.Frame(body)
        actions.grid(row=3, columnspan=2, sticky="e")
        ttk.Button(actions, text="取消", command=dialog.destroy).pack(side="left", padx=px(5))
        ttk.Button(actions, text="保存", command=save, style="Accent.TButton").pack(side="left")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.bind("<Return>", lambda _: save())
        dialog.grab_set()
        return dialog

    def remove_preset(self):
        settings = dataclasses.replace(self.settings)
        delete_custom_preset(settings, settings.active_transcode_preset)
        self.persist_studio(settings)

    def build_settings(self, page):
        px = self.px
        self.heading(page, "设置", "管理下载、转码工具与音乐库位置。")
        canvas = tk.Canvas(page, bg="white", highlightthickness=0, yscrollincrement=px(20))
        scroll = ttk.Scrollbar(page, command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.configure(yscrollcommand=scroll.set)
        content = ttk.Frame(canvas)
        window = canvas.create_window(0, 0, window=content, anchor="nw")
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        content.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))

        def section(title):
            panel = card(content, highlightthickness=px(1), padx=px(14), pady=px(3))
            panel.pack(fill="x", pady=px(0, 5))
            tk.Label(panel, text=title, bg=CARD, fg=INK, font=(FONT, 12, "bold")).pack(anchor="w", pady=px(0, 3))
            body = tk.Frame(panel, bg=CARD)
            body.pack(fill="x")
            return body

        grid = section("路径与工具")
        grid.columnconfigure(1, weight=1)
        for index, (name, key) in enumerate((("AMDL 安装目录", "amdl_root"), ("freaccmd", "freac"), ("音乐库位置", "output"))):
            tk.Label(grid, text=name, bg=CARD, fg=SECONDARY, font=(FONT, 10)).grid(row=index, column=0, sticky="w", padx=px(0, 15), pady=px(1))
            ttk.Entry(grid, textvariable=self.vars[key]).grid(row=index, column=1, sticky="ew", pady=px(1))
            ttk.Button(grid, text="浏览…", command=lambda k=key: self.browse_setting(k)).grid(row=index, column=2, padx=px(10, 0))
        ttk.Button(grid, text="打开所在文件夹", command=self.open_output).grid(row=2, column=3, padx=px(5, 0))
        row = section("下载与地区")
        tk.Label(row, bg=CARD, fg=SECONDARY, font=(FONT, 10), text="并行曲目数").pack(side="left")
        ttk.Spinbox(row, from_=1, to=10, width=4, textvariable=self.vars["workers"]).pack(side="left", padx=px(10, 24))
        tk.Label(row, bg=CARD, fg=SECONDARY, font=(FONT, 10), text="AMDL 商店地区").pack(side="left")
        ttk.Entry(row, width=5, textvariable=self.vars["storefront"]).pack(side="left", padx=px(10))
        self.save_button = ttk.Button(row, text="保存并检查路径", command=self.save_settings, style="Accent.TButton")
        self.save_button.pack(side="right")
        automation = section("解密服务自动化")
        self.service_options(automation, card=True).pack(anchor="w")
        tk.Label(automation, text="请在下载服务的终端窗口登录 Apple Music。登录会话保存在本机。",
                 bg=CARD, fg=SECONDARY, font=(FONT, 9)).pack(anchor="w")
        ttk.Button(automation, text="准备环境并打开登录服务", command=self.open_service).pack(anchor="w")
        pipeline = section("下载后自动流水线")
        self.automation_vars = {}
        for index, (key, title) in enumerate(AUTOMATION_OPTIONS.items()):
            var = self.automation_vars[key] = tk.BooleanVar(self.root, value=getattr(self.settings, key))
            ttk.Checkbutton(pipeline, text=title, variable=var, style="Card.TCheckbutton").grid(
                row=index // 2, column=index % 2, sticky="w", padx=px(0, 15))
        tk.Label(pipeline, text="整理模板（简洁布局取文件名）", bg=CARD, fg=SECONDARY).grid(row=2, column=0, sticky="w")
        self.vars["organize_template"] = tk.StringVar(value=self.settings.organize_template)
        ttk.Entry(pipeline, textvariable=self.vars["organize_template"]).grid(row=2, column=1, sticky="ew")
        pipeline.columnconfigure(1, weight=1)
        layout_row = tk.Frame(pipeline, bg=CARD)
        layout_row.grid(row=3, column=0, columnspan=2, sticky="ew", pady=px(3))
        tk.Label(layout_row, text="下载目录层级", bg=CARD, fg=SECONDARY).pack(side="left", padx=px(0, 10))
        self.layout_box = ttk.Combobox(layout_row, values=tuple(FOLDER_LAYOUT_LABELS.values()),
                                       state="readonly", width=22)
        self.layout_box.set(FOLDER_LAYOUT_LABELS[self.settings.folder_layout])
        self.layout_box.pack(side="left")
        self.layout_box.bind("<<ComboboxSelected>>", self.save_folder_layout)
        ttk.Button(layout_row, text="整理已有杂乱目录", command=self.flatten_legacy).pack(side="left", padx=px(5))
        update = section("软件更新")
        self.update_note = tk.StringVar(value=f"当前版本 {app_updater.APP_VERSION}")
        self.check_button = ttk.Button(update, text="检查更新", command=self.check_updates)
        self.check_button.pack(side="right")
        tk.Label(update, textvariable=self.update_note, bg=CARD, fg=SECONDARY).pack(side="left")
        ttk.Label(content, text="搜索栏地区只影响目录检索；实际下载权限由账号决定。\n配置保存在用户的 Application Support 目录，下载服务使用本机 Docker。", style="Muted.TLabel").pack(anchor="w", pady=px(15))
        ttk.Label(content, text="当前音乐库", font=("PingFang SC", 12, "bold")).pack(anchor="w", pady=px(2, 4))
        ttk.Label(content, textvariable=self.vars["output"], style="Muted.TLabel").pack(anchor="w")

        def scroll_page(event):
            if event.delta:
                steps = event.delta if self.root.tk.call("tk", "windowingsystem") == "aqua" else (1 if event.delta > 0 else -1)
                canvas.yview_scroll(-steps, "units")
                return "break"

        def bind_wheel(widget):
            widget.bind("<MouseWheel>", scroll_page)
            for child in widget.winfo_children():
                bind_wheel(child)
        bind_wheel(canvas)

    def save_folder_layout(self, _event=None):
        settings = dataclasses.replace(self.settings, folder_layout=tuple(FOLDER_LAYOUT_LABELS)[self.layout_box.current()])
        try:
            settings.save()
            self.settings = settings
        except OSError as exc:
            self.layout_box.set(FOLDER_LAYOUT_LABELS[self.settings.folder_layout])
            messagebox.showerror("下载目录层级", str(exc), parent=self.root)

    def flatten_legacy(self):
        title = "整理已有杂乱目录"
        root = Path(self.vars["output"].get().strip())
        layout = tuple(FOLDER_LAYOUT_LABELS)[self.layout_box.current()]
        if not root.is_absolute() or not root.is_dir() or layout == "legacy_task":
            messagebox.showinfo(title, "请选择已有音乐库目录和一种简洁目录层级。", parent=self.root)
            return
        def error(detail):
            messagebox.showerror(title, detail, parent=self.root)
        def complete(summary):
            self.library.refresh()
            errors = summary["errors"]
            messagebox.showinfo(title, f"已移动 {summary['moved']} 首，跳过 {summary['skipped']} 首，"
                                f"错误 {len(errors)} 项。" + ("\n" + errors[0] if errors else ""), parent=self.root)
        def confirm(plan):
            items, _, errors = plan
            count = sum(item.status == "ready" for item in items)
            note = f"{root}\n预计移动 {count} 首，跳过 {len(items)-count} 首，读取错误 {len(errors)} 项。"
            if not count:
                messagebox.showinfo(title, note + ("\n" + errors[0] if errors else ""), parent=self.root)
            elif messagebox.askyesno(title, note + "\n按此预览移动文件及配套歌词？", parent=self.root, default="no"):
                self.tag_panel.background(lambda: apply_legacy_plan(plan), complete, on_error=error)
        self.tag_panel.background(lambda: plan_legacy_task_folders(root, layout), confirm, on_error=error)

    def read_settings(self):
        return dataclasses.replace(super().read_settings(), folder_layout=tuple(FOLDER_LAYOUT_LABELS)[self.layout_box.current()],
                                   **{k: v.get() for k, v in self.automation_vars.items()})

    def check_updates(self):
        if not self.interactive or self.updating:
            return
        self.updating = True
        self.check_button.configure(state="disabled")
        self.update_note.set("正在检查更新…")
        def work():
            self.catalog_events.put(("release", 0, app_updater.check_latest_release()))
        threading.Thread(target=work, daemon=True).start()

    def release_checked(self, result):
        self.updating = False
        self.check_button.configure(state="normal")
        status = result["status"]
        if status == "update_available":
            self.release_url = result["url"]
            label = result["latest"] + (" 预览版" if result.get("prerelease") else "")
            self.update_note.set("有可用更新 · " + label)
            self.release_button.configure(text=label + " ↗")
            self.update_badge.pack(side="bottom", padx=self.px(10), pady=self.px(3))
        elif status == "no_mac_release":
            self.release_url = None
            self.update_badge.pack_forget()
            self.update_note.set("当前尚无适用的 Apple Silicon 更新包")
        elif status == "up_to_date":
            self.update_badge.pack_forget()
            self.update_note.set("已是最新版本 · " + app_updater.APP_VERSION)
        else:
            self.update_note.set("暂时无法连接 GitHub，可稍后重试")

    def build_library(self, page):
        self.library = LibraryBrowser(page, self)
        self.library.pack(fill="both", expand=True)
        self.library_tree = self.library.tree

    def paint_nav(self, key, hover=False):
        active = self.current_page == key
        background = SELECTED if active else ("#ebebf0" if hover else SIDE)
        self.nav_buttons[key].configure(bg=background, fg=RED if active else INK)
        marker = self.nav_markers[key]
        marker.configure(bg=RED if active else background)
        marker.master.itemconfigure(marker.master.shape, fill=background, outline=background)

    def show_page(self, key):
        self.current_page = key
        if key in ("tags", "library", "settings"):
            self.workflow_footer.pack_forget()
            self.footer_separator.pack_forget()
        elif not self.workflow_footer.winfo_manager():
            self.workflow_footer.pack(side="bottom", fill="x", before=self.body_container)
            self.footer_separator.pack(side="bottom", fill="x", before=self.body_container)
        for name, page in self.pages.items():
            page.pack_forget()
            self.paint_nav(name)
        self.pages[key].pack(fill="both", expand=True)
        if key == "library" and self.interactive and self.library.scanned != self.vars["output"].get():
            self.library.refresh()

    def search_catalog(self):
        query = self.query.get()
        if not query.strip():
            self.search_entry.focus_set()
            return
        self.catalog_generation += 1
        generation = self.catalog_generation
        country = self.catalog_country.get()
        entity = {"综合": "all", "歌曲": "song", "专辑": "album"}.get(self.search_type.get(), "all")
        self.catalog_note.set("正在查询目录…")
        self.album_download_button.configure(state="disabled")
        self.track_download_button.configure(state="disabled")
        self.show_page("discover")

        def worker():
            try:
                result = lookup(query, country, entity)
                self.catalog_events.put(("catalog", generation, result))
            except Exception as exc:
                self.catalog_events.put(("catalog_error", generation, (str(exc), query)))
        threading.Thread(target=worker, daemon=True).start()

    def render_catalog(self, result):
        self.catalog_mode = result["mode"]
        self.current_url = result["url"]
        self.result_country = result["country"]
        if result.get("from_url"):
            choices = tuple(self.country_box["values"])
            if self.result_country not in choices and re.fullmatch(r"[a-z]{2}", self.result_country):
                self.country_box.configure(values=choices + (self.result_country,))
            self.catalog_country.set(self.result_country)
        self.catalog_tree.delete(*self.catalog_tree.get_children())
        self.catalog_items.clear()
        items = result["items"]
        for item in items:
            if item.get("trackId") or item.get("collectionId"):
                link = item_url(item, self.result_country, track=item.get("kind") == "song")
                self.catalog_by_url[link] = catalog_download(item, link)
        collection = next((item for item in items if item.get("wrapperType") == "collection"), None)
        tracks = [item for item in items if item.get("kind") == "song"]
        visible = tracks if self.catalog_mode in ("album", "song") else items
        for index, item in enumerate(visible):
            is_track = item.get("kind") == "song"
            duration = item.get("trackTimeMillis", 0) // 1000
            number = index + 1
            if self.catalog_mode in ("album", "song"):
                number = item.get("trackNumber") or number
            album_label = f"{item['trackCount']} 首歌曲" if item.get("trackCount") else "专辑"
            row = self.catalog_tree.insert("", "end", tags=(("odd", "even")[index % 2],), values=(number if is_track else "专辑",
                item.get("trackName") if is_track else item.get("collectionName", ""), item.get("artistName", ""),
                item.get("collectionName", "") if is_track else album_label,
                f"{duration // 60}:{duration % 60:02}" if duration else "—"))
            self.catalog_items[row] = item
        if self.catalog_mode == "playlist":
            self.current_item = None
            self.art_generation += 1
            self.cover.configure(image="", text="♫")
            self.album_kind.configure(text="歌单")
            self.album_title.configure(text="Apple Music 歌单")
            self.album_artist.configure(text="使用链接直接下载")
            self.album_detail.configure(text="此公开目录不提供歌单曲目；下载引擎仍可处理链接。")
            self.album_download_button.configure(text="↓ 下载歌单", state="normal" if not self.activity_busy() else "disabled")
            self.track_download_button.configure(state="disabled")
            self.catalog_note.set("已识别歌单链接。")
            return
        if not items:
            self.catalog_note.set("这个地区的公开目录没有返回结果；可换地区检索，或到「下载与任务」直接使用链接。")
            self.current_item = None
            self.art_generation += 1
            self.cover.configure(image="", text="♫")
            self.album_kind.configure(text="APPLE MUSIC")
            self.album_title.configure(text="未找到目录结果")
            self.album_artist.configure(text="试试其他地区或关键词")
            self.album_detail.configure(text="也可使用原链接直接下载")
            self.album_download_button.configure(state="disabled")
            self.track_download_button.configure(state="disabled")
            return
        self.set_hero(collection or visible[0])
        if visible and (self.catalog_mode == "song" or visible[0].get("kind") == "song"):
            first = self.catalog_tree.get_children()[0]
            self.catalog_tree.selection_set(first)
            self.select_catalog()
        if result.get("fallback_from"):
            self.catalog_note.set(f"{result['fallback_from'].upper()} 目录无直接结果，已自动在 {result['country'].upper()} 目录找到 {len(visible)} 项结果 · 实际下载权限由账号决定")
            return
        self.catalog_note.set(f"{len(visible)} {'首歌曲' if tracks and self.catalog_mode != 'search' else '项结果'} · {result['country'].upper()} 目录 · 实际下载音质以引擎取流结果为准")

    def set_hero(self, item):
        self.current_item = item
        is_track = item.get("kind") == "song"
        self.album_kind.configure(text="歌曲" if is_track else "专辑")
        self.album_title.configure(text=item.get("trackName") if is_track else item.get("collectionName", ""))
        self.album_artist.configure(text=item.get("artistName", ""))
        year = item.get("releaseDate", "")[:4]
        detail = " · ".join(str(value) for value in (year, item.get("primaryGenreName"), f"{item['trackCount']} 首歌曲" if item.get("trackCount") else None) if value)
        self.album_detail.configure(text=detail)
        self.album_download_button.configure(text="↓ 下载整张专辑", state="normal" if item.get("collectionId") and not self.activity_busy() else "disabled")
        self.track_download_button.configure(state="normal" if is_track and not self.activity_busy() else "disabled")
        self.art_generation += 1
        generation = self.art_generation
        self.cover.configure(image="", text="♫")
        self.art_image = None
        ffmpeg = self.settings.ffmpeg
        def worker():
            try:
                data = artwork_png(item, ffmpeg, self.px(192))
                self.catalog_events.put(("art", generation, data))
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def select_catalog(self, _event=None):
        selected = self.catalog_tree.selection()
        if selected:
            item = self.catalog_items.get(selected[0])
            if item and self.catalog_mode == "search" and item is not self.current_item:
                self.set_hero(item)
            self.track_download_button.configure(state="normal" if any(self.catalog_items.get(row, {}).get("kind") == "song" for row in selected) and not self.activity_busy() else "disabled")

    def expand_album(self, _event=None):
        selected = self.catalog_tree.selection()
        if selected:
            item = self.catalog_items.get(selected[0], {})
            if item.get("collectionId"):
                self.query.set(item_url(item, getattr(self, "result_country", "") or self.catalog_country.get()))
                self.search_catalog()

    def selected_catalog_links(self):
        items = (self.catalog_items[row] for row in focused_selection(self.catalog_tree))
        return [item_url(item, self.result_country, track=item.get("kind") == "song") for item in items]

    def view_catalog_selection(self):
        rows = focused_selection(self.catalog_tree)
        if rows:
            link = self.selected_catalog_links()[0]
            if self.catalog_items[rows[0]].get("kind") == "song":
                webbrowser.open(link)
            else:
                self.query.set(link)
                self.search_catalog()

    def download_album(self):
        if self.catalog_mode == "playlist" and self.current_url:
            links = [self.current_url]
        elif self.current_item:
            links = [item_url(self.current_item, getattr(self, "result_country", "") or self.catalog_country.get())]
        else:
            return
        self.queue_links(links)

    def download_tracks(self):
        items = [self.catalog_items[row] for row in self.catalog_tree.selection() if self.catalog_items[row].get("kind") == "song"]
        if items:
            self.queue_links([item_url(item, getattr(self, "result_country", "") or self.catalog_country.get(), track=True) for item in items])

    def queue_links(self, links):
        if self.activity_busy():
            self.show_page("queue")
            return
        self.links.delete("1.0", "end")
        self.links.insert("1.0", "\n".join(links))
        self.start_download()

    def start_download(self, urls=None, *, retry=False):
        if self.activity_busy() or not self.interactive:
            return
        try:
            urls = urls or parse_links(self.links.get("1.0", "end"))
            settings = self.read_settings()
            presets = self.get_presets()
            pipe = Pipeline(settings, lambda k, v: self.events.put((k, v)))
        except (ValueError, OSError) as exc:
            messagebox.showerror("下载任务", str(exc), parent=self.root)
            return
        self.preparing_download = True
        self.set_controls(False)
        self.show_page("queue")
        self.queue_tabs.select(0)
        cached = dict(self.catalog_by_url)
        if retry:
            cached.update({url: self.queue_rows[url] for url in urls if url in self.queue_rows})
        for url in urls:
            self.update_queue_row(dict(download_item(cached.get(url, url)), status="等待中", detail="", progress=0,
                                       output="", aggregate=False))
        self.phase.set("正在解析曲目并核对曲库…")
        def work():
            try:
                items = resolve_download_items(urls, cached, settings.storefront, retry, settings)
                pending = pipe.prepare_downloads(items)
                if pending:
                    settings.check(download=True)
                self.catalog_events.put(("prepared", 0, (pipe, presets, items, pending, urls)))
            except Exception as exc:
                self.catalog_events.put(("prepare_error", 0, (urls, str(exc))))
        threading.Thread(target=work, daemon=True).start()

    def prepared_download(self, request):
        pipe, presets, items, pending, urls = request
        expanded = {item["url"] for item in items}
        for url in set(urls) - expanded:
            if self.queue_tree.exists(url):
                self.queue_tree.delete(url)
                self.queue_rows.pop(url, None)
        for item in items:
            self.catalog_by_url[item["url"]] = item
            self.update_queue_row(item)
        if not pending:
            self.preparing_download = False
            self.start(pipe.settings, lambda _: None, pipeline=pipe)
            return
        self.download_request = pipe, presets, pending
        try:
            ports = service_status()
            self.show_service_ports(ports)
            if all(ports.values()):
                self.download_ready()
            elif self.open_service(require_confirmation=not pipe.settings.auto_open_service_before_download):
                self.download_ready(wait=True)
        finally:
            if self.download_request:
                self.download_request = None
                self.preparing_download = False
                for item in pending:
                    self.update_queue_row(dict(item, status="已取消", detail="下载环境未就绪"))
                self.set_controls(True)

    def download_ready(self, wait=False):
        if not self.download_request:
            return
        pipe, presets, items = self.download_request
        self.preparing_download = False
        self.download_request = None
        session = self.service_session
        def work(pipeline):
            try:
                if wait and not pipeline.wait_for_service(service_alive=session.exists if session is not None else None):
                    return
                pipeline.download(items, presets, prepared=True)
            except Exception as exc:
                for item in items:
                    if not any(r["url"] == item["url"] for r in pipeline.downloads):
                        pipeline.emit("queue_item", dict(item, status="失败", detail=str(exc)))
                raise
        self.start(pipe.settings, work, downloading=True, pipeline=pipe)

    def open_apple(self):
        try:
            url = self.current_url or (item_url(self.current_item, getattr(self, "result_country", "") or self.catalog_country.get()) if self.current_item else "https://music.apple.com/")
            webbrowser.open(url)
        except Exception as exc:
            messagebox.showerror("Apple Music", str(exc), parent=self.root)

    def start(self, settings, work, downloading=False, *, pipeline=None):
        if getattr(self, "tagging_busy", False):
            self.phase.set("标签任务正在进行，请等待完成后再下载或转码")
            return
        super().start(settings, work, downloading, pipeline=pipeline)
        self.queue_tabs.select(0 if downloading or (pipeline and pipeline.downloads) else 1)
        self.show_page("queue")

    def set_controls(self, enabled):
        super().set_controls(enabled)
        self.update_retry()
        self.album_download_button.configure(state="normal" if enabled and (self.current_item or self.catalog_mode == "playlist") else "disabled")
        self.select_catalog()

    def activity_busy(self):
        return self.preparing_download or self.busy or getattr(self, "tagging_busy", False)

    def open_tag_results(self):
        self.show_page("tags")
        self.tag_panel.load_recent()

    def edit_local_files(self, paths):
        if paths:
            self.show_page("tags")
            self.tag_panel.notebook.select(self.tag_panel.tabs["标签编辑"])
            self.tag_panel.load_paths(paths)

    def convert_local_files(self, paths):
        if paths:
            self.file_selection = [Path(path) for path in paths]
            self.studio_mode.set("batch")
            self.source_mode.set("files")
            self.switch_studio_mode()
            self.show_page("convert")

    def close(self):
        panel = getattr(self, "tag_panel", None)
        if panel is not None and panel.busy:
            panel.stop.set()
            panel.close_after = True
            panel.status.set("正在安全停止标签任务，当前曲目完成后退出…")
            return
        super().close()

    def poll(self):
        try:
            while True:
                kind, generation, value = self.catalog_events.get_nowait()
                if kind in ("catalog", "catalog_error") and generation != self.catalog_generation:
                    continue
                if kind == "release":
                    self.release_checked(value)
                elif kind == "prepared":
                    self.prepared_download(value)
                elif kind == "prepare_error":
                    self.preparing_download = False
                    urls, detail = value
                    for url in urls:
                        self.update_queue_row(dict(url=url, status="失败", detail=detail))
                    self.set_controls(True)
                    messagebox.showerror("下载任务", detail, parent=self.root)
                elif kind == "catalog":
                    self.render_catalog(value)
                elif kind == "catalog_error":
                    detail, query = value
                    self.current_item = None
                    self.art_generation += 1
                    self.catalog_items.clear()
                    self.catalog_tree.delete(*self.catalog_tree.get_children())
                    self.cover.configure(image="", text="♫")
                    self.album_title.configure(text="目录暂时无法载入")
                    self.album_artist.configure(text="可使用链接直接下载")
                    self.album_detail.configure(text="请检查网络，或稍后重试搜索")
                    self.catalog_note.set("目录查询失败；仍可在「下载与任务」中直接下载链接。" + detail)
                    try:
                        url = extract_apple_music_url(query)
                    except ValueError:
                        url = ""
                    if url:
                        self.links.delete("1.0", "end")
                        self.links.insert("1.0", url)
                elif kind == "art" and generation == self.art_generation and value:
                    self.art_image = tk.PhotoImage(master=self.root, data=value)
                    self.cover.configure(image=self.art_image, text="")
        except queue.Empty:
            pass
        super().poll()

    def load_recent(self):
        recent = []
        library = Path(self.vars["output"].get()).resolve()
        for path in sorted((ROOT / "logs").glob("*.json"), reverse=True)[:60]:
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
                results = report.get("results", [])
                if any(r.get("output") and Path(r["output"]).resolve().is_relative_to(library) for r in results) or any(
                    d.get("folder") and Path(d["folder"]).resolve().is_relative_to(library) for d in report.get("downloads", [])
                ):
                    recent.append(report)
            except (ValueError, OSError):
                continue
        if recent and not self.activity_busy() and not self.row_results:
            report = recent[0]
            self.last_report = report
            for result in report.get("results", []):
                row = self.tree.insert("", "end", values=(Path(result["source"]).name, result["preset"].upper(), result["status"], result["detail"]), tags=("failed" if result["status"] == "失败" else "ok",))
                self.row_results[row] = result
            self.phase.set(f"最近任务：{len(report.get('results', []))} 个输出；可在「下载与任务」查看")


def main():
    root = tk.Tk()
    AppleMusicApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
