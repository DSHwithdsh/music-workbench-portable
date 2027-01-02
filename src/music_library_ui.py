"""Local library views hosted by the Music Workbench shell."""
import queue
import stat
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import font, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from cache_manager import ImageCache
from music_app import bind_context_menu, focused_selection
from music_library import AudioPreviewPlayer, filter_tracks, group_by_album, scan_music_library
from music_tags import extract_cover_bytes, resize_image


def fit_caption(value, face, width):
    text = " ".join(value.splitlines())
    if face.measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if face.measure(text[:mid] + "…") <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def _move_to_trash(path):
    import ctypes
    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise OSError("当前平台不支持 Windows 回收站")

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint32),
            ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p),
            ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", ctypes.c_int32),
            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p),
        ]

    delete = ctypes.WinDLL("shell32").SHFileOperationW
    delete.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
    delete.restype = ctypes.c_int32
    # The buffer adds the second NUL required for a one-entry MULTI_SZ.
    source = ctypes.create_unicode_buffer(str(path) + "\0")
    flags = 0x0040 | 0x0010 | 0x0400 | 0x0004  # ALLOWUNDO, NOCONFIRMATION, NOERRORUI, SILENT
    op = SHFILEOPSTRUCTW(wFunc=3, pFrom=ctypes.cast(source, ctypes.c_wchar_p), fFlags=flags)
    result = delete(ctypes.byref(op))
    if result or op.fAnyOperationsAborted:
        raise OSError(f"移入回收站失败或操作已取消（返回码 {result}）")


