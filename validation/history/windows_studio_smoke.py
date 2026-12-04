"""Exercise the Windows Tk layout and offline editing workflows with generated audio."""
import argparse
import atexit
from dataclasses import replace
import io
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import Mock, patch

if __name__ == "__main__":
    # All app modules must see an isolated root, including modules that import ROOT by value.
    runtime = tempfile.TemporaryDirectory(prefix="mw-studio-profile-")
    atexit.register(runtime.cleanup)
    os.environ["MUSIC_WORKBENCH_ROOT"] = runtime.name

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from apple_music_ui import AppleMusicApp, enable_windows_dpi_awareness
from music_core import FOLDER_LAYOUT_LABELS, Settings, ffmpeg_subprocess_kwargs
from music_tags import read_track
from music_tags_ui import KEEP


def bounds(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x, y, x + widget.winfo_width(), y + widget.winfo_height()


def popup_smoke(root, widget, menu, *, row=None, button=3):
    root.update()
    dismissed = []
    def dismiss():
        if sys.platform == "win32":
            # Tk posts a native Win32 popup with its own modal message loop.
            dismissed.append(bool(ctypes.windll.user32.EndMenu()))
        else:
            dismissed.append(bool(menu.winfo_ismapped()))
            menu.unpost()
    x = y = 12
    if row:
        left, top, width, height = widget.bbox(row)
        x, y = left + width//2, top + height//2
    root.after(80, dismiss)
    widget.event_generate(f"<Button-{button}>", x=x, y=y)
    until = time.monotonic() + 2
    while not dismissed and time.monotonic() < until:
        root.update()
    assert dismissed == [True] and not menu.winfo_ismapped(), (widget, dismissed)
    assert root.grab_current() is None


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def check_children(parent, studio):
    count = 0
    for widget in parent.winfo_children():
        manager = widget.winfo_manager()
        if not manager or isinstance(widget, tk.Menu):
            continue
        if isinstance(parent, ttk.Notebook) and str(widget) != parent.select():
            continue
        assert widget.winfo_ismapped(), ("unmapped", widget)
        x, y, right, bottom = bounds(widget)
        x0, y0, x1, y1 = bounds(parent)
        assert right > x and bottom > y, (widget, bounds(widget))
        if manager == "canvas":
            # Settings contains an explicitly scrollable content frame.
            region = list(map(float, str(parent["scrollregion"]).split()))
            assert region[2] >= right - x and region[3] >= bottom - y
        else:
            assert x >= x0 and y >= y0 and right <= x1 and bottom <= y1, (widget, bounds(widget), bounds(parent))
        if studio and isinstance(widget, (ttk.Button, ttk.Menubutton, ttk.Checkbutton)):
            assert widget.winfo_width() >= widget.winfo_reqwidth(), ("button clipped", widget["text"])
            assert widget.winfo_height() >= widget.winfo_reqheight(), ("button clipped", widget["text"])
        count += 1 + check_children(widget, studio)
    return count


def smoke(scale, tmp, tools):
    os.environ["AMDL_DPI_SCALE"] = str(scale)
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda *exc: errors.append(exc)
    settings = replace(Settings(), output=str(tmp), freac=str(tools / "freac" / "freaccmd.exe"),
                       amdl_root=str(tools / "amdl"))
    if not settings.ffmpeg.is_file():
        raise FileNotFoundError(f"FFmpeg is missing from the extracted tool bundle: {settings.ffmpeg}")
    def wait(predicate):
        until = time.monotonic() + 25
        while time.monotonic() < until:
            root.update()
            assert not errors, errors
            if predicate():
                return
            time.sleep(.02)
        raise AssertionError(("UI timed out", panel.status.get()))

    def choose_button():
        windows = [w for w in panel.winfo_children() if isinstance(w, tk.Toplevel)]
        if windows:
            buttons = [w for frame in windows[0].winfo_children() for w in frame.winfo_children()
                       if isinstance(w, ttk.Button)]
            return next((w for w in buttons if not w.instate(["disabled"])), None)

    try:
        with patch("apple_music_ui.Settings.load", return_value=settings):
            app = AppleMusicApp(root, interactive=False)
        assert app.dpi_scale == scale
        assert abs(float(root.tk.call("tk", "scaling")) - scale * 96 / 72) < .02
        panel = app.tag_panel
        checks = 0
        for name in ("discover", "library", "queue", "convert", "settings", "tags"):
            app.show_page(name)
            root.update()
            assert app.pages[name].winfo_ismapped()
            checks += check_children(root, True)
            if name in ("library", "tags", "queue", "settings"):
                reveal, = (w for w in descendants(app.pages[name]) if isinstance(w, ttk.Button)
                           and w["text"] == "打开所在文件夹")
                assert reveal.winfo_ismapped()
            if name == "settings":
                assert app.layout_box.winfo_ismapped()
                assert tuple(app.layout_box["values"]) == tuple(FOLDER_LAYOUT_LABELS.values())
                assert app.layout_box.get() == FOLDER_LAYOUT_LABELS["artist_album"]
        tracks = [tmp / "01. One.flac", tmp / "02. Two.flac"]
        for index, path in enumerate(tracks, 1):
            subprocess.run([str(settings.ffmpeg), "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.3",
                            "-metadata", f"title=Title {index}", "-metadata", "album=Wave 3", str(path)],
                           check=True, **ffmpeg_subprocess_kwargs(settings.ffmpeg))
        art = tmp / "art.png"
        subprocess.run([str(settings.ffmpeg), "-v", "error", "-f", "lavfi", "-i", "color=s=64x48",
                        "-frames:v", "1", str(art)], check=True, **ffmpeg_subprocess_kwargs(settings.ffmpeg))
        (tmp / "cover.png").write_bytes(art.read_bytes())
        library = app.library
        app.show_page("library")
        library.refresh()
        wait(lambda: len(library.tracks) == 2 and any(library.cover_cache.values()))
        assert len(library.albums) == 1 and library.canvas.find_withtag("album-0")
        popup_smoke(root, library.canvas, library.album_menu)
        assert library.selected_album == library.albums[0][0]
        library.canvas.event_generate("<Motion>", x=app.px(20), y=app.px(20))
        library.canvas.event_generate("<Button-1>", x=app.px(20), y=app.px(20))
        root.update()
        assert library.view.get() == "曲目列表" and len(library.visible) == 2
        popup_smoke(root, library.tree, library.track_menu, row="0", button=2)
        library.player.winmm = Mock()
        def send(command, buffer, *_):
            if command.startswith("status "):
                buffer.value = "playing"
            return 0
        library.player.winmm.mciSendStringW.side_effect = send
        with patch.object(app, "interactive", True):
            library.tree.focus("0")
            library.tree.focus_force()
            library.tree.event_generate("<Return>")
            wait(lambda: library.play_button.cget("text") == "暂停")
        assert library.now_text.get().startswith("Title")
        app.update_queue_row(dict(url="https://music.apple.com/us/song/id/42", title="Title", status="失败",
                                  progress=41, quality="ALAC 24-bit/96kHz", detail="fixture"))
        app.show_page("queue")
        popup_smoke(root, app.queue_tree, app.queue_menu, row=app.queue_tree.get_children()[0])
        app.queue_tabs.select(1)
        result_row = app.tree.insert("", "end", values=("Title", "FLAC", "完成", "fixture"))
        app.row_results[result_row] = {"status": "完成", "output": str(tracks[0])}
        popup_smoke(root, app.tree, app.result_menu, row=result_row)
        app.queue_tabs.select(0)
        app.show_page("discover")
        app.render_catalog(dict(mode="search", country="us", url="", items=[
            dict(kind="song", trackId=42, trackName="Title", collectionId=123, artistName="Artist")]))
        popup_smoke(root, app.catalog_tree, app.catalog_menu, row=app.catalog_tree.get_children()[0])
        app.release_checked(dict(status="update_available", latest="v0.3.0", url="https://github.com/"))
        default_geometry = root.winfo_geometry().split("+", 1)[0]
        w, h = root.minsize()
        for geometry in (default_geometry, f"{w}x{h}"):
            root.geometry(geometry)
            for name in ("discover", "library", "queue", "convert", "settings"):
                app.show_page(name)
                root.update()
                checks += check_children(root, True)
                if name == "settings":
                    canvas, = (w for w in descendants(app.pages[name]) if isinstance(w, tk.Canvas))
                    # Bring the layout row into the actual viewport at both window sizes.
                    offset = app.layout_box.winfo_rooty() - canvas.winfo_rooty() + canvas.canvasy(0)
                    canvas.yview_moveto(max(0, offset - app.px(20)) / canvas.bbox("all")[3])
                    root.update()
                    _, y, _, bottom = bounds(app.layout_box)
                    assert canvas.winfo_rooty() <= y < bottom <= bounds(canvas)[3]
                    canvas.yview_moveto(0)
                if name == "library":
                    for view in ("专辑网格", "曲目列表"):
                        library.view.set(view)
                        library.render()
                        root.update()
                        assert library.stop_button.winfo_ismapped() and library.now is not None
                        checks += check_children(root, True)
                if name == "queue":
                    for tab in (1, 0):
                        app.queue_tabs.select(tab)
                        for expanded in (True, False):
                            app.toggle_service_log()
                            root.update()
                            assert app.service_log.winfo_ismapped() == expanded
                            checks += check_children(root, True)
        library.stop()
        root.geometry(default_geometry)
        app.show_page("tags")
        root.update()
        panel.load_paths(tracks)
        wait(lambda: len(panel.rows) == 2 and not panel.busy)
        assert panel.field_vars["title"].get() == KEEP
        panel.field_vars["album"].set("Smoke Album")
        panel.save_fields()
        wait(lambda: not panel.busy)
        assert [read_track(p)["tag_title"] for p in tracks] == ["Title 1", "Title 2"]
        assert all(read_track(p)["album"] == "Smoke Album" for p in tracks)
        rows = panel.tree.get_children()
        popup_smoke(root, panel.tree, panel.track_menu, row=rows[0], button=2)
        panel.tree.selection_set(rows[0])
        root.update()
        assert panel.field_vars["title"].get() == "Title 1"
        names = [panel.notebook.tab(tab, "text") for tab in panel.notebook.tabs()]
        assert names == ["标签编辑", "封面管理", "歌词编辑", "重命名与提取"]
        for name in names:
            panel.notebook.select(panel.tabs[name])
            root.update()
            assert panel.tabs[name].winfo_ismapped() and panel.tree.bbox(rows[0])
            checks += check_children(root, True)
            if name == "标签编辑":
                meta = dict(title="Title 1", album="Smoke Album", artist="Test Artist", score=.92, ready=False)
                match = dict(metadata=meta, metadata_candidates=[meta], lyric=None, lyrics_candidates=[])
                with patch("music_tags_ui.Matcher.match", return_value=match):
                    panel.match_selected()
                    wait(lambda: not panel.busy)
                panel.choose_candidates()
                modal = next(w for w in panel.winfo_children() if isinstance(w, tk.Toplevel))
                group = next(w for w in modal.winfo_children() if isinstance(w, ttk.LabelFrame))
                next(w for w in group.winfo_children() if isinstance(w, tk.Listbox)).selection_set(0)
                next(w for w in group.winfo_children() if isinstance(w, ttk.Button)).invoke()
                modal.destroy()
                assert read_track(tracks[0])["artist"] == ""
                panel.write_selected()
                wait(lambda: not panel.busy)
                assert read_track(tracks[0])["artist"] == "Test Artist"
                manifest = Path(panel.rows[rows[0]]["backup"]) / "manifest.json"
                with patch("music_tags_ui.filedialog.askopenfilename", return_value=str(manifest)), \
                     patch("music_tags_ui.messagebox.askyesno", return_value=True):
                    panel.restore_backup()
                    wait(lambda: not panel.busy)
                assert read_track(tracks[0])["artist"] == ""
            elif name == "封面管理":
                with patch("music_tags_ui.lookup", return_value={"items": [{"collectionName": "Cover",
                           "artworkUrl100": "https://is1-ssl.mzstatic.com/fixture/100x100bb.jpg"}]}), \
                     patch("music_catalog.urlopen", return_value=io.BytesIO(art.read_bytes())) as fetch:
                    panel.search_cover()
                    wait(choose_button)
                    assert "1200x1200bb" in fetch.call_args.args[0].full_url
                    choose_button().invoke()
                    wait(lambda: not panel.busy and panel.cover_image is not None)
                    assert read_track(tracks[0])["cover_width"] == 64
            elif name == "歌词编辑":
                hit = dict(title="Title 1", artist="Test Artist", provider="LRCLIB", syncedLyrics="[00:00.25]line")
                with patch("music_tags_ui.search_lyrics", return_value=[hit]):
                    panel.find_lyrics()
                    wait(choose_button)
                    choose_button().invoke()
                assert panel.lyrics_box.get("1.0", "end-1c") == hit["syncedLyrics"]
                tracks[0].with_suffix(".lrc").write_text("[00:00.10]one", encoding="utf-8")
                panel.load_lrc()
                wait(lambda: not panel.busy)
                panel.shift_lyrics(500)
                panel.save_lyrics()
                wait(lambda: not panel.busy)
                assert read_track(tracks[0])["lyrics"] == "[00:00.60]one"
                with patch("music_tags_ui.messagebox.askyesno", return_value=True):
                    panel.export_lrc()
                    wait(lambda: not panel.busy)
                assert tracks[0].with_suffix(".lrc").read_bytes() == b"[00:00.60]one"
            elif name == "重命名与提取":
                panel.org_mode.set("路径 → 标签")
                panel.template.set("{track}. {title}")
                wait(lambda: panel.plan_data is not None)
                with patch("music_tags_ui.messagebox.askyesno", return_value=True):
                    panel.apply_plan()
                    wait(lambda: not panel.busy)
                assert read_track(tracks[0])["tag_title"] == "One"
                panel.org_mode.set("标签 → 路径")
                panel.template.set("{track:02d} - {title}")
                panel.org_base.set(str(tmp / "sorted"))
                wait(lambda: panel.plan_data is not None)
                with patch("music_tags_ui.messagebox.askyesno", return_value=True):
                    panel.apply_plan()
                    wait(lambda: not panel.busy)
                assert (tmp / "sorted/01 - One.lrc").is_file() and not tracks[0].exists()
        default_geometry = root.winfo_geometry().split("+", 1)[0]
        w, h = root.minsize()
        root.geometry(f"{w}x{h}")
        app.show_page("convert")
        for mode in ("cue", "batch"):
            app.studio_mode.set(mode)
            app.switch_studio_mode()
            root.update()
            checks += check_children(root, True)
            for label in ("选择目录…", "恢复默认", "打开目录"):
                button, = (b for b in descendants(app.pages["convert"])
                           if isinstance(b, ttk.Button) and b["text"] == label)
                assert button.winfo_ismapped() and not button.instate(["disabled"])
        app.show_page("tags")
        for tab in panel.notebook.tabs():
            panel.notebook.select(tab)
            root.update()
            checks += check_children(root, True)
        assert not errors, errors
        print(f"{scale:.1f}x {default_geometry}, minimum {w}x{h} | 6 pages, 4 tag tabs, populated album grid, "
              f"batch/CUE output controls at minimum size, 6 native menu open/dismiss checks | "
              f"{checks} bounds checked, 0 clipped controls, 0 callback errors")
    finally:
        for timer in root.tk.splitlist(root.tk.call("after", "info")):
            root.tk.call("after", "cancel", timer)
        root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, required=True, help="tools folder of an extracted Windows portable ZIP")
    parser.add_argument("scales", nargs="*", type=float, default=[1, 2], help="application DPI scales")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("This check needs an interactive Windows desktop and its Tk native menus.")
    if any(not 0.5 <= value <= 4 for value in args.scales):
        parser.error("DPI scales must be in [0.5, 4].")
    enable_windows_dpi_awareness()
    for factor in args.scales:
        with tempfile.TemporaryDirectory() as folder:
            smoke(factor, Path(folder), args.tools.resolve())
