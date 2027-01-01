"""Present the existing local-library controller using AppKit."""
import ctypes
import json
from pathlib import Path
from mac_artwork import RETINA_COVER_EDGE


class NativeLibrary:
    @classmethod
    def attach(cls, bridge):
        ptr, string = ctypes.c_void_p, ctypes.c_char_p
        signatures = {
            "attach": (ptr, (ptr,)), "layout": (None, (ptr,) + (ctypes.c_double,) * 6),
            "state": (None, (ptr, string)), "image": (None, (ptr, string, string, ctypes.c_size_t)),
            "snapshot": (string, (ptr,)), "press": (ctypes.c_int, (ptr, string, string)), "detach": (None, (ptr,)),
        }
        for name, (result, args) in signatures.items():
            method = getattr(bridge.lib, "mw_library_" + name, None)
            if method is None:
                return None
            method.restype, method.argtypes = result, args
        handle = bridge.lib.mw_library_attach(bridge.handle)
        return cls(bridge, handle) if handle else None

    def __init__(self, bridge, handle):
        self.app, self.root, self.lib, self.handle = bridge.app, bridge.root, bridge.lib, handle
        self.browser = b = self.app.library
        self.frame = self.display = self.revision = None
        self.heavy = None
        self.by_cover = {}
        b.native = self
        b.cover_cache.clear()
        for child in b.winfo_children():
            child.pack_forget()
        b.bind("<Configure>", self.layout, add="+")
        b.bind("<Map>", self.layout, add="+")
        b.bind("<Unmap>", self.layout, add="+")

    def layout(self, _event=None):
        if not self.handle:
            return
        b = self.browser
        visible = self.app.current_page == "library" and b.winfo_ismapped()
        frame = (b.winfo_rootx() - self.root.winfo_rootx(), b.winfo_rooty() - self.root.winfo_rooty(),
                 b.winfo_width(), b.winfo_height(), self.root.winfo_width(), self.root.winfo_height()) if visible else (0,) * 6
        if frame != self.frame:
            self.frame = frame
            self.lib.mw_library_layout(self.handle, *frame)
        if visible:
            self.sync()

    def sync(self):
        if not self.handle or self.app.current_page != "library" or not self.browser.winfo_ismapped():
            return
        b = self.browser
        display = (b.note.get(), b.now_text.get(), str(b.play_button.cget("text")),
                   not b.play_button.instate(["disabled"]), not b.stop_button.instate(["disabled"]))
        grid = None
        if self.revision != b.revision:
            self.revision = b.revision
            self.by_cover = {str(tracks[0]["path"]): key for key, tracks in b.albums}
            albums = [{"id": str(tracks[0]["path"]), "title": title, "artist": artist or "未知艺人",
                       "detail": f'{len(tracks)} 首 · {tracks[0]["quality"]}'}
                      for (artist, title), tracks in b.albums]
            rows = []
            if b.view.get() == "曲目列表":
                for track in b.visible:
                    seconds = int(track["duration"])
                    rows.append({**{key: track[key] for key in ("title", "artist", "album", "quality")},
                                 "id": str(track["path"]), "duration": f"{seconds // 60}:{seconds % 60:02}"})
            grid = dict(grid=b.view.get() == "专辑网格", detail=b.album is not None, query=b.query.get(),
                        generation=b.generation, artists=list(b.filters[0]["values"]), artist=b.artist.get(),
                        formats=list(b.filters[1]["values"]), fmt=b.fmt.get(), albums=albums, tracks=rows,
                        selected=b.selected_ids(), selectedAlbum=next((path for path, key in self.by_cover.items()
                                                                       if key == b.selected_album), ""))
            # A filter that resolves to the same rows must not re-encode and re-send
            # every album and track; AppKit keeps the block it already applied.
            if grid != self.heavy:
                self.heavy = grid
            else:
                grid = None
        if grid is None and self.display == display:
            return
        self.display = display
        state = dict(zip(("note", "now", "playTitle", "canPause", "canStop"), display))
        if grid:
            state.update(grid)
        self.lib.mw_library_state(self.handle, json.dumps(state, ensure_ascii=False).encode())

    def set_cover(self, path, data):
        if self.handle:
            self.browser.cover_cache.pop(path, None)
            self.lib.mw_library_image(self.handle, str(path).encode(), data, len(data))

    def receive(self, event):
        if not self.handle or self.app.closing or self.app.current_page != "library":
            return
        b, app = self.browser, self.app
        action, value = event["action"], event.get("value", "")
        if action == "cover":
            if value in self.by_cover:
                b.request_cover(value, RETINA_COVER_EDGE)
            return
        if action in ("query", "artist", "fmt"):
            variable = getattr(b, action)
            if variable.get() != value:
                variable.set(value)
            return
        if action in ("albums", "tracks", "back"):
            b.view.set("曲目列表" if action == "tracks" else "专辑网格")
            b.render()
            return
        row = event.get("id")
        grid_mode = b.view.get() == "专辑网格"
        # All track events carry `selected` (even when empty); grid events never
        # do. A delayed track command must not act on a whole album after a switch.
        if grid_mode == ("selected" in event):
            return
        if grid_mode:
            if row and row not in self.by_cover:
                return  # An action queued before a filter/rescan must not target another album.
            if row in self.by_cover:
                b.selected_album = self.by_cover[row]
            if action == "openAlbum" and row in self.by_cover:
                b.album = self.by_cover[row]
                b.view.set("曲目列表")
                b.render()
                return
        elif "selected" in event:
            indices = {str(t["path"]): str(i) for i, t in enumerate(b.visible)}
            if (row and row not in indices) or any(p not in indices for p in event["selected"]):
                return
            selected = [indices[p] for p in event["selected"]]
            b.tree.selection_set(selected)
            b.tree.focus(indices.get(row, selected[0] if selected else ""))
        if action in ("selection", "openAlbum"):
            return
        commands = {
            "refresh": b.refresh, "reveal": b.reveal_selected, "preview": b.preview_selected,
            "pause": b.toggle, "stop": b.stop, "delete": b.delete_selected,
            "tags": lambda: app.edit_local_files(b.selected_paths()),
            "navidrome": lambda: app.extensions.send_tracks(b.selected_paths()),
            "convert": lambda: app.convert_local_files(b.selected_paths()),
            "copyPath": lambda: app.copy_lines(b.selected_paths()),
            "copyFolder": lambda: app.copy_folders(b.selected_paths()),
            "copyName": lambda: app.copy_lines(f"{t['title']} - {t['artist']}" for t in b.selected_tracks()),
        }
        if action in commands:
            commands[action]()
            self.sync()

    def snapshot(self):
        return json.loads(self.lib.mw_library_snapshot(self.handle)) if self.handle else {}

    def press(self, key, value=""):
        return bool(self.handle and self.lib.mw_library_press(self.handle, key.encode(), value.encode()))

    def close(self):
        self.browser.native = None
        if self.handle:
            self.lib.mw_library_detach(self.handle)
            self.handle = None


