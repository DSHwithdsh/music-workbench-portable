"""Local library views hosted by the Music Workbench shell."""
import queue
import stat
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import font, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText
from mac_files import same_path_spelling
from mac_page_symbols import SymbolButton

from cache_manager import ImageCache
from music_app import bind_context_menu, focused_selection
from music_library import AudioPreviewPlayer, filter_tracks, group_by_album, scan_music_library
from music_tags import extract_cover_bytes, resize_image


# One keystroke must not refilter, regroup and repaint the whole page. 180 ms
# matches the tag page's own debounce (music_tags_ui.queue_plan).
FILTER_DEBOUNCE_MS = 180


def _move_to_trash(identity):
    import ctypes
    from mac_runtime import RESOURCES

    path, *expected = identity
    try:
        move = ctypes.CDLL(str(RESOURCES / "native/libWorkbenchGlass.dylib")).mw_library_trash
    except (OSError, AttributeError) as exc:
        raise OSError("无法加载废纸篓组件，文件已保留") from exc
    move.argtypes = (ctypes.c_char_p, ctypes.c_int64, ctypes.c_uint64, ctypes.c_int64,
                     ctypes.c_int64, ctypes.c_int64, ctypes.c_char_p, ctypes.c_size_t)
    move.restype = ctypes.c_int
    detail = ctypes.create_string_buffer(4096)
    result = move(os.fsencode(path), *expected, detail, len(detail))
    if result == 0:
        raise OSError("文件已更改")
    if result != 1:
        raise OSError("移入废纸篓失败：" + (os.fsdecode(detail.value) or "请检查磁盘和访问权限"))
    return os.fsdecode(detail.value)


