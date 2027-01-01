"""Local tag/lyrics matching workspace; networking and writes run off the UI thread."""
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from music_core import ROOT
from mac_artwork import RETINA_COVER_EDGE, fallback_preview
from music_app import bind_context_menu, focused_selection
from music_catalog import artwork_png, fetch_artwork, lookup
from music_matching import Matcher, MatchCancelled, lyric_text
from music_tags import (SUPPORTED, TagWriter, apply_batch_edits, export_cover, export_embedded_lyrics,
                        FolderLyric, embed_lrc_file, extract_cover_bytes, lrc_skip_reason, match_lrc_folder,
                        proposed_changes, read_folder_lyric, read_track,
                        resize_image, search_lyrics, shift_lrc_timestamps)
from music_organizer import DEFAULT_TEMPLATE, apply_extracted_tags, execute_rename, plan_rename, preview_extract_tags


LABELS = {"title": "歌名", "artist": "艺人", "album": "专辑", "album_artist": "专辑艺人", "track": "曲目",
          "track_total": "曲目总数", "disc": "碟号", "disc_total": "碟片总数", "year": "年份", "genre": "流派",
          "lyricist": "作词", "composer": "作曲", "comment": "注释"}
KEEP = "保持各曲目原值"
TEMPLATES = (DEFAULT_TEMPLATE, "{track:02d} - {title}", "{artist} - {title}", "{track}. {title}")
# Arrow keys and shift-clicks arrive as a burst of selection events. One cover
# job per burst, and a late thumbnail must never replace a newer selection.
COVER_DEBOUNCE_MS = 200


class LrcConflictDialog(tk.Toplevel):
    """Resolve a page at a time. Only the existing, confirmed batch action writes audio."""
    def __init__(self, panel, conflicts):
        super().__init__(panel)
        self.transient(panel.winfo_toplevel())
        self.title("选择同名歌词")
        self.panel, self.conflicts = panel, conflicts
        self.matches = panel.folder_matches
        self.choices = {}
        self.generation = 0
        px = panel.app.px
        body = ttk.Frame(self, padding=px(10))
        body.pack(fill="both", expand=True)
        # Reserve the footer first. Neither a long path nor a large candidate set can move it.
        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x", pady=px(8, 0))
        self.cancel = ttk.Button(footer, text="取消全部", command=self.destroy)
        self.cancel.pack(side="left")
        self.accept = ttk.Button(footer, text="采用所选", style="Accent.TButton",
                                 command=lambda: self.advance(False))
        self.accept.pack(side="right")
        self.skip = ttk.Button(footer, text="跳过", command=lambda: self.advance(True))
        self.skip.pack(side="right", padx=px(6))
        self.heading = tk.StringVar(self)
        ttk.Label(body, textvariable=self.heading, width=1).pack(fill="x")
        self.audio = tk.StringVar(self)
        ttk.Entry(body, textvariable=self.audio, state="readonly", width=1).pack(fill="x", pady=px(4, 6))
        area = ttk.Frame(body)
        area.pack(fill="both", expand=True)
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=2)
        area.rowconfigure(2, weight=3)
        self.listing = tk.Listbox(area, width=1, height=2, exportselection=False,
                                  relief="flat", borderwidth=0, activestyle="none", font=("PingFang SC", 12))
        vertical = ttk.Scrollbar(area, orient="vertical", command=self.listing.yview)
        horizontal = ttk.Scrollbar(area, orient="horizontal", command=self.listing.xview)
        self.listing.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self.listing.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        self.details = scrolledtext.ScrolledText(area, width=1, height=2, wrap="char",
                                                font=("PingFang SC", 12), relief="flat")
        self.details.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=px(6, 0))
        self.listing.bind("<<ListboxSelect>>", self.preview)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.next_track()
        self.update_idletasks()
        panel.app.size_window(self, 640, 460, minimum=(400, 300))
        self.grab_set()

    def next_track(self):
        self.generation += 1
        index = len(self.choices)
        _, track, match = self.conflicts[index]
        self.heading.set(f"第 {index + 1} / {len(self.conflicts)} 首 · 选择歌词后预览，批量内嵌时才会写入")
        self.audio.set(track["path"])
        self.paths = match.candidates
        self.listing.delete(0, "end")
        for n, path in enumerate(self.paths, 1):
            shown = path.relative_to(self.panel.lyrics_root) if path.is_relative_to(self.panel.lyrics_root) else path
            self.listing.insert("end", f"{n}   {shown}")
        self.listing.xview_moveto(0)
        self.listing.yview_moveto(0)
        self.listing.focus_set()
        self.choice = None
        self.accept.configure(state="disabled")
        self.panel.put_text(self.details, "选择上方候选，查看完整路径和歌词。", readonly=True)

    def preview(self, _event=None):
        self.generation += 1
        current = self.generation
        self.choice = None
        self.accept.configure(state="disabled")
        selection = self.listing.curselection()
        if not selection:
            return
        path = self.paths[selection[0]]
        self.panel.put_text(self.details, f"{path}\n\n正在读取…", readonly=True)
        def show(match):
            if not self.winfo_exists() or current != self.generation or selection != self.listing.curselection():
                return
            self.panel.put_text(self.details, f"{path}\n\n{match.error or match.text}", readonly=True)
            if not match.error:
                self.choice = match
                self.accept.configure(state="normal")
        self.panel.background(lambda: read_folder_lyric(path), show, passive=True,
                              on_error=lambda error: show(FolderLyric(error=error)))

    def advance(self, skip):
        if not skip and (not self.choice or not self.listing.curselection()
                         or self.paths[self.listing.curselection()[0]] != self.choice.path):
            return
        _, track, _ = self.conflicts[len(self.choices)]
        self.choices[track["path"]] = FolderLyric(error="已跳过") if skip else self.choice
        if len(self.choices) < len(self.conflicts):
            self.next_track()
            return
        panel = self.panel
        self.destroy()
        panel.finish_lrc_review(self.conflicts, self.matches, self.choices)


class TagTree(ttk.Treeview):
    """Let native tables refresh only when their controller changes a row."""
    revision = 0

    def insert(self, *args, **kwargs):
        item = super().insert(*args, **kwargs)
        self.revision += 1
        return item

    def item(self, item, option=None, **kwargs):
        result = super().item(item, option, **kwargs)
        if kwargs:
            self.revision += 1
        return result

    def delete(self, *items):
        super().delete(*items)
        if items:
            self.revision += 1


class TagPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.events = queue.Queue()
        self.busy = False
        self.stop = threading.Event()
        self.rows = {}
        self.folder = tk.StringVar(value=app.vars["output"].get())
        self.music_root = None
        self.lyrics_root = None
        self.folder_matches = {}
        self.lyrics_source = tk.StringVar(value="跟随歌曲所在目录")
        self.overwrite = tk.BooleanVar(value=False)
        self.replace_lyrics = tk.BooleanVar(value=False)
        self.cover = tk.BooleanVar(value=True)
        self.auto_apply = tk.BooleanVar(value=False)
        self.only_confident = tk.BooleanVar(value=True)
        self.query = tk.StringVar()
        self.status = tk.StringVar(value="可直接拖入音频文件或一个文件夹，读取后再编辑标签和歌词。")
        self.latest_backup = ROOT / "tag-backups"
        self._build()
        self._original_editor = self.editor_snapshot()
        self.after(100, self.poll)

    def _build(self):
        px = self.app.px
        self.buttons = []
        self.editor_key = None
        self.cover_key = None
        self.cover_timer = None
        self.cover_version = 0
        self.preview_timer = None
        self.plan_version = 0
        self.plan_running = False
        self.plan_data = None
        header = self.app.heading(self, "MusicTag Studio")
        self.button(header, "选择文件", self.pick_files).pack(side="right")
        self.button(header, "选择文件夹", self.pick_folder).pack(side="right", padx=px(6))
        ttk.Button(header, text="打开所在文件夹", command=self.reveal_selected).pack(side="right")
        row = ttk.Frame(self)
        row.pack(fill="x", pady=px(0, 6))
        ttk.Entry(row, textvariable=self.folder).pack(side="left", fill="x", expand=True, padx=px(0, 6))
        self.button(row, "读取文件夹", self.scan_folder).pack(side="left")
        self.stop_button = ttk.Button(row, text="停止", command=self.stop.set, width=5, state="disabled")
        self.stop_button.pack(side="right", padx=px(6, 0))
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.tree = TagTree(frame, style="Tags.Treeview", columns=("file", "title", "artist", "metadata", "lyrics", "state"), show="headings", selectmode="extended", height=2)
        for key, text, width in (("file", "文件", 205), ("title", "歌名", 170), ("artist", "艺人", 105),
                                 ("metadata", "标签匹配", 100), ("lyrics", "歌词匹配", 105), ("state", "结果", 150)):
            self.tree.heading(key, text=text, anchor="w")
            self.tree.column(key, width=px(width), minwidth=px(55))
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.tag_configure("odd", background="#ffffff")
        self.tree.tag_configure("even", background="#fafafa")
        self.tree.tag_configure("ok", foreground="#248a3d")
        self.tree.tag_configure("review", foreground="#a65c00")
        self.tree.tag_configure("error", foreground="#d70015")
        self.tree.bind("<<TreeviewSelect>>", self.preview)
        self.tree.bind("<Double-1>", self.choose_candidates)
        self.track_menu = bind_context_menu(self.tree, [
            ("打开所在文件夹（定位文件）", self.reveal_selected),
            ("试听此曲目", self.play_selected),
            ("自动匹配所选标签与歌词", self.match_selected),
            ("批量内嵌同名 LRC", self.embed_selected_lrc),
            ("发送到「本地转码」", lambda: self.app.convert_local_files(self.selected_paths())), None,
            ("复制完整文件路径", lambda: self.app.copy_lines(self.selected_paths())),
            ("复制所在文件夹路径", lambda: self.app.copy_folders(self.selected_paths())),
            ("从当前列表移除（不删文件）", self.remove_selected)])
        self.notebook = ttk.Notebook(self, style="Studio.TNotebook")
        self.notebook.pack(fill="both", expand=True, pady=px(6, 3))
        self.tabs = {}
        for name, build in (("标签编辑", self.build_editor), ("封面管理", self.build_cover),
                            ("歌词编辑", self.build_lyrics), ("重命名与提取", self.build_organizer)):
            tab = ttk.Frame(self.notebook, padding=px(8, 5))
            self.notebook.add(tab, text=name)
            self.tabs[name] = tab
            build(tab)
        self.notebook.bind("<<NotebookTabChanged>>", self.tab_changed)
        ttk.Label(self, textvariable=self.status, width=1, style="Muted.TLabel").pack(fill="x")

    def button(self, parent, text, command, accent=False):
        widget = ttk.Button(parent, text=text, command=command, style="Accent.TButton" if accent else "TButton")
        self.buttons.append(widget)
        return widget

    def build_editor(self, tab):
        px = self.app.px
        self.selection_note = tk.StringVar(value="选择曲目以编辑标签")
        note = ttk.Frame(tab)
        note.pack(fill="x")
        ttk.Label(note, textvariable=self.selection_note, style="Muted.TLabel").pack(side="left")
        grid = ttk.Frame(tab)
        grid.pack(fill="x")
        self.field_vars = {}
        for col in range(0, 8, 2):
            grid.columnconfigure(col, minsize=px(64), uniform="tag_label")
            grid.columnconfigure(col + 1, weight=1, uniform="tag_entry")
        for index, (key, label) in enumerate(LABELS.items()):
            row, col = divmod(index, 4)
            col *= 2
            var = self.field_vars[key] = tk.StringVar()
            ttk.Label(grid, text=label).grid(row=row, column=col, sticky="w", padx=px(0, 6))
            entry = ttk.Entry(grid, textvariable=var, width=6)
            entry.grid(row=row, column=col + 1, sticky="ew", padx=px(0, 6), pady=px(2),
                       columnspan=7 if key == "comment" else 1)
            entry.bind("<FocusIn>", lambda e, v=var: v.set("") if v.get() == KEEP and len(self.selected()) > 1 else None)
            entry.bind("<FocusOut>", lambda e, v=var: v.set(KEEP) if not v.get() and len(self.selected()) > 1 else None)
        actions = ttk.Frame(tab)
        actions.pack(fill="x", pady=px(4, 0))
        for label, cmd in (("保存标签", self.save_fields), ("自动匹配", self.match_selected),
                           ("候选与预览", self.choose_candidates), ("写入匹配", self.write_selected),
                           ("匹配选项", self.match_options), ("恢复备份", self.restore_backup)):
            self.button(actions, label, cmd, accent=label == "保存标签").pack(side="left", padx=px(0, 6))
        self.clear_vars = {key: tk.BooleanVar() for key in LABELS}
        clear_button = ttk.Menubutton(note, text="清空字段")
        menu = tk.Menu(clear_button, tearoff=False)
        for key, var in self.clear_vars.items():
            menu.add_checkbutton(label=LABELS[key], variable=var)
        clear_button.configure(menu=menu)
        clear_button.pack(side="right")

    def build_cover(self, tab):
        px = self.app.px
        surface = tk.Frame(tab, width=px(152), height=px(152), bg="#f5f5f7")
        surface.pack(side="left", padx=px(0, 16))
        surface.pack_propagate(False)
        self.cover_view = tk.Label(surface, text="暂无封面", bg="#f5f5f7", fg="#86868b")
        self.cover_view.pack(fill="both", expand=True)
        tools = ttk.Frame(tab)
        tools.pack(side="left", fill="x", expand=True)
        self.cover_info = tk.StringVar()
        ttk.Label(tools, textvariable=self.cover_info, style="Muted.TLabel").pack(anchor="w")
        self.cover_query = tk.StringVar()
        search = ttk.Frame(tools)
        search.pack(fill="x", pady=px(6, 0))
        ttk.Label(search, text="检索词").pack(side="left", padx=px(0, 6))
        ttk.Entry(search, textvariable=self.cover_query, width=10).pack(side="left", fill="x", expand=True)
        self.limit_cover = tk.BooleanVar()
        ttk.Checkbutton(tools, text="限制尺寸 ≤ 1000px（车机兼容）", variable=self.limit_cover).pack(anchor="w", pady=px(6))
        bar = ttk.Frame(tools)
        bar.pack(anchor="w")
        for label, cmd in (("搜索 Apple Music 封面", self.search_cover), ("本地图片替换", self.import_cover),
                           ("导出封面", self.save_cover)):
            self.button(bar, label, cmd).pack(side="left", padx=px(0, 6))

    def build_lyrics(self, tab):
        px = self.app.px
        source = ttk.Frame(tab)
        source.pack(fill="x", pady=px(0, 4))
        ttk.Label(source, text="歌词来源").pack(side="left")
        ttk.Entry(source, textvariable=self.lyrics_source, state="readonly", width=1).pack(side="left", fill="x", expand=True, padx=px(6))
        self.button(source, "选择歌词文件夹…", self.pick_lyrics_folder).pack(side="left")
        self.button(source, "重新匹配", self.match_folder).pack(side="left", padx=px(6))
        self.button(source, "恢复同目录", self.reset_lyrics_folder).pack(side="left")
        panes = ttk.Frame(tab)
        panes.pack(fill="both", expand=True)
        for col, label in enumerate(("内嵌歌词 · 编辑稿", "匹配的 LRC")):
            panes.columnconfigure(col, weight=1, uniform="lyrics")
            gap = px(0, 3) if col == 0 else px(3, 0)
            head = ttk.Frame(panes)
            head.grid(row=0, column=col, sticky="ew", padx=gap)
            if col:
                self.conflict_button = self.button(head, "处理同名冲突…", self.resolve_lrc_conflicts)
            ttk.Label(head, text=label, style="Muted.TLabel", width=1).pack(fill="x", expand=True, side="left")
            box = scrolledtext.ScrolledText(panes, width=10, height=3, wrap="word", font=("PingFang SC", 10),
                                            relief="flat", bg="#f5f5f7", padx=px(6), pady=px(3), undo=True)
            box.grid(row=1, column=col, sticky="nsew", padx=gap)
            if col == 0:
                self.lyrics_box = box
            else:
                self.sidecar_box = box
                box.configure(state="disabled")
        panes.rowconfigure(1, weight=1)
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=px(4, 0))
        for label, cmd in (("加载匹配 LRC", self.load_lrc), ("在线搜索歌词", self.find_lyrics),
                           ("保存到内嵌标签", self.save_lyrics), ("导出内嵌为 .lrc", self.export_lrc)):
            self.button(bar, label, cmd, accent=cmd == self.save_lyrics).pack(side="left", padx=px(0, 6))
        shift = ttk.Frame(tab)
        shift.pack(fill="x", pady=px(6, 0))
        ttk.Label(shift, text="时间偏移").pack(side="left", padx=px(0, 6))
        for ms in (-500, 500):
            self.button(shift, f"{ms:+} ms", lambda d=ms: self.shift_lyrics(d)).pack(side="left", padx=px(0, 6))
        self.delta = tk.StringVar(value="0")
        ttk.Entry(shift, width=7, textvariable=self.delta).pack(side="left")
        ttk.Label(shift, text="ms").pack(side="left", padx=px(6))
        self.button(shift, "应用到预览", self.shift_lyrics).pack(side="left")
        self.button(shift, "批量内嵌同名 LRC", self.embed_selected_lrc).pack(side="right")

    def build_organizer(self, tab):
        px = self.app.px
        self.org_mode = tk.StringVar(value="标签 → 路径")
        self.template = tk.StringVar(value=DEFAULT_TEMPLATE)
        self.org_base = tk.StringVar(value=self.folder.get())
        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        bar.columnconfigure(1, weight=1)
        ttk.Combobox(bar, textvariable=self.org_mode, values=("标签 → 路径", "路径 → 标签"),
                     width=10, state="readonly").grid(row=0, column=0)
        ttk.Combobox(bar, textvariable=self.template, values=TEMPLATES, width=12).grid(row=0, column=1, sticky="ew", padx=px(6))
        self.button(bar, "预览改动", self.queue_plan).grid(row=0, column=2)
        self.button(bar, "确认执行", self.apply_plan, accent=True).grid(row=0, column=3, padx=px(6, 0))
        ttk.Label(bar, text="目标根目录").grid(row=1, column=0, sticky="w")
        ttk.Entry(bar, width=10, textvariable=self.org_base).grid(row=1, column=1, columnspan=2, sticky="ew", padx=px(6, 0), pady=px(6))
        def pick():
            value = filedialog.askdirectory(parent=self, title="选择整理后的根目录")
            if value:
                self.org_base.set(value)
        self.button(bar, "浏览…", pick).grid(row=1, column=3, sticky="ew", padx=px(6, 0))
        table = ttk.Frame(tab)
        table.pack(fill="both", expand=True)
        self.plan_table = TagTree(table, columns=("source", "target", "result"), show="headings", height=2)
        for key, label, width in (("source", "原路径", 245), ("target", "目标路径 / 提取字段", 330), ("result", "状态", 115)):
            self.plan_table.heading(key, text=label, anchor="w")
            self.plan_table.column(key, width=px(width), minwidth=px(45))
        sy = ttk.Scrollbar(table, command=self.plan_table.yview)
        sy.pack(side="right", fill="y")
        sx = ttk.Scrollbar(table, command=self.plan_table.xview, orient="horizontal")
        sx.pack(side="bottom", fill="x")
        self.plan_table.configure(xscrollcommand=sx.set, yscrollcommand=sy.set)
        self.plan_table.pack(fill="both", expand=True)
        self.plan_table.bind("<Double-1>", self.plan_detail)
        for var in (self.org_mode, self.template, self.org_base):
            var.trace_add("write", self.queue_plan)

    def set_busy(self, value):
        self.busy = value
        self.app.tagging_busy = value
        for button in self.buttons:
            button.configure(state="disabled" if value else "normal")
        self.stop_button.configure(state="normal" if value else "disabled")
        self.app.set_controls(not value and not self.app.busy)

    def available(self):
        if self.busy or self.app.activity_busy():
            self.status.set("请等待正在进行的下载、转码或标签任务完成。")
            return False
        return True

    def pick_folder(self):
        folder = filedialog.askdirectory(title="选择待匹配标签和歌词的文件夹")
        if folder:
            self.folder.set(folder)
            self.org_base.set(folder)
            self.scan_folder()

    def pick_files(self):
        paths = filedialog.askopenfilenames(title="选择待匹配音频",
                                            filetypes=[("音乐文件", tuple("*" + ext for ext in sorted(SUPPORTED)))])
        if paths:
            self.load_paths(paths)

    def load_drop(self, paths, folder):
        if not self.available():
            return
        if (self.editor_snapshot() != self._original_editor
                or any(var.get() for var in self.clear_vars.values())):
            if not messagebox.askyesno("切换文件", "当前标签或歌词有未保存的改动。放弃改动并读取拖入的文件？", parent=self):
                return
        if folder:
            self.folder.set(str(paths[0]))
            self.org_base.set(str(paths[0]))
            self.scan_folder()
        else:
            self.load_paths(paths)

    def scan_folder(self):
        folder = Path(self.folder.get().strip())
        if not folder.is_dir():
            messagebox.showerror("标签与歌词", "文件夹不存在", parent=self.app.root)
            return
        self.load_paths(None, folder=folder)

    def load_recent(self):
        report = self.app.last_report
        if not report:
            self.status.set("暂无本次任务结果，请先选择文件。")
            return
        paths = [r["output"] for r in report.get("results", []) if r.get("output") and r["status"] in ("完成", "已验证并跳过")]
        if not paths:
            self.status.set("本次任务没有可匹配的成品。")
            return
        self.load_paths(paths, auto_match=True)

    def load_paths(self, paths, folder=None, auto_match=False):
        if not self.available():
            return
        self.stop.clear()
        self.set_busy(True)
        self.status.set("正在读取音频标签与文件校验信息…")
        def worker():
            loaded, errors = [], []
            try:
                items = paths
                if folder is not None:
                    items = []
                    for current, directories, files in os.walk(folder, followlinks=False):
                        if self.stop.is_set():
                            break
                        directories[:] = [d for d in directories if not d.startswith(".") and d not in ("backups", "tag-backups", "portable-build", "_vendor") and not (Path(current) / d).is_symlink()]
                        items.extend(Path(current) / name for name in files
                                     if not name.startswith(".") and Path(name).suffix.lower() in SUPPORTED
                                     and not (Path(current) / name).is_symlink())
                for path in sorted({Path(p).absolute() for p in items if Path(p).suffix.lower() in SUPPORTED}):
                    if self.stop.is_set():
                        break
                    try:
                        loaded.append(read_track(path))
                    except Exception as exc:
                        errors.append(f"{Path(path).name}: {exc}")
                self.events.put(("loaded", (loaded, errors, auto_match, folder)))
            except Exception as exc:
                self.events.put(("fatal", str(exc)))
        self.app.start_ui_worker(worker)

    def selected(self):
        return [row for row in self.tree.selection() if row in self.rows]

    def selected_paths(self):
        return [self.rows[row]["track"]["path"] for row in focused_selection(self.tree)]

    def reveal_selected(self):
        paths = self.selected_paths()
        if paths:
            self.app.reveal_in_explorer(paths[0])
        else:
            self.status.set("请先选择要定位的曲目。")

    def play_selected(self):
        rows = focused_selection(self.tree)
        if rows:
            self.app.library.play_track(self.rows[rows[0]]["track"])

    def remove_selected(self):
        if self.available():
            for row in self.selected():
                self.tree.delete(row)
                del self.rows[row]
            self.preview()
            self.status.set(f"当前列表有 {len(self.rows)} 首曲目。")

    def match_custom(self):
        selected = self.selected()
        if selected and self.query.get().strip():
            self.match_selected(rows=selected[:1], query=self.query.get().strip())

    def match_selected(self, rows=None, query=""):
        if not self.available():
            return
        rows = rows or self.selected()
        if not rows:
            self.status.set("请先选择要匹配的曲目，可 Ctrl / Shift 多选。")
            return
        self.stop.clear()
        self.set_busy(True)
        auto_apply = self.auto_apply.get()
        country = self.app.catalog_country.get()
        replace = self.replace_lyrics.get()
        self.status.set(f"正在匹配 {len(rows)} 个文件；仅发送歌名、艺人、专辑和时长，不上传音频。")
        def worker():
            matcher = Matcher(country, self.stop)
            try:
                for index, row in enumerate(rows, 1):
                    if self.stop.is_set():
                        break
                    local = dict(self.rows[row]["track"])
                    if replace:
                        local["lyrics"] = local["sidecar_lyrics"] = ""
                    match = matcher.match(local, query)
                    self.events.put(("matched", (row, match, index, len(rows))))
                self.events.put(("match_done", auto_apply and not self.stop.is_set()))
            except MatchCancelled:
                self.events.put(("match_done", False))
            except Exception as exc:
                self.events.put(("fatal", str(exc)))
        self.app.start_ui_worker(worker)

    def refresh_row(self, row, state=""):
        entry = self.rows[row]
        track, match = entry["track"], entry.get("match") or {}
        meta, lyric = match.get("metadata"), match.get("lyric")
        def score(candidate):
            if not candidate:
                return "无匹配"
            return ("确认 " if candidate.get("accepted") else "") + f"{candidate.get('score', 0):.0%}"
        _, kind = lyric_text(lyric)
        saved = entry.get("state") in ("完成", "无变化")
        tag = "ok" if saved or (meta and meta.get("ready")) or (lyric and lyric.get("ready")) else "review"
        metadata_text = "已保存" if saved else (score(meta) if entry.get("match") else "待检索")
        lyrics_text = kind + (" " + score(lyric) if lyric else "")
        if saved or not entry.get("match"):
            from music_matching import is_synced
            if track.get("lyrics") or track.get("has_lyrics"):
                lyrics_text = "已嵌同步歌词" if is_synced(track.get("lyrics")) else "已内嵌"
            elif self.lyrics_root:
                lyrics_text = self.folder_match(track).error or "已匹配 LRC"
            elif track.get("sidecar_lyrics"):
                lyrics_text = "仅外部 LRC"
            else:
                lyrics_text = "暂无歌词" if saved else "待检索"
        stripe = ("odd", "even")[self.tree.index(row) % 2]
        self.tree.item(row, values=(Path(track["path"]).name, track["title"], track["artist"], metadata_text, lyrics_text, state or entry.get("state", "待匹配")), tags=(stripe, "error" if state.startswith("失败") else tag))

    def editor_snapshot(self):
        return tuple(var.get() for var in self.field_vars.values()), self.lyrics_box.get("1.0", "end-1c")

    def preview(self, _event=None):
        selected = self.selected()
        tracks = [self.rows[row]["track"] for row in selected]
        key = tuple((row, id(track)) for row, track in zip(selected, tracks))
        if key == self.editor_key:
            return
        self.editor_key = key
        single = len(tracks) == 1
        primary = tracks[0] if tracks else {}
        self.selection_note.set("编辑所选曲目" if single else f"已选 {len(tracks)} 首 · 空白字段保留各曲目原值")
        for field, var in self.field_vars.items():
            var.set(primary.get("tag_title" if field == "title" else field, "") if single else KEEP if tracks else "")
            self.clear_vars[field].set(False)
        self.put_text(self.lyrics_box, primary.get("lyrics", "") if single else "")
        self._original_editor = self.editor_snapshot()
        self.preview_lrc()
        self.cover_key = None
        self.cover_query.set(" ".join(filter(None, (primary.get("album") or primary.get("title"), primary.get("artist")))))
        self.queue_plan()
        self.tab_changed()

    @staticmethod
    def put_text(box, text, readonly=False):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.edit_reset()
        if readonly:
            box.configure(state="disabled")

    def selected_tracks(self, *, single=False):
        tracks = [self.rows[row]["track"] for row in self.selected()]
        if not tracks or single and len(tracks) != 1:
            self.status.set("请选择一首曲目。" if single else "请先选择曲目。")
            return []
        return tracks

    def tab_changed(self, _event=None):
        current = self.notebook.select()
        if current == str(self.tabs["封面管理"]):
            self.show_cover()
        elif current == str(self.tabs["重命名与提取"]):
            self.queue_plan()

    def background(self, work, done, *, passive=False, on_error=None):
        if self.app.closing:
            return
        if not passive:
            if not self.available():
                return
            self.stop.clear()
            self.set_busy(True)
        def worker():
            try:
                value = work()
            except Exception as exc:
                self.events.put(("callback", (passive, on_error or self.status.set, str(exc))))
            else:
                self.events.put(("callback", (passive, done, value)))
        self.app.start_ui_worker(worker)

    def edit_rows(self, operation, rows=None, *, skipped=0):
        if not self.available():
            return
        rows = [(r, self.rows[r]["track"]) for r in (self.selected() if rows is None else rows)]
        if not rows:
            return
        settings = self.app.read_settings()
        self.status.set("正在备份、写入并校验音频…")
        def work():
            writer = TagWriter(settings)
            count = errors = 0
            for index, (row, track) in enumerate(rows, 1):
                if self.stop.is_set():
                    break
                try:
                    result = operation(track, writer)
                    updated = read_track(track["path"])
                    self.events.put(("written", (row, result, updated, index, len(rows))))
                    count += 1
                except Exception as exc:
                    self.events.put(("write_error", (row, str(exc))))
                    errors += 1
            summary = f"完成 {count} 首，跳过 {skipped} 首，失败 {errors} 首。"
            remaining = len(rows) - count - errors
            return summary + (f"已停止，剩余 {remaining} 首未处理。" if remaining else "")
        self.background(work, self.status.set)

    def save_fields(self):
        tracks = self.selected_tracks()
        if not tracks:
            return
        single = len(tracks) == 1
        edits = {}
        for key, var in self.field_vars.items():
            original = tracks[0]["tag_title" if key == "title" else key] if single else KEEP
            if var.get().strip() and var.get() != original:
                edits[key] = var.get()
        clear = {key for key, var in self.clear_vars.items() if var.get()}
        if clear and not messagebox.askyesno("清空字段", "清空所选曲目的" + "、".join(LABELS[k] for k in clear) + "？", parent=self):
            return
        if not edits and not clear:
            self.status.set("没有待保存的字段改动。")
            return
        self.edit_rows(lambda track, w: apply_batch_edits([track], edits, clear_fields=clear, writer=w)[0])

    def restore_backup(self):
        tracks = self.selected_tracks(single=True)
        if not tracks:
            return
        location = self.rows[self.selected()[0]].get("backup", self.latest_backup)
        name = filedialog.askopenfilename(parent=self, title="选择这首曲目的备份清单", initialdir=location,
                                          filetypes=[("标签备份", "manifest.json")])
        if name and messagebox.askyesno("恢复备份", "恢复所选版本的标签、封面及其关联文件？", parent=self):
            self.edit_rows(lambda track, w: w.restore(track["path"], name))

    def match_options(self):
        if getattr(self, "native", None):
            return self.native.match_options()
        window = tk.Toplevel(self)
        window.title("匹配选项")
        window.transient(self.app.root)
        box = ttk.Frame(window, padding=self.app.px(12))
        box.pack(fill="both", expand=True)
        for label, var in (("更新已有标签", self.overwrite), ("替换已有歌词／LRC", self.replace_lyrics),
                           ("补全封面", self.cover), ("仅写入高置信度或确认项", self.only_confident),
                           ("匹配后自动补全", self.auto_apply)):
            ttk.Checkbutton(box, text=label, variable=var).pack(anchor="w")
        ttk.Entry(box, textvariable=self.query).pack(fill="x")
        def custom():
            window.destroy()
            self.match_custom()
        ttk.Button(box, text="按检索词匹配当前项", command=custom).pack(fill="x")
        ttk.Button(box, text="打开标签备份", command=lambda: self.app.open_folder(self.latest_backup)).pack(fill="x")
        window.grab_set()

    def match_details(self, entry):
        track, match = entry["track"], entry.get("match") or {}
        text = [track["path"], f"时长 {track['duration']:.2f} 秒 · {'已有封面' if track['cover'] else '无封面'}"]
        text.append(f"现有：{track['title']} / {track['artist']} / {track['album']} · 专辑艺人：{track['albumartist'] or '空'} · 流派：{track['genre'] or '空'}")
        fields, lyrics, kind = proposed_changes(track, match, self.overwrite.get(), self.replace_lyrics.get(), self.only_confident.get())
        labels = dict(title="歌名", artist="艺人", album="专辑", albumartist="专辑艺人", date="日期", genre="流派", tracknumber="音轨", discnumber="碟片")
        text.extend(f"{labels[key]}: {track.get(key, '') or '空'} → {value}" for key, value in fields.items())
        meta, lyric = match.get("metadata"), match.get("lyric")
        if meta:
            text.append(f"标签候选：{meta['title']} / {meta['artist']} / {meta['album']} · {meta['score']:.0%} · {meta.get('review_reason', '')}")
        if lyric:
            text.append(f"歌词来源：{lyric['provider']} · {kind} · {len(lyrics.splitlines())} 行 · {'可写入' if lyric.get('ready') or lyric.get('accepted') else '需确认候选'}")
        text.extend(match.get("errors", []))
        if entry.get("detail"):
            text.append(entry["detail"])
        return "\n".join(text)

    def choose_candidates(self, _event=None):
        px = self.app.px
        selected = self.selected()
        if not selected or self.busy:
            return
        row = selected[0]
        match = self.rows[row].get("match")
        if not match:
            detail = self.rows[row].get("detail")
            if detail:
                messagebox.showinfo("曲目详情", detail, parent=self)
            else:
                self.status.set("请先自动匹配该曲目。")
            return
        if getattr(self, "native", None):
            return self.native.candidates(row, match)
        window = tk.Toplevel(self)
        window.title("确认标签／歌词候选")
        self.app.size_window(window, 900, 550)
        window.transient(self.app.root)
        window.grab_set()
        details = scrolledtext.ScrolledText(window, height=4, wrap="word", font=("PingFang SC", 10))
        details.pack(fill="x", padx=px(12))
        self.put_text(details, self.match_details(self.rows[row]), readonly=True)
        for title, key, selected_key in (("标签候选", "metadata_candidates", "metadata"), ("歌词候选", "lyrics_candidates", "lyric")):
            frame = ttk.LabelFrame(window, text=title, padding=px(10))
            frame.pack(fill="both", expand=True, padx=px(12), pady=px(8))
            listing = tk.Listbox(frame, height=6, font=("PingFang SC", 10), exportselection=False)
            listing.pack(fill="both", expand=True)
            values = match.get(key, [])
            for item in values:
                listing.insert("end", f"{item['score']:.0%} | {item.get('provider', '')} | {item['title']} | {item['artist']} | {item.get('album', '')} | {item.get('duration', 0):.1f}s")
            def accept(items=values, box=listing, chosen=selected_key):
                if box.curselection():
                    candidate = dict(items[box.curselection()[0]])
                    candidate["accepted"] = True
                    match[chosen] = candidate
                    self.refresh_row(row, "已确认候选，待写入")
                    self.put_text(details, self.match_details(self.rows[row]), readonly=True)
                    self.preview()
            ttk.Button(frame, text="采用所选候选（尚不写文件）", command=accept).pack(anchor="e", pady=px(7, 0))

    def write_selected(self):
        if not self.available():
            return
        selected = [row for row in self.selected() if self.rows[row].get("match")]
        if not selected:
            self.status.set("请先自动匹配并选择曲目。")
            return
        options = self.overwrite.get(), self.replace_lyrics.get(), self.only_confident.get()
        cover_enabled = self.cover.get()
        matches = {self.rows[row]["track"]["path"]: self.rows[row]["match"] for row in selected}
        def apply(track, writer):
            match = matches[track["path"]]
            fields, text, kind = proposed_changes(track, match, *options)
            metadata = match.get("metadata")
            cover = None
            if cover_enabled and not track["cover"] and metadata and (metadata.get("ready") or metadata.get("accepted")):
                try:
                    cover = artwork_png(metadata, writer.settings.ffmpeg, size=600)
                except (OSError, ValueError, RuntimeError):
                    pass
            providers = [{key: candidate.get(key) for key in ("provider", "id", "score")}
                         for candidate in (metadata, match.get("lyric")) if candidate]
            return writer.write(track, fields, text, kind, cover, replace_lyrics=options[1], providers=providers)
        self.edit_rows(apply, rows=selected)

    def poll(self):
        try:
            for _ in range(250):
                if not self.winfo_exists():
                    return
                try:
                    event = self.events.get_nowait()
                except queue.Empty:
                    break
                try:
                    self.process_event(*event)
                except Exception as exc:
                    if not self.app.closing and self.winfo_exists():
                        self.status.set(f"标签事件处理失败：{exc}")
                        self.app.append_log(f"标签事件处理失败：{exc}")
            # A failed service shutdown can leave the same window open for retry.
            if self.winfo_exists():
                self.after(100, self.poll)
        except tk.TclError:
            # The window may have been destroyed inside a modal callback.
            return

    def process_event(self, kind, value):
        if self.app.closing:
            # finish_close waits for the active job. A thumbnail (passive)
            # finishing first must not release it or start new work.
            if kind in ("loaded", "match_done", "fatal") or (kind == "callback" and not value[0]):
                self.set_busy(False)
            return
        if kind == "callback":
            passive, callback, data = value
            if not passive:
                self.set_busy(False)
            if not self.app.closing:
                callback(data)
        elif kind == "loaded":
            tracks, errors, auto_match, self.music_root = value
            try:
                self.folder_matches = {}
                self.tree.delete(*self.tree.get_children())
                self.rows.clear()
                for track in tracks:
                    row = self.tree.insert("", "end")
                    self.rows[row] = {"track": track, "match": None}
                    self.refresh_row(row)
                self.tree.selection_set(self.tree.get_children())
                self.preview()
            finally:
                self.set_busy(False)
            self.status.set(f"已读取 {len(tracks)} 个文件" + (f"，失败 {len(errors)}：{errors[0]}" if errors else "。已选中全部，可开始自动匹配。"))
            if auto_match and tracks and not self.stop.is_set():
                self.match_selected()
            elif self.lyrics_root and tracks and not self.stop.is_set():
                self.match_folder()
        elif kind == "matched":
            row, match, index, total = value
            self.rows[row]["match"] = match
            self.refresh_row(row, "预览就绪" if match.get("metadata") or match.get("lyric") else "无匹配／检索失败")
            self.status.set(f"匹配 {index}/{total}：{Path(self.rows[row]['track']['path']).name}")
            self.preview()
        elif kind == "match_done":
            self.set_busy(False)
            self.status.set("匹配已停止。" if self.stop.is_set() else "匹配完成。可查看候选与变更预览，再写入结果。")
            if value and not self.app.closing:
                self.write_selected()
        elif kind == "written":
            row, result, updated, index, total = value
            self.latest_backup = Path(result["backup"]).parent
            self.rows[row].update(track=updated, match=None, state=result["status"], backup=result["backup"], detail="标签备份：" + result["backup"])
            self.refresh_row(row, result["status"] + " · 音频不变")
            self.status.set(f"写入 {index}/{total} · {Path(updated['path']).name} · {result['status']}")
            self.preview()
        elif kind == "write_error":
            row, error = value
            self.rows[row]["detail"] = error
            self.refresh_row(row, "失败：" + error)
            self.preview()
        elif kind == "fatal":
            self.set_busy(False)
            self.status.set("任务未完成：" + value)

    def show_cover(self):
        """Coalesce selection changes; an in-flight thumbnail must not win a race."""
        if self.cover_timer is not None:
            self.after_cancel(self.cover_timer)
        self.cover_timer = self.after(COVER_DEBOUNCE_MS, self.load_cover)

    def load_cover(self):
        self.cover_timer = None
        tracks = [self.rows[row]["track"] for row in self.selected()]
        key = self.editor_key
        if self.cover_key == key:
            return
        self.cover_key = key
        self.cover_version += 1
        version = self.cover_version
        self.cover_image = None
        self.native_cover_png = None
        self.cover_view.configure(text="暂无封面", image="")
        self.cover_info.set("")
        if not tracks:
            return
        track = tracks[0]
        prefix = f"首曲封面 · 已选 {len(tracks)} 首\n" if len(tracks) > 1 else ""
        if not track["has_cover"]:
            self.cover_info.set(prefix + "没有内嵌封面")
            return
        self.cover_info.set(prefix + f"{track['cover_width']} × {track['cover_height']} px · "
                            f"{track['cover_mime']} · {track['cover_size_bytes'] / 1024:.1f} KiB")
        ffmpeg = self.app.read_settings().ffmpeg
        fallback_edge = None if getattr(self, "native", None) else self.app.px(144)
        def thumbnail():
            data, _ = extract_cover_bytes(track["path"])
            png = resize_image(data, max(RETINA_COVER_EDGE, fallback_edge or 0), ffmpeg, thumbnail=True)
            return png, fallback_preview(png, fallback_edge, ffmpeg)
        def show(result):
            if self.cover_version == version and self.editor_key == key:
                self.native_cover_png, fallback = result
                if fallback and not getattr(self, "native", None):
                    self.cover_image = tk.PhotoImage(master=self, data=fallback)
                    self.cover_view.configure(text="", image=self.cover_image)
        def failed(error):
            if self.cover_version == version and self.editor_key == key:
                self.cover_view.configure(text="预览不可用")
                self.status.set(error)
        self.background(thumbnail, show, passive=True, on_error=failed)

    def apply_cover(self, data):
        # Scale once even when embedding the same art into a whole album.
        bound = 1000 if self.limit_cover.get() else None
        prepared = None
        def apply(track, writer):
            nonlocal prepared
            if prepared is None:
                raw = data.read_bytes() if isinstance(data, Path) else data
                prepared = resize_image(raw, bound, writer.settings.ffmpeg)
            return writer.write(track, {}, cover=prepared)
        self.edit_rows(apply)

    def import_cover(self):
        if self.selected_tracks():
            name = filedialog.askopenfilename(parent=self, title="选择新封面", filetypes=[("JPEG / PNG", "*.jpg *.jpeg *.png")])
            if name:
                self.apply_cover(Path(name))

    def save_cover(self):
        tracks = self.selected_tracks(single=True)
        if not tracks:
            return
        track = tracks[0]
        if not track["has_cover"]:
            self.status.set("该曲目没有封面。")
            return
        ext = ".png" if track["cover_mime"] == "image/png" else ".jpg"
        name = filedialog.asksaveasfilename(parent=self, initialfile="cover" + ext, defaultextension=ext,
                                            filetypes=[(track["cover_mime"], "*" + ext)])
        if name:
            if Path(name).suffix.lower() not in ((".jpg", ".jpeg") if ext == ".jpg" else (".png",)):
                self.status.set("请选择与原封面格式相符的扩展名。")
                return
            self.background(lambda: export_cover(track["path"], name), lambda p: self.status.set("已导出：" + str(p)))

    def search_cover(self):
        tracks = self.selected_tracks()
        if not tracks:
            return
        track = tracks[0]
        query = self.cover_query.get().strip() or track["title"]
        country, key = self.app.catalog_country.get(), self.editor_key
        self.status.set("正在搜索 Apple Music 封面…")
        def search():
            items = lookup(query, country=country)["items"]
            return [item for item in items if item.get("artworkUrl100") or item.get("artwork")]
        self.background(search, lambda items: self.pick_online(items, key, covers=True))

    def find_lyrics(self):
        tracks = self.selected_tracks(single=True)
        if tracks:
            track, key = tracks[0], self.editor_key
            country = self.app.catalog_country.get()
            self.status.set("优先查询 Apple Music，缺少完整歌词时尝试 QQ 音乐和 LRCLIB…")
            self.background(lambda: search_lyrics(track, matcher=Matcher(country, self.stop)),
                            lambda items: self.pick_online(items, key, covers=False))

    def pick_online(self, items, selection, *, covers):
        if self.editor_key != selection:
            self.status.set("曲目选择已改变，请重新搜索。")
            return
        if not items:
            self.status.set("没有找到候选。" if covers else "未找到完整歌词，请核对曲名、艺人或时长。")
            return
        if getattr(self, "native", None):
            return self.native.online(items, selection, covers=covers)
        px = self.app.px
        window = tk.Toplevel(self)
        window.title("Apple Music 封面" if covers else "在线歌词")
        self.app.size_window(window, 720, 440)
        window.transient(self.app.root)
        window.grab_set()
        bar = ttk.Frame(window, padding=px(8))
        bar.pack(side="bottom", fill="x")
        note = tk.StringVar()
        ttk.Label(bar, textvariable=note, width=1).pack(side="left", fill="x", expand=True)
        body = ttk.Frame(window, padding=px(8))
        body.pack(fill="both", expand=True)
        listing = tk.Listbox(body, width=28, exportselection=False, font=("PingFang SC", 10))
        listing.pack(side="left", fill="both", expand=True)
        for item in items:
            title = (item.get("collectionName") or item.get("trackName")) if covers else item["title"]
            artist = item.get("artistName") if covers else item["artist"]
            prefix = "" if covers else f"{item['provider']} · {item['duration']:.0f} 秒 · "
            listing.insert("end", f"{prefix}{title}  /  {item.get('source_artist', artist)}")
        preview = tk.Label(body, bg="#f5f5f7") if covers else scrolledtext.ScrolledText(body, width=24, wrap="word")
        preview.pack(side="right", fill="both", expand=True, padx=px(6, 0))
        chosen = {}
        def accept():
            if self.editor_key == selection and "data" in chosen:
                window.destroy()
                if covers:
                    self.apply_cover(chosen["data"])
                else:
                    self.put_text(self.lyrics_box, chosen["data"])
                    self.status.set("歌词已载入编辑稿。")
        apply = ttk.Button(bar, text="应用到所选曲目" if covers else "载入编辑稿", command=accept, state="disabled")
        apply.pack(side="right")
        ffmpeg, edge = self.app.read_settings().ffmpeg, px(200)
        def change(_event=None):
            if not listing.curselection():
                return
            index = listing.curselection()[0]
            item = items[index]
            chosen.clear()
            apply.configure(state="disabled")
            if not covers:
                text, kind = lyric_text(item)
                self.put_text(preview, text, readonly=True)
                note.set(f"{item['provider']} · {kind} · {item.get('duration', 0):.0f} 秒")
                if text:
                    chosen["data"] = text
                    apply.configure(state="normal")
                return
            preview.configure(image="")
            note.set("正在获取高清封面…")
            def fetch():
                data = fetch_artwork(item, 1200)
                if not data:
                    raise ValueError("该候选没有可用封面")
                return data, resize_image(data, edge, ffmpeg, thumbnail=True)
            def current():
                return window.winfo_exists() and listing.curselection() == (index,)
            def display(result):
                if current():
                    chosen["data"], png = result
                    chosen["image"] = tk.PhotoImage(master=window, data=png)
                    preview.configure(image=chosen["image"])
                    apply.configure(state="normal")
                    note.set(f"{len(chosen['data']) / 1024:.1f} KiB")
            self.background(fetch, display, passive=True, on_error=lambda error: note.set(error) if current() else None)
        listing.bind("<<ListboxSelect>>", change)
        listing.selection_set(0)
        change()

    def folder_match(self, track):
        return self.folder_matches.get(track["path"], FolderLyric(error="请重新匹配"))

    def lrc_conflicts(self):
        seen = set()
        for row in self.selected():
            track = self.rows[row]["track"]
            if track.get("has_lyrics") or track.get("lyrics") or track["path"] in seen:
                continue
            match = self.folder_match(track)
            if match.candidates:
                seen.add(track["path"])
                yield row, track, match

    def resolve_lrc_conflicts(self):
        conflicts = list(self.lrc_conflicts())
        if not conflicts:
            self.status.set("请先匹配歌词文件夹，再选中存在同名冲突且没有内嵌歌词的曲目。")
        elif self.available():
            if getattr(self, "native", None):
                return self.native.lrc_choices(conflicts, self.folder_matches, {})
            return LrcConflictDialog(self, conflicts)

    def finish_lrc_review(self, conflicts, matches, choices):
        # The entire review is provisional. Cancelling or changing the index discards all picks.
        if (self.folder_matches is not matches or self.busy or len(choices) != len(conflicts)
                or any(self.rows.get(row, {}).get("track") is not track
                       or matches.get(track["path"]) is not match for row, track, match in conflicts)):
            self.status.set("曲目或歌词目录已变化，请重新匹配。")
            return
        matches.update(choices)
        for row, _, _ in conflicts:
            self.refresh_row(row)
        self.preview_lrc()
        chosen = sum(not m.error for m in choices.values())
        self.status.set(f"已选歌词 {chosen} 首，跳过 {len(choices) - chosen} 首。"
                        "点击「批量内嵌同名 LRC」确认写入，重新匹配可重选。")

    def preview_lrc(self):
        rows = self.selected()
        if self.lyrics_root and next(self.lrc_conflicts(), None):
            self.conflict_button.pack(side="right")
        else:
            self.conflict_button.pack_forget()
        text = ""
        if len(rows) == 1:
            track = self.rows[rows[0]]["track"]
            if self.lyrics_root:
                match = self.folder_match(track)
                text = match.error or match.text
                if match.path:
                    self.status.set("匹配歌词：" + str(match.path))
            else:
                text = track.get("sidecar_lyrics", "")
        self.put_text(self.sidecar_box, text, readonly=True)

    def pick_lyrics_folder(self):
        folder = filedialog.askdirectory(parent=self, title="选择歌词文件夹（包含子目录）")
        if folder:
            self.lyrics_root = Path(folder)
            self.lyrics_source.set(folder)
            self.match_folder()

    def reset_lyrics_folder(self):
        self.lyrics_root = None
        self.lyrics_source.set("跟随歌曲所在目录")
        self.folder_matches = {}
        for row in self.rows:
            self.refresh_row(row)
        self.preview_lrc()
        self.status.set("已恢复从每首歌曲所在目录读取同名 LRC。")

    def match_folder(self):
        if not self.lyrics_root:
            self.pick_lyrics_folder()
            return
        self.folder_matches = {}
        tracks = [entry["track"] for entry in self.rows.values()]
        if not tracks:
            self.status.set("已选择歌词目录，请再选择歌曲文件或文件夹。")
            return
        self.status.set("正在按文件名和相对目录匹配 LRC…")
        for row in self.rows:
            self.refresh_row(row)
        self.preview_lrc()
        def done(matches):
            self.folder_matches = matches
            for row in self.rows:
                self.refresh_row(row)
            self.preview_lrc()
            matched = sum(not m.error for m in matches.values())
            conflicts = sum(m.error == "同名冲突" for m in matches.values())
            hint = "选中待处理曲目后可手动选择同名歌词，未选的冲突会跳过。" if conflicts else "选中曲目后可批量内嵌。"
            self.status.set(f"匹配 {matched}/{len(tracks)} 首，同名冲突 {conflicts} 首。" + hint)
        self.background(lambda: match_lrc_folder(tracks, self.music_root, self.lyrics_root, self.stop), done)

    def embed_selected_lrc(self):
        if not self.available() or not self.selected_tracks():
            return
        if self.editor_snapshot() != self._original_editor or any(v.get() for v in self.clear_vars.values()):
            self.status.set("请先保存当前编辑稿，或重新读取文件后再批量内嵌。")
            return
        ready, skipped, external = [], {}, {}
        for row in self.selected():
            track = self.rows[row]["track"]
            match = self.folder_match(track) if self.lyrics_root else None
            reason = lrc_skip_reason(track, match)
            if reason:
                skipped[row] = reason
            else:
                ready.append(row)
                if match:
                    external[track["path"]] = match
        for row, reason in skipped.items():
            self.refresh_row(row, "跳过：" + reason)
        if not ready:
            self.status.set(f"已跳过 {len(skipped)} 首，详见结果列。若刚修改 LRC，请重新匹配或重新读取文件。")
            return
        source = self.lyrics_root or "每首歌曲所在目录"
        prompt = (f"歌词来源：{source}\n将为 {len(ready)} 首曲目分别内嵌同名 LRC，跳过 {len(skipped)} 首。\n\n"
                  "保留已有歌词及原 LRC 文件。每首写入前会备份，写入后校验音频。是否继续？")
        if messagebox.askyesno("批量内嵌同名 LRC", prompt, parent=self):
            # Keep the original audio and sidecar signatures for TagWriter's stale checks.
            def embed(track, writer):
                match = external.get(track["path"])
                if match:
                    track = dict(track, external_lrc=match, sidecar_lyrics=match.text)
                return embed_lrc_file(track, writer=writer)
            self.edit_rows(embed, rows=ready, skipped=len(skipped))

    def load_lrc(self):
        tracks = self.selected_tracks(single=True)
        if not tracks:
            return
        row, key = self.selected()[0], self.editor_key
        if self.lyrics_root:
            match = self.folder_match(tracks[0])
            if match.error:
                self.status.set(match.error)
                return
            def loaded(_):
                if self.editor_key == key:
                    self.put_text(self.lyrics_box, match.text)
                    self.status.set("已载入编辑稿：" + str(match.path))
            self.background(match.verify, loaded)
            return
        path = Path(tracks[0]["path"])
        def load():
            if not path.with_suffix(".lrc").is_file():
                raise ValueError("同目录下没有同名 .lrc 文件")
            return read_track(path)
        def show(track):
            self.rows[row]["track"] = track
            if self.editor_key == key:
                self.preview()
                self.put_text(self.lyrics_box, track["sidecar_lyrics"])
                self.status.set("LRC 已载入编辑稿。")
        self.background(load, show)

    def shift_lyrics(self, delta=None):
        if not self.selected_tracks(single=True):
            return
        try:
            delta = int(self.delta.get()) if delta is None else delta
        except ValueError:
            self.status.set("请输入整数毫秒。")
            return
        draft = self.lyrics_box.get("1.0", "end-1c")
        self.put_text(self.lyrics_box, shift_lrc_timestamps(draft, delta))
        self.status.set(f"编辑稿已偏移 {delta:+} ms，可预览后保存。")

    def save_lyrics(self):
        if not self.selected_tracks(single=True):
            return
        draft = self.lyrics_box.get("1.0", "end-1c")
        if not draft.strip() and not messagebox.askyesno("清空歌词", "清空当前显示的内嵌歌词？其他语言的 ID3 歌词将保留。", parent=self):
            return
        clear = () if draft.strip() else ("lyrics",)
        self.edit_rows(lambda track, w: apply_batch_edits([track], {"lyrics": draft}, clear_fields=clear, writer=w)[0])

    def export_lrc(self):
        tracks = self.selected_tracks(single=True)
        if not tracks:
            return
        row = self.selected()[0]
        path = Path(tracks[0]["path"])
        target = path.with_suffix(".lrc")
        if target.exists() and not messagebox.askyesno("导出歌词", "用内嵌歌词替换 " + target.name + "？", parent=self):
            return
        def export():
            export_embedded_lyrics(path)
            return read_track(path)
        def done(track):
            self.rows[row]["track"] = track
            self.preview()
            self.status.set("已导出：" + str(target))
        self.background(export, done)

    def queue_plan(self, *_):
        self.plan_version += 1
        self.plan_data = None
        self.plan_table.delete(*self.plan_table.get_children())
        if self.preview_timer is not None:
            self.after_cancel(self.preview_timer)
            self.preview_timer = None
        if self.notebook.select() == str(self.tabs["重命名与提取"]):
            self.preview_timer = self.after(200, self.build_plan)

    def build_plan(self):
        self.preview_timer = None
        if self.plan_running:
            return
        rows = self.selected()
        if not rows:
            return
        paths = [Path(self.rows[row]["track"]["path"]) for row in rows]
        rename = self.org_mode.get() == "标签 → 路径"
        base, template = self.org_base.get().strip(), self.template.get()
        version = self.plan_version
        self.plan_running = True
        def work():
            if rename and not base:
                raise ValueError("请选择目标根目录")
            return plan_rename(paths, base, template) if rename else preview_extract_tags(paths, template)
        def complete(plan=None, error=None):
            self.plan_running = False
            if version != self.plan_version:
                self.queue_plan()
                return
            if error:
                self.status.set(error)
                return
            self.plan_data = rename, rows, plan
            for item in plan:
                if rename:
                    values = item.source, item.destination, item.reason or "可移动"
                else:
                    path, fields = item
                    values = path, " · ".join(f"{LABELS[k]}={v}" for k, v in fields.items()), "可写入" if fields else "不匹配"
                self.plan_table.insert("", "end", values=tuple(map(str, values)))
            self.status.set("预览就绪。双击一行可查看完整路径或字段。")
        self.background(work, complete, passive=True, on_error=lambda exc: complete(error=exc))

    def plan_detail(self, _event=None):
        selected = self.plan_table.selection()
        if selected:
            values = self.plan_table.item(selected[0], "values")
            messagebox.showinfo("改动预览", "\n\n".join(values), parent=self)

    def apply_plan(self):
        if not self.plan_data or not self.available():
            self.status.set("请先预览当前选择与模板。")
            return
        rename, rows, plan = self.plan_data
        count = sum(p.status == "ready" for p in plan) if rename else sum(bool(fields) for _, fields in plan)
        if not count:
            self.status.set("预览中没有可执行的改动。")
            return
        action = "移动音频和同名 LRC" if rename else "写入提取的标签"
        if not messagebox.askyesno("确认整理", f"为 {count} 首曲目{action}？", parent=self):
            return
        if not rename:
            fields = dict(plan)
            def write(track, writer):
                changes = fields[Path(track["path"])]
                if changes:
                    return apply_extracted_tags([(track, changes)], writer=writer)[0]
            self.edit_rows(write, rows=[r for r in rows if fields[Path(self.rows[r]["track"]["path"])]])
            return
        def move():
            results = []
            for row, item in zip(rows, plan):
                if self.stop.is_set():
                    break
                result, = execute_rename([item])
                track = read_track(result.destination) if result.status in ("moved", "partial") else None
                results.append((row, result, track))
            return results
        def done(results):
            moved = 0
            for row, item, track in results:
                if track:
                    self.rows[row].update(track=track, match=None)
                    moved += item.status == "moved"
                self.rows[row]["state"] = item.reason
                self.refresh_row(row, item.reason)
            self.preview()
            self.status.set(f"已移动 {moved}/{len(plan)} 首，逐项结果见曲目表。")
        self.background(move, done)