def verify_native_library(app, report):
    """Scan tagged WAV fixtures, then drive the real AppKit page and its menus."""
    from contextlib import ExitStack
    import hashlib
    import shutil
    import subprocess
    import sys
    import tempfile
    import tkinter as tk
    from unittest.mock import patch
    import wave
    from mutagen.id3 import APIC, TALB, TIT2, TPE1
    from mutagen.wave import WAVE
    from mac_ui_acceptance import wait_for

    b, root, native = app.library, app.root, app.library.native
    assert native and app.native_glass.press("library")
    wait_for(root, lambda: native.snapshot().get("visible"), "Native local library did not open")
    original = app.vars["output"].get()
    shots = {}
    def capture(key):
        path = Path(report).with_name(f"{Path(report).stem}-library-native-{key}.png")
        root.update_idletasks()
        # The compositor includes the sidebar's glass material and the title bar in the picture.
        method = "windowserver"
        try:
            subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-t", "png", "-l",
                            str(app.native_glass.snapshot()["window_number"]), str(path)],
                           check=True, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            method = "appkit"
            assert app.native_glass.capture_png(path)
        pic = tk.PhotoImage(master=root, file=str(path))
        assert pic.width() >= 400 and pic.height() >= 300
        shots[key] = {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "method": method}
    try:
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as fixtures:
            directory = Path(tmp)
            songs = (("潮声", "海边", "林", "#124488"), ("归途", "山间", "周", "#b27529"))
            image = tk.PhotoImage(master=root, width=640, height=640)
            for title, album, artist, color in songs:
                folder = directory / album
                folder.mkdir()
                song = folder / (title + ".wav")
                with wave.open(str(song), "wb") as f:
                    f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                    f.writeframes(bytes(1600))
                image.put(color, to=(0, 0, 640, 640))
                image.put("#eeeeee", to=(80, 220, 560, 418))
                png = directory / (album + ".png")
                image.write(str(png), format="png")
                audio = WAVE(song)
                audio.add_tags()
                for frame in (TIT2(text=[title]), TALB(text=[album]), TPE1(text=[artist]),
                              APIC(mime="image/png", type=3, data=png.read_bytes())):
                    audio.tags.add(frame)
                audio.save()
            if not Path(app.settings.ffmpeg).is_file() and not shutil.which(str(app.settings.ffmpeg)):
                # The standalone source-only UI preview does not restore codec tools.
                assert not getattr(sys, "frozen", False)
                fixtures.enter_context(patch("music_library_ui.resize_image", side_effect=lambda data, *a, **kw: data))
            app.vars["output"].set(str(directory))
            assert native.press("refresh")
            wait_for(root, lambda: set(native.snapshot()["albums"]) == {"海边", "山间"}, "Native album list did not scan both records")
            wait_for(root, lambda: len(native.snapshot()["covers"]) == 2, "Embedded album art did not reach reusable AppKit items")
            grid = native.snapshot()
            assert all(min(pair) >= 272 for pair in grid["cover_pixels"]), grid["cover_pixels"]
            assert [grid[k] for k in ("gridClass", "tableClass", "searchClass")] == ["NSCollectionView", "NSTableView", "NSSearchField"]
            assert "在「标签与歌词」中批量编辑整专" in grid["menu"]
            capture("albums")
            assert native.press("query", "潮声")
            wait_for(root, lambda: native.snapshot()["albums"] == ["海边"], "Native search did not filter albums")
            assert native.press("query", "")
            assert native.press("artist", "林")
            wait_for(root, lambda: native.snapshot()["albums"] == ["海边"] and b.artist.get() == "林", "Artist filter failed")
            assert native.press("fmt", "WAV")
            wait_for(root, lambda: b.fmt.get() == "WAV", "Format filter failed")
            assert native.press("openAlbum", "0")
            wait_for(root, lambda: not native.snapshot()["grid"] and native.snapshot()["tracks"] == ["潮声"], "Album action did not open its track list")
            table = native.snapshot()
            assert "删除本地文件…" in table["menu"]
            assert "发送到 Navidrome…" in table["menu"] and "发送到 Navidrome…" in grid["menu"]
            capture("tracks")
            with patch.object(b, "play_track") as player, patch.object(app, "edit_local_files") as editor:
                assert native.press("preview", "0")
                wait_for(root, lambda: player.called, "Preview did not reach the existing playback controller")
                assert Path(player.call_args.args[0]["path"]).name == "潮声.wav"
                assert native.press("tags", "0")
                wait_for(root, lambda: editor.called, "Track menu did not send selected paths to MusicTag")
                assert [Path(p).name for p in editor.call_args.args[0]] == ["潮声.wav"]
            with patch.object(app.extensions, "send_tracks") as send:
                assert native.press("navidrome", "0")
                wait_for(root, lambda: send.called, "Track menu did not reach the extension")
                assert [Path(p).name for p in send.call_args.args[0]] == ["潮声.wav"]
            with patch("music_library_ui._confirm_delete", return_value=False) as confirm, \
                    patch("music_library_ui._move_to_trash") as move:
                assert native.press("delete", "0")
                wait_for(root, lambda: confirm.called, "Delete did not show the selected path")
                selected, = confirm.call_args.args[1]
                assert selected.is_absolute() and selected.name == "潮声.wav" and selected.is_file()
                move.assert_not_called()
            assert native.press("back")
            wait_for(root, lambda: native.snapshot()["grid"], "Back did not restore albums")
            assert native.press("artist", "全部艺人")
            assert native.press("tracks")
            wait_for(root, lambda: set(native.snapshot()["tracks"]) == {"潮声", "归途"}, "All-track control did not restore both rows")
            return {"classes": [grid["gridClass"], grid["tableClass"], grid["searchClass"]],
                    "scanned_albums": len(grid["albums"]), "embedded_covers": len(grid["covers"]),
                    "cover_pixels": grid["cover_pixels"], "cover_source_pixels": [640, 640],
                    "album_menu": grid["menu"], "track_menu": table["menu"], "screenshots": shots,
                    "verified": ["scan", "query", "artist", "format", "album", "back", "all_tracks", "preview", "tag_editor", "navidrome", "trash_cancel"]}
    finally:
        app.vars["output"].set(original)
        b.query.set("")
        b.artist.set("全部艺人")
        b.fmt.set("全部格式")
        b.all_albums()
        b.refresh()