def _file_identity(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or not path.is_absolute():
        raise OSError("不是普通文件或已变为链接")
    resolved = path.resolve(strict=True)
    if not same_path_spelling(resolved, path):
        raise OSError("路径经过符号链接，请选择原始文件")
    return resolved, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _confirm_delete(parent, paths):
    prompt = f"将以下 {len(paths)} 个音频文件移入废纸篓？"
    listing = "\n".join(map(str, paths))
    if len(paths) <= 6 and len(listing) <= 500:
        return messagebox.askyesno("删除本地文件", prompt + "\n" + listing, parent=parent, default="no")

    class Confirmation(simpledialog.Dialog):
        def body(self, frame):
            ttk.Label(frame, text=prompt).pack(anchor="w")
            text = ScrolledText(frame, width=72, height=16, wrap="char")
            text.insert("1.0", listing)
            text.configure(state="disabled")
            text.pack(fill="both", expand=True)

        def buttonbox(self):
            ttk.Button(self, text="移入废纸篓", command=self.ok).pack(side="right", padx=8, pady=8)
            cancel = ttk.Button(self, text="取消", command=self.cancel)
            cancel.pack(side="right")
            self.initial_focus = cancel
            self.bind("<Escape>", self.cancel)

        def apply(self):
            self.result = True

    return Confirmation(parent, "删除本地文件").result


class LibraryBrowser(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.native = None
        self.revision = 0
        self.label_font = font.Font(root=self, family="PingFang SC", size=9)
        px = app.px
        self.events = queue.Queue()
        self.tracks, self.visible = [], []
        self.albums = []
        self.album = None
        self.selected_album = None
        self.scanned = None
        self.generation = 0
        self.cover_cache = ImageCache(getattr(app, "image_cache_limit", 256))
        self.cover_jobs = queue.Queue()
        self.cover_thread = None
        self.scan_cancel = threading.Event()
        self.filter_timer = None
        self.player = AudioPreviewPlayer(app.settings.ffmpeg)
        self.now = None
        self.query, self.artist, self.fmt = (tk.StringVar(self, value=v) for v in ("", "全部艺人", "全部格式"))
        self.view = tk.StringVar(self, value="专辑网格")
        self.note = tk.StringVar(self, value="选择刷新曲库以载入本地音乐")
        head = app.heading(self, "我的音乐库")
        ttk.Button(head, text="刷新曲库", command=self.refresh).pack(side="right")
        ttk.Button(head, text="打开所在文件夹", command=self.reveal_selected).pack(side="right", padx=px(0, 6))
        for label in ("曲目列表", "专辑网格"):
            ttk.Radiobutton(head, text=label, value=label, variable=self.view, command=self.render).pack(side="right", padx=px(0, 6))
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=px(0, 8))
        ttk.Label(bar, text="搜索").pack(side="left", padx=px(0, 6))
        ttk.Entry(bar, textvariable=self.query, width=12).pack(side="left", fill="x", expand=True)
        self.filters = []
        for var in (self.artist, self.fmt):
            box = ttk.Combobox(bar, textvariable=var, values=(var.get(),), state="readonly", width=12)
            box.pack(side="left", padx=px(6, 0))
            self.filters.append(box)
        info = ttk.Frame(self)
        info.pack(fill="x", pady=px(0, 5))
        self.back = ttk.Button(info, text="所有专辑", command=self.all_albums)
        ttk.Label(info, textvariable=self.note, style="Muted.TLabel").pack(side="left")
        mini = ttk.Frame(self, style="Card.TFrame", padding=px(12, 7))
        mini.pack(side="bottom", fill="x", pady=px(8, 0))
        self.stop_button = ttk.Button(mini, text="停止", command=self.stop, state="disabled")
        self.stop_button.pack(side="right")
        self.play_button = SymbolButton(mini, text="播放", command=self.toggle, state="disabled")
        self.play_button.pack(side="right", padx=px(7))
        self.now_text = tk.StringVar(self, value="双击曲目以播放")
        tk.Label(mini, textvariable=self.now_text, anchor="w", bg="#f7f7fa", fg="#1d1d1f",
                 font=("PingFang SC", 10)).pack(side="left", fill="x", expand=True)
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)
        self.scroll = ttk.Scrollbar(self.body, orient="vertical")
        self.scroll.pack(side="right", fill="y")
        self.canvas = tk.Canvas(self.body, bg="white", highlightthickness=0)
        self.canvas.bind("<Configure>", lambda _: self.draw_grid())
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.configure(takefocus=True)
        self.canvas.bind("<Button-1>", self.select_card)
        self.canvas.bind("<Double-Button-1>", self.open_album)
        self.canvas.bind("<Return>", lambda _: self.open_selected_album())
        self.tree = ttk.Treeview(self.body, columns=("title", "artist", "album", "quality", "duration"), show="headings")
        for key, label, width in (("title", "曲目", 210), ("artist", "艺人", 120), ("album", "专辑", 145),
                                  ("quality", "音质规格", 142), ("duration", "时长", 65)):
            anchor = {"duration": "e", "quality": "center"}.get(key, "w")
            self.tree.heading(key, text=label, anchor=anchor)
            self.tree.column(key, anchor=anchor, width=px(width), minwidth=px(45))
        self.tree.bind("<Double-1>", lambda e: self.play_row(self.tree.identify_row(e.y)))
        self.tree.bind("<Return>", lambda _: self.play_row(self.tree.focus()))
        self.track_menu = bind_context_menu(self.tree, [
            ("播放 / 暂停试听", self.preview_selected),
            ("打开所在文件夹（定位文件）", self.reveal_selected), None,
            ("在「标签与歌词」中编辑", lambda: app.edit_local_files(self.selected_paths())),
            ("发送到 Navidrome…", lambda: app.extensions.send_tracks(self.selected_paths())),
            ("发送到「本地转码」", lambda: app.convert_local_files(self.selected_paths())), None,
            ("复制完整文件路径", lambda: app.copy_lines(self.selected_paths())),
            ("复制所在文件夹路径", lambda: app.copy_folders(self.selected_paths())),
            ("复制歌名与艺人", lambda: app.copy_lines(f"{t['title']} - {t['artist']}" for t in self.selected_tracks())),
            None, ("删除本地文件…", self.delete_selected)])
        self.album_menu = bind_context_menu(self.canvas, [
            ("打开专辑目录", self.reveal_selected),
            ("复制专辑文件夹路径", lambda: app.copy_folders(self.selected_paths())),
            ("复制完整文件路径", lambda: app.copy_lines(self.selected_paths())),
            ("在「标签与歌词」中批量编辑整专", lambda: app.edit_local_files(self.selected_paths())),
            ("发送到 Navidrome…", lambda: app.extensions.send_tracks(self.selected_paths())),
            ("发送到「本地转码」", lambda: app.convert_local_files(self.selected_paths()))], select=self.select_card)
        for var in (self.query, self.artist, self.fmt):
            var.trace_add("write", lambda *_: self.schedule_render())
        self.render()
        self.bind("<Destroy>", self.destroyed)
        self.timer = self.after(120, self.poll)

    def refresh(self):
        if self.app.closing:
            return
        self.scan_cancel.set()
        self.scan_cancel = cancel = threading.Event()
        self.generation += 1
        generation = self.generation
        root = self.app.vars["output"].get()
        self.scanned = root
        self.note.set("正在扫描本地音乐…")
        def work():
            try:
                self.events.put(("scan", generation, scan_music_library(root, cancel=cancel)))
            except Exception as exc:
                self.events.put(("error", generation, str(exc)))
        self.app.start_ui_worker(work)

    def schedule_render(self):
        """Coalesce filter edits; the last value in a burst wins."""
        if self.app.closing:
            return
        if self.filter_timer is not None:
            self.after_cancel(self.filter_timer)
        self.filter_timer = self.after(FILTER_DEBOUNCE_MS, self.flush_render)

    def flush_render(self):
        self.filter_timer = None
        self.render()

    def selected_ids(self):
        """Stable track ids for the current selection, independent of row numbers."""
        if self.view.get() != "曲目列表":
            return []
        ids = []
        for row in self.tree.selection():
            try:
                index = int(row)
            except ValueError:
                continue
            if 0 <= index < len(self.visible):
                ids.append(str(self.visible[index]["path"]))
        return ids

    def restore_selection(self, ids):
        """Re-apply a selection captured before the rows moved."""
        if self.view.get() != "曲目列表":
            return
        rows = {str(track["path"]): str(index) for index, track in enumerate(self.visible)}
        chosen = [rows[key] for key in ids if key in rows]
        if tuple(self.tree.selection()) != tuple(chosen):
            self.tree.selection_set(chosen)
        if chosen and self.tree.focus() not in chosen:
            self.tree.focus(chosen[0])

    def fill_tree(self):
        """Update only the rows that changed; surviving rows keep their row numbers."""
        rows = []
        for track in self.visible:
            seconds = int(track["duration"])
            rows.append((str(track["title"]), str(track["artist"]), str(track["album"]), str(track["quality"]),
                         f"{seconds // 60}:{seconds % 60:02}"))
        existing = self.tree.get_children()
        common = min(len(existing), len(rows))
        for index in range(common):
            iid = existing[index]
            if tuple(self.tree.item(iid, "values")) != rows[index]:
                self.tree.item(iid, values=rows[index])
        for iid in existing[common:]:
            self.tree.delete(iid)
        for index in range(common, len(rows)):
            self.tree.insert("", "end", iid=str(index), values=rows[index])

    def render(self):
        if self.filter_timer is not None:
            self.after_cancel(self.filter_timer)
            self.filter_timer = None
        keep = self.selected_ids()
        items = filter_tracks(self.tracks, self.query.get(), self.artist.get() if self.artist.get() != "全部艺人" else "",
                              self.fmt.get() if self.fmt.get() != "全部格式" else "")
        albums = group_by_album(items)
        self.albums = sorted(albums.items())
        if self.selected_album not in albums:
            self.selected_album = None
        if self.view.get() == "曲目列表":
            self.canvas.pack_forget()
            self.tree.pack(fill="both", expand=True)
            self.scroll.configure(command=self.tree.yview)
            self.tree.configure(yscrollcommand=self.scroll.set)
            self.visible = albums.get(self.album, []) if self.album else items
            self.fill_tree()
            self.restore_selection(keep)
            self.note.set(f"{self.album[1] if self.album else '全部曲目'} · {len(self.visible)} 首")
        else:
            self.album = None
            self.tree.pack_forget()
            self.canvas.pack(fill="both", expand=True)
            self.scroll.configure(command=self.scroll_grid)
            self.canvas.configure(yscrollcommand=self.scroll.set)
            self.canvas.yview_moveto(0)
            self.note.set(f"{len(albums)} 张专辑 · {len(items)} 首曲目")
            self.draw_grid()
        if self.album:
            self.back.pack(side="right")
        else:
            self.back.pack_forget()
        self.revision += 1
        if self.native:
            self.native.sync()

    def all_albums(self):
        self.view.set("专辑网格")
        self.render()

    def select_card(self, event):
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        for item in reversed(self.canvas.find_overlapping(x, y, x, y)):
            for tag in self.canvas.gettags(item):
                if tag.startswith("album-"):
                    self.selected_album = self.albums[int(tag[6:])][0]
                    self.canvas.focus_set()
                    self.draw_grid()
                    return True
        return False

    def open_album(self, event):
        if self.select_card(event):
            self.open_selected_album()

    def open_selected_album(self):
        if self.selected_album is not None:
            self.album = self.selected_album
            self.view.set("曲目列表")
            self.render()

    def selected_tracks(self):
        if self.view.get() == "专辑网格":
            return group_by_album(self.tracks).get(self.selected_album, [])
        return [self.visible[int(row)] for row in focused_selection(self.tree)]

    def selected_paths(self):
        return [t["path"] for t in self.selected_tracks()]

    def reveal_selected(self):
        paths = self.selected_paths()
        if not paths and self.album and self.visible:
            self.app.reveal_in_explorer(Path(self.visible[0]["path"]).parent)
            return
        if not paths:
            self.note.set("请先选择曲目，或右键选择一张专辑。")
            return
        path = Path(paths[0])
        self.app.reveal_in_explorer(path.parent if self.view.get() == "专辑网格" else path)

    def preview_selected(self):
        tracks = self.selected_tracks()
        if tracks:
            if self.now and self.now["path"] == tracks[0]["path"]:
                self.toggle()
            else:
                self.play_track(tracks[0])

    def delete_selected(self):
        if self.app.activity_busy():
            self.note.set("请等待正在进行的任务完成后再删除文件。")
            return
        plan, errors = {}, []
        for path in map(Path, self.selected_paths()):
            try:
                plan[path] = _file_identity(path)
            except OSError as exc:
                errors.append(f"已跳过 {path}：{exc}")
        if plan and _confirm_delete(self.app.root, [identity[0] for identity in plan.values()]):
            if self.app.closing or self.app.activity_busy():
                return
            for path, identity in plan.items():
                try:
                    if self.now and Path(self.now["path"]) == path:
                        self.stop()
                    if _file_identity(path) != identity:
                        raise OSError("文件已更改")
                    _move_to_trash(identity)
                except OSError as exc:
                    errors.append(f"已跳过 {path}：{exc}")
            self.refresh()
        if errors:
            messagebox.showerror("删除本地文件", "\n".join(errors), parent=self.app.root)

    def scroll_grid(self, *args):
        self.canvas.yview(*args)
        self.draw_grid()

    def wheel(self, event):
        self.scroll_grid("scroll", -1 if event.delta > 0 else 1, "units")
        return "break"

    def draw_grid(self):
        if self.native or self.app.closing or self.view.get() != "专辑网格":
            return
        c, px = self.canvas, self.app.px
        colors = self.app.ui_colors
        width = max(1, c.winfo_width())
        columns = max(1, width // px(165))
        stride, height, edge = width / columns, px(198), px(124)
        c.delete("all")
        c.configure(scrollregion=(0, 0, width, ((len(self.albums) + columns - 1) // columns) * height))
        first = max(0, int(c.canvasy(0) // height) * columns)
        last = min(len(self.albums), first + (c.winfo_height() // height + 2) * columns)
        for i in range(first, last):
            (artist, title), tracks = self.albums[i]
            x, y = int((i % columns) * stride), (i // columns) * height
            tag = f"album-{i}"
            c.create_rectangle(x, y, x + stride - px(5), y + height - px(3), outline="",
                               fill=colors["selection"] if (artist, title) == self.selected_album else colors["surface"], tags=tag)
            key = tracks[0]["path"]
            self.request_cover(key, edge)
            c.create_rectangle(x, y, x + edge, y + edge, fill=colors["art"], outline="", tags=tag)
            pic = self.cover_cache.get(key)
            if pic:
                c.create_image(x+edge/2, y+edge/2, image=pic, tags=tag)
            else:
                symbols = getattr(self._root(), "_mw_symbols", None)
                note = symbols.image("music.note", px(36), colors["secondary"]) if symbols else None
                if note:
                    c.create_image(x+edge/2, y+edge/2, image=note, tags=tag)
                else:
                    c.create_text(x+edge/2, y+edge/2, text="♫", fill=colors["secondary"], font=("Apple Symbols", 30), tags=tag)
            # Keep long names on one line and within their own column.
            for n, (value, color) in enumerate(((title, colors["text"]), (artist or "未知艺人", colors["secondary"]),
                                                (f'{len(tracks)} 首 · {tracks[0]["quality"]}', colors["accent"]))):
                font = self.label_font
                while len(value) > 1 and font.measure(value) > stride - px(10):
                    value = value[:-2] + "…"
                c.create_text(x, y + edge + px(3 + 20*n), anchor="nw", text=value, fill=color, font=font, tags=tag)

    def request_cover(self, path, edge):
        if path not in self.cover_cache and not self.app.closing:
            self.cover_cache[path] = None
            self.cover_jobs.put((self.generation, path, edge, self.app.settings.ffmpeg))
            if self.cover_thread is None or not self.cover_thread.is_alive():
                self.cover_thread = self.app.start_ui_worker(self.load_covers)

    def load_covers(self):
        while True:
            job = self.cover_jobs.get()
            if job is None:
                return
            generation, path, edge, ffmpeg = job
            if generation != self.generation:
                continue
            try:
                embedded = extract_cover_bytes(path)
                data = embedded[0] if embedded else next((p.read_bytes() for name in ("cover.jpg", "cover.png", "folder.jpg")
                                                          if (p := Path(path).with_name(name)).is_file()), None)
                png = resize_image(data, edge, ffmpeg, thumbnail=True) if data else None
            except Exception:
                png = None
            if png:
                self.events.put(("cover", generation, (path, png)))

    def play_row(self, row):
        if row:
            self.play_track(self.visible[int(row)])

    def play_track(self, track):
        if self.app.closing or not self.app.interactive:
            return
        self.now = track
        try:
            self.player.ffmpeg = self.app.settings.ffmpeg
            self.player.play(self.now["path"], background=True)
            self.now_text.set(self.now["title"] + " · " + self.now["artist"])
            self.stop_button.configure(state="normal")
        except (ValueError, OSError) as exc:
            self.stop(str(exc))

    def toggle(self):
        try:
            if self.player.status() == "paused":
                self.player.resume()
            else:
                self.player.pause()
        except (OSError, ValueError) as exc:
            self.stop(str(exc))

    def stop(self, message="双击曲目以播放"):
        self.player.stop()
        self.now = None
        self.now_text.set(message)
        self.play_button.configure(text="播放", state="disabled")
        self.stop_button.configure(state="disabled")

    def poll(self):
        try:
            if not self.app.closing:
                self.process_events()
        except Exception as exc:
            self.note.set(f"曲库事件处理失败：{exc}")
            self.app.append_log(f"曲库事件处理失败：{exc}")
        finally:
            try:
                # A failed exit leaves this window and its player in service.
                if self.winfo_exists():
                    self.timer = self.after(120, self.poll)
            except tk.TclError:
                pass  # The root may already have been destroyed.

    def process_events(self):
        dirty = False
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                kind, generation, value = event
                if generation != self.generation:
                    continue
                if kind == "scan":
                    self.tracks = value
                    self.cover_cache.clear()
                    for box, var, key, heading in zip(self.filters, (self.artist, self.fmt), ("artist", "format"), ("全部艺人", "全部格式")):
                        choices = [heading] + sorted({t[key] for t in value if t[key]})
                        box.configure(values=choices)
                        if var.get() not in choices:
                            var.set(heading)
                    self.render()
                elif kind == "error":
                    self.note.set(value)
                elif kind == "cover":
                    key, data = value
                    if self.native:
                        self.native.set_cover(key, data)
                    else:
                        self.cover_cache[key] = tk.PhotoImage(master=self, data=data)
                        dirty = True
            except Exception as exc:
                self.note.set(f"曲库事件处理失败：{exc}")
                self.app.append_log(f"曲库事件处理失败：{exc}")
        if dirty:
            self.draw_grid()
        if self.now:
            try:
                mode = self.player.status()
                if mode == "stopped":
                    self.stop()
                else:
                    self.play_button.configure(text="继续" if mode == "paused" else "暂停",
                                               state="disabled" if mode == "loading" else "normal")
            except (OSError, ValueError) as exc:
                self.stop(str(exc))
        if self.native:
            self.native.sync()

    def cancel_work(self):
        self.scan_cancel.set()
        self.generation += 1
        if self.cover_thread and self.cover_thread.is_alive():
            self.cover_jobs.put(None)
        self.stop()

    def destroyed(self, event):
        if event.widget is self:
            self.after_cancel(self.timer)
            if self.filter_timer is not None:
                self.after_cancel(self.filter_timer)
                self.filter_timer = None
            self.scan_cancel.set()
            if self.cover_thread and self.cover_thread.is_alive():
                self.generation += 1
                self.cover_jobs.put(None)
            self.player.stop()