def _file_identity(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
        raise OSError("不是普通文件或已变为链接")
    return path.resolve(strict=True), st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev


def _confirm_delete(parent, paths):
    prompt = f"将以下 {len(paths)} 个音频文件移入回收站？"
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
            ttk.Button(self, text="移入回收站", command=self.ok).pack(side="right", padx=8, pady=8)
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
        self.title_font = font.Font(root=self, family="Microsoft YaHei UI", size=10, weight="bold")
        self.label_font = font.Font(root=self, family="Microsoft YaHei UI", size=9)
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
        self.player = AudioPreviewPlayer(app.settings.ffmpeg)
        self.now = None
        self.query, self.artist, self.fmt = (tk.StringVar(self, value=v) for v in ("", "全部艺人", "全部格式"))
        self.view = tk.StringVar(self, value="专辑网格")
        self.note = tk.StringVar(self, value="选择刷新曲库以载入本地音乐")
        head = app.heading(self, "我的音乐库", "浏览、筛选并试听本地音乐库；双击播放，右键曲目或专辑可编辑标签、转码、定位文件或发送到 Navidrome。")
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
        self.play_button = ttk.Button(mini, text="播放", command=self.toggle, state="disabled")
        self.play_button.pack(side="right", padx=px(6))
        self.now_text = tk.StringVar(self, value="双击曲目以播放")
        tk.Label(mini, textvariable=self.now_text, anchor="w", bg="#f7f7fa", fg="#1d1d1f",
                 font=("Microsoft YaHei UI", 10)).pack(side="left", fill="x", expand=True)
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True)
        self.scroll = ttk.Scrollbar(self.body, orient="vertical")
        self.scroll.pack(side="right", fill="y")
        self.canvas = tk.Canvas(self.body, bg="white", highlightthickness=0)
        self.canvas.bind("<Configure>", lambda _: self.draw_grid())
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.bind("<Button-1>", self.open_album)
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
            ("发送到「本地转码」", lambda: app.convert_local_files(self.selected_paths())), None,
            ("复制完整文件路径", lambda: app.copy_lines(self.selected_paths())),
            ("复制所在文件夹路径", lambda: app.copy_folders(self.selected_paths())),
            ("复制歌名与艺人", lambda: app.copy_lines(f"{t['title']} - {t['artist']}" for t in self.selected_tracks())),
            None, ("删除本地文件…", self.delete_selected),
            None, ("发送到 Navidrome…", lambda: app.extensions.send_tracks(self.selected_paths()))])
        self.album_menu = bind_context_menu(self.canvas, [
            ("打开专辑所在文件夹", self.reveal_selected),
            ("复制专辑文件夹路径", lambda: app.copy_folders(self.selected_paths())),
            ("复制完整文件路径", lambda: app.copy_lines(self.selected_paths())),
            ("在「标签与歌词」中批量编辑整专", lambda: app.edit_local_files(self.selected_paths())),
            ("发送到「本地转码」", lambda: app.convert_local_files(self.selected_paths())),
            None, ("发送到 Navidrome…", lambda: app.extensions.send_tracks(self.selected_paths()))],
            select=self.select_card)
        for var in (self.query, self.artist, self.fmt):
            var.trace_add("write", lambda *_: self.render())
        self.render()
        self.bind("<Destroy>", self.destroyed)
        self.timer = self.after(120, self.poll)

    def refresh(self):
        self.generation += 1
        generation = self.generation
        root = self.app.vars["output"].get()
        self.scanned = root
        self.note.set("正在扫描本地音乐…")
        def work():
            try:
                self.events.put(("scan", generation, scan_music_library(root)))
            except Exception as exc:
                self.events.put(("error", generation, str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def render(self):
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
            self.tree.delete(*self.tree.get_children())
            for index, t in enumerate(self.visible):
                seconds = int(t["duration"])
                self.tree.insert("", "end", iid=str(index), values=(t["title"], t["artist"], t["album"],
                                 t["quality"], f"{seconds//60}:{seconds%60:02}"))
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

    def all_albums(self):
        self.view.set("专辑网格")
        self.render()

    def select_card(self, event):
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        for item in reversed(self.canvas.find_overlapping(x, y, x, y)):
            for tag in self.canvas.gettags(item):
                if tag.startswith("album-"):
                    self.selected_album = self.albums[int(tag[6:])][0]
                    self.draw_grid()
                    return True
        return False

    def open_album(self, event):
        if self.select_card(event):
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
            for path, identity in plan.items():
                try:
                    if self.now and Path(self.now["path"]) == path:
                        self.stop()
                    if _file_identity(path) != identity:
                        raise OSError("文件已更改")
                    _move_to_trash(identity[0])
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
        if self.view.get() != "专辑网格":
            return
        c, px = self.canvas, self.app.px
        width = max(1, c.winfo_width())
        columns = max(1, width // px(165))
        stride, edge = width / columns, px(124)
        title_line = self.title_font.metrics("linespace") + px(2)
        secondary_line = self.label_font.metrics("linespace") + px(2)
        height = edge + px(16) + title_line + 2 * secondary_line
        c.delete("all")
        c.configure(scrollregion=(0, 0, width, ((len(self.albums) + columns - 1) // columns) * height))
        first = max(0, int(c.canvasy(0) // height) * columns)
        last = min(len(self.albums), first + (c.winfo_height() // height + 2) * columns)
        for i in range(first, last):
            (artist, title), tracks = self.albums[i]
            x, y = int((i % columns) * stride), (i // columns) * height
            tag = f"album-{i}"
            c.create_rectangle(x, y, x + stride - px(5), y + height - px(3), outline="",
                               fill="#ffeef1" if (artist, title) == self.selected_album else "white", tags=tag)
            key = tracks[0]["path"]
            if key not in self.cover_cache:
                self.cover_cache[key] = None
                self.cover_jobs.put((self.generation, key, edge, self.app.settings.ffmpeg))
                if self.cover_thread is None or not self.cover_thread.is_alive():
                    self.cover_thread = threading.Thread(target=self.load_covers, daemon=True)
                    self.cover_thread.start()
            c.create_rectangle(x, y, x + edge, y + edge, fill="#fdecef", outline="", tags=tag)
            pic = self.cover_cache[key]
            if pic:
                c.create_image(x+edge/2, y+edge/2, image=pic, tags=tag)
            else:
                c.create_text(x+edge/2, y+edge/2, text="♫", fill="#fa243c", font=("Segoe UI Symbol", 30), tags=tag)
            caption_y = y + edge + px(6)
            for value, color, face, line in (
                (title, "#1d1d1f", self.title_font, title_line),
                (artist or "未知艺人", "#6e6e73", self.label_font, secondary_line),
                (f'{len(tracks)} 首 · {tracks[0]["quality"]}', "#ac1832", self.label_font, secondary_line),
            ):
                caption = fit_caption(value, face, stride - px(10))
                c.create_text(x, caption_y, anchor="nw", text=caption, fill=color, font=face, tags=tag)
                caption_y += line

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
        if not self.app.interactive:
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
                        self.cover_cache[key] = tk.PhotoImage(master=self, data=data)
                        dirty = True
                except Exception as exc:
                    self.note.set(f"曲库界面更新失败：{exc}")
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
        except Exception as exc:
            self.note.set(f"曲库界面更新失败：{exc}")
        finally:
            try:
                if self.winfo_exists():
                    self.timer = self.after(120, self.poll)
            except tk.TclError:
                pass  # The root may already have been destroyed.

    def destroyed(self, event):
        if event.widget is self:
            self.after_cancel(self.timer)
            self.generation += 1
            self.cover_jobs.put(None)
            self.player.stop()
