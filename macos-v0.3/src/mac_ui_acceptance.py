"""Exercise the installed window, its AppKit actions and its real catalogue renderer."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
import time
import tkinter as tk
import traceback
from unittest.mock import patch

from apple_music_ui import AppleMusicApp


PAGES = ("discover", "library", "tags", "queue", "convert", "settings")
SERVICE_OPERATIONS = ("music_app.service_status", "apple_music_ui.service_status",
                      "mac_docker_setup.prepare_docker", "mac_runtime.launch_service",
                      "mac_service.ports", "mac_service.prepare", "mac_service.start")


def wait_for(root, predicate, description):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        root.update()
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError(description)


def check_controls(controls, keys, container):
    width, height = container[2:]
    for key in keys:
        control = controls[key]
        x, y, w, h = control["frame"]
        assert control["visible"] and control["enabled"] and control["accessibility_label"], (key, control)
        assert control["hit_test"], f"{key} does not receive mouse hits at its center: {control}"
        assert w > 0 and h > 0 and x >= -1 and y >= -1, (key, control)
        assert x + w <= width + 1 and y + h <= height + 1, (key, control, container)


def raster_evidence(root, path):
    picture = tk.PhotoImage(master=root, file=str(path))
    w, h = picture.width(), picture.height()
    assert w >= root.winfo_width() - 4 and h >= root.winfo_height() - 4, (w, h, root.geometry())
    # A bitmap of just the glass overlay, or just the Tk surface, can be a valid
    # PNG. Check for rendered variation on *both* sides of the actual window.
    def samples(left, right):
        return [picture.get(x, y)
                for x in range(int(w * left), int(w * right), max(1, w // 243))
                for y in range(int(h * .09), int(h * .91), max(1, h // 173))]
    sidebar, content = samples(.025, .145), samples(.25, .90)
    colors = {"sidebar": len(set(sidebar)), "content": len(set(content))}
    for name, count in colors.items():
        assert count >= 8, f"Blank {name} in {path.name}: {count} colors"
    brightness = median(.2126 * red + .7152 * green + .0722 * blue for red, green, blue in content)
    return {"file": path.name, "pixels": [w, h], "colors_sampled": colors, "content_luma": round(brightness, 1),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def capture(root, bridge, path):
    errors = []
    state = bridge.snapshot()
    # The app's own view cache can capture its window without Screen Recording access.
    # Use the WindowServer compositor when that cache cannot draw the hosted Tk view.
    for method in ("appkit", "windowserver"):
        try:
            if method == "appkit":
                assert bridge.capture_png(path), "AppKit bitmap capture failed"
            else:
                subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-t", "png",
                                "-l", str(state["window_number"]), str(path)], check=True,
                               capture_output=True, timeout=10)
            return dict(raster_evidence(root, path), method=method, appearance="dark" if state["dark"] else "light",
                        page=state["selected"], window_points=[root.winfo_width(), root.winfo_height()])
        except (AssertionError, OSError, tk.TclError, subprocess.SubprocessError) as exc:
            errors.append(f"{method}: {exc}")
    raise AssertionError(f"{path.name} did not capture the window: {' / '.join(errors)}")


def check_native(app, report):
    root, bridge = app.root, app.native_glass
    snapshot = bridge.snapshot
    state = snapshot()
    assert state["material"] == "NSGlassEffectView" and state["window_number"] > 0, state
    assert state["search"]["material"] == "NSGlassEffectView", state["search"]
    assert not app.sidebar_fallback.winfo_ismapped() and not app.search_fallback.winfo_ismapped()
    assert set(app.pages) == set(PAGES), tuple(app.pages)
    for page in PAGES:
        assert bridge.press(page), page
        wait_for(root, lambda: app.current_page == page and app.pages[page].winfo_ismapped()
                 and snapshot()["selected"] == page, f"Native sidebar failed to show {page}")
        buttons = snapshot()["buttons"]
        assert [k for k in PAGES if buttons[k]["selected"]] == [page]
        assert all(not w.winfo_ismapped() for key, w in app.pages.items() if key != page)
    for key, handler in (("prepare", "open_service"), ("refresh", "refresh_service")):
        with patch.object(app, handler) as clicked:
            assert bridge.press(key), key
            wait_for(root, lambda: clicked.called, f"Missing action for the {key} button")
            clicked.assert_called_once()

    query = "巴赫"
    titles = ("前奏曲 · C 大调", "赋格 · C 小调", "咏叹调", "萨拉班德")
    songs = [{"kind": "song", "trackId": 101 + n, "collectionId": 100, "trackName": title,
              "artistName": "约翰·塞巴斯蒂安·巴赫", "collectionName": "键盘作品选",
              "trackTimeMillis": (146 + n * 23) * 1000, "primaryGenreName": "古典音乐"}
             for n, title in enumerate(titles)]
    # Use the regular search action, event queue, selection and renderer. Only
    # the remote catalogue response is substituted with deterministic sample data.
    with patch("apple_music_ui.lookup", return_value={"mode": "search", "country": "gb",
               "url": "", "items": songs}) as lookup:
        app.query.set(query)
        app.search_type.set("歌曲")
        app.catalog_country.set("gb")
        wait_for(root, lambda: snapshot()["search"]["query"] == query and
                 snapshot()["search"]["type"] == "歌曲" and snapshot()["search"]["country"] == "gb",
                 "The AppKit search controls did not reflect the catalogue state")
        root.lift()
        root.focus_force()
        wait_for(root, lambda: snapshot()["search"]["window_key"], "The AppKit test window did not become key")
        assert bridge.press("searchFocus")
        wait_for(root, lambda: snapshot()["search"]["focused"], "The native search field did not become first responder")
        assert bridge.press("search")
        wait_for(root, lambda: app.current_page == "discover" and len(app.catalog_items) == len(songs),
                 "The native search action did not populate the catalogue")
        lookup.assert_called_once_with(query, "gb", "song")
    assert tuple(app.catalog_tree.item(row, "values")[1] for row in app.catalog_tree.get_children()) == titles

    images = {}
    min_width, min_height = root.minsize()
    screen = [root.winfo_screenwidth(), root.winfo_screenheight()]
    initial = [root.winfo_width(), root.winfo_height()]
    if initial[0] - min_width < app.px(80):
        # Try the remaining on-screen space. Aqua can grant less than Tk requests.
        requested = max(initial[0], min(screen[0], app.px(1220), root.maxsize()[0]))
        root.geometry(f"{requested}x{initial[1]}+0+0")
        settled = tk.BooleanVar(root)
        root.after(250, lambda: settled.set(True))
        root.wait_variable(settled)
    regular_width, regular_height = root.winfo_width(), root.winfo_height()
    stress = regular_width - min_width < app.px(80)
    compact_width = min(app.px(900), regular_width - app.px(80)) if stress else min_width
    window_sizes = {"screen_points": screen, "initial_points": initial, "product_minimum_points": [min_width, min_height],
                    "regular_points": [regular_width, regular_height], "compact_points": [compact_width, min_height],
                    "compact_is_stress_test": stress}
    for layout, appearance in (("light", "light"), ("dark", "dark"), ("compact", "light")):
        if layout == "compact":
            if stress:
                # Only this disposable acceptance window can go below the product minimum.
                root.minsize(compact_width, min_height)
            root.geometry(f"{compact_width}x{min_height}+0+0")
            wait_for(root, lambda: root.winfo_width() == compact_width and root.winfo_height() == min_height,
                     f"Could not size the compact window to {compact_width}x{min_height}; {window_sizes}")
        assert bridge.set_appearance(appearance), appearance
        wait_for(root, lambda: snapshot()["dark"] == (appearance == "dark"), "Appearance did not change")
        # Allow AppKit's appearance transition and Tk's palette/layout callback to settle.
        settled = tk.BooleanVar(root)
        root.after(500, lambda: settled.set(True))
        root.wait_variable(settled)
        state = snapshot()
        check_controls(state["buttons"], (*PAGES, "prepare", "refresh"), state["frame"])
        search = state["search"]
        check_controls(search["controls"], ("query", "type", "country", "search"), search["frame"])
        tree = app.catalog_tree
        assert tree.winfo_ismapped()
        first_row = tree.get_children()[0]
        rect = tree.bbox(first_row, "time")
        assert rect, "Duration column is outside the catalogue viewport"
        x, _, cell_width, _ = rect
        assert x >= 0 and cell_width > 0 and x + cell_width <= tree.winfo_width() + 1, (rect, tree.winfo_width())
        for widget in (*app.preset_buttons, app.output_library_button, app.stop_button):
            left = widget.winfo_rootx() - root.winfo_rootx()
            right = left + widget.winfo_width()
            assert widget.winfo_viewable() and 0 <= left < right <= root.winfo_width() + 1, (
                str(widget), left, right, root.geometry())
            assert widget.winfo_width() >= widget.winfo_reqwidth() - 1, (
                str(widget), widget.winfo_width(), widget.winfo_reqwidth())
        images[layout] = capture(root, bridge, report.with_name(f"{report.stem}-{layout}.png"))
        images[layout]["duration_column"] = {"x": x, "width": cell_width, "table_width": tree.winfo_width()}
    assert images["light"]["window_points"][0] > images["compact"]["window_points"][0]
    assert images["light"]["content_luma"] - images["dark"]["content_luma"] > 35, images
    root.minsize(min_width, min_height)
    assert bridge.set_appearance("system")
    return {"status": "passed", "material": state["material"], "search_material": search["material"],
            "navigation": list(PAGES), "service_buttons": ["prepare", "refresh"],
            "search_field_received_focus": True, "search_rows": len(songs),
            "screenshots": images, "window_sizes": window_sizes,
            "reduced_transparency": state["reduced_transparency"], "increased_contrast": state["increased_contrast"]}


def run_gui_smoke(report):
    report = Path(report)
    report.parent.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    errors = []
    app = None
    root.report_callback_exception = lambda kind, value, tb: errors.append(f"{kind.__name__}: {value}")
    requires_glass = os.environ.get("MUSIC_WORKBENCH_REQUIRE_GLASS") == "1" or (
        sys.platform == "darwin" and getattr(sys, "frozen", False) and int(platform.mac_ver()[0].split(".")[0]) >= 26)
    try:
        with ExitStack() as stack:
            guards = [stack.enter_context(patch(name, side_effect=AssertionError(name))) for name in SERVICE_OPERATIONS]
            app = AppleMusicApp(root, interactive=False)
            wait_for(root, root.winfo_ismapped, "The app window did not open")
            if requires_glass:
                wait_for(root, lambda: getattr(app, "native_glass", None), "The installed window did not attach AppKit")
            bridge = getattr(app, "native_glass", None)
            if bridge and (requires_glass or bridge.snapshot()["material"] == "NSGlassEffectView"):
                native = check_native(app, report)
            else:
                for page in PAGES:
                    app.show_page(page)
                    root.update()
                    assert app.current_page == page and app.pages[page].winfo_ismapped(), page
                native = {"status": "fallback", "material": bridge.snapshot()["material"] if bridge else None}
            app.smoke_download_environment()
            root.update()
            for guard in guards:
                guard.assert_not_called()
            native["service_operations"] = sum(guard.call_count for guard in guards)
            if errors:
                raise AssertionError(errors)
            result = {"title": root.title(), "pages": list(app.pages), "download_environment_dialog": "passed",
                      "callback_errors": errors, "host": platform.platform(), "native_glass": native}
            report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        # LaunchServices does not forward the bundled executable's stderr to CI.
        # Keep the failure and widget state beside any screenshots already taken.
        bridge = getattr(app, "native_glass", None)
        failure = {"host": platform.platform(), "callback_errors": errors + [str(exc)],
                   "traceback": traceback.format_exc(), "window": root.geometry()}
        if bridge:
            try:
                failure["native_glass"] = bridge.snapshot()
            except Exception as bridge_error:
                failure["snapshot_error"] = str(bridge_error)
        report.write_text(json.dumps(failure, ensure_ascii=False, indent=2), encoding="utf-8")
        raise
    finally:
        # A self-test can run several Tk interpreters in this process.
        for timer in root.tk.splitlist(root.tk.call("after", "info")):
            root.tk.call("after", "cancel", timer)
        root.destroy()
