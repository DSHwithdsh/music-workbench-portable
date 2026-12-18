"""Exercise the installed window, its AppKit actions and its real catalogue renderer."""
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import traceback
from unittest.mock import patch

from apple_music_ui import AppleMusicApp


PAGES = ("discover", "library", "tags", "queue", "convert", "extensions", "settings")
PAGE_SYMBOLS = dict(zip(PAGES, ("magnifyingglass", "music.note.list", "tag", "arrow.down.circle", "waveform", "puzzlepiece.extension", "gearshape")))
QUEUE_SYMBOLS = {"queueStart": "arrow.down.circle.fill", "queueRetry": "arrow.clockwise", "queueMatch": "tag",
                 "queueReveal": "folder", "queueReports": "doc.text", "queueLog": "chevron.right", "queueCode": "key",
                 "queueScroll": "pause", "queueCopy": "doc.on.doc"}
CONTENT_ACTIONS = {
    "discover": ("下载选中曲目", "在 Apple Music 中打开"), "library": ("刷新曲库", "打开所在文件夹"),
    "tags": ("选择文件", "选择文件夹"), "convert": ("保存为自定义预设", "选择文件夹"),
    "settings": ("浏览…", "打开所在文件夹"),
}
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


@dataclass(frozen=True)
class ScreenTransform:
    left: float
    top: float
    sx: float
    sy: float

    def rect(self, left, top, right, bottom):
        return [round(self.left + left*self.sx), round(self.top + top*self.sy),
                round(self.left + right*self.sx), round(self.top + bottom*self.sy)]


def screen_transform(picture, badge, method, units):
    """Map top-left Tk units or AppKit content points onto the actual, shadowless PNG."""
    w, h = picture.width(), picture.height()
    if method == "windowserver":
        x, y, width, height = badge["window_frame_screen"]
        cx, cy, cw, ch = badge["content_frame_screen"]
        # NSScreen has a bottom-left origin; screencapture -l includes the
        # frame/title bar. Use independent axes (Brew Tk can scale its root).
        fx, fy = w / width, h / height
        return ScreenTransform((cx-x)*fx, (y+height-cy-ch)*fy, cw*fx/units[0], ch*fy/units[1])
    return ScreenTransform(0, 0, w/units[0], h/units[1])


def service_badge_evidence(picture, badge, method):
    x, y, width, height = badge["content_frame"]
    w, h = picture.width(), picture.height()
    position = screen_transform(picture, badge, method, badge["content_size"])
    left, top, right, bottom = position.rect(x + 3, y + 3, x + width - 3, y + height - 3)
    assert 0 <= left < right <= w and 0 <= top < bottom <= h, (badge, w, h)
    step = max(1, round(position.sx))
    pixels = [picture.get(ix, iy) for iy in range(top, bottom, step) for ix in range(left, right, step)]
    green = [p for p in pixels if p[1] > p[0] + 8 and p[1] > p[2] + 4]
    def matches(target):
        return sum(max(abs(a - b) for a, b in zip(p, target)) <= 40 for p in green)
    ink, fill = matches(badge["foreground"]), matches(badge["background"])
    assert ink >= 5 and fill >= max(20, len(pixels) // 12), (badge, ink, fill, len(pixels))
    return {"state": badge["state"], "text": badge["text"], "symbol": badge["symbol"],
            "foreground": badge["foreground"], "background": badge["background"],
            "crop_pixels": [left, top, right, bottom], "green_ink_samples": ink, "green_fill_samples": fill}


def radio_ink(picture, rect, size):
    """Measure the live selected radio indicator and the title separately, in points."""
    left, top, right, bottom = rect
    assert 0 <= left < right <= picture.width() and 0 <= top < bottom <= picture.height(), rect
    sx, sy = (right-left)/size[0], (bottom-top)/size[1]
    colors = Counter()
    pixels = []
    for x in range(left, right):
        for y in range(top, bottom):
            if not picture.transparency_get(x, y):
                rgb = picture.get(x, y)[:3]
                colors[rgb] += 1
                pixels.append(((x-left+.5)/sx, (y-top+.5)/sy, rgb))
    assert len(colors) > 8, ("radio is transparent or empty", rect, colors.most_common(4))
    background = colors.most_common(1)[0][0]
    regions = {"indicator": [], "title": []}
    for px, py, rgb in pixels:
        if max(abs(a-b) for a, b in zip(rgb, background)) < 54:
            continue
        regions["indicator" if px < 19 else "title"].append((px, py))
    result = {}
    for key, ink in regions.items():
        assert ink, (key, rect, background)
        xx, yy = zip(*ink)
        bounds = [round(min(xx), 2), round(min(yy), 2), round(max(xx), 2), round(max(yy), 2)]
        area = len(ink)/(sx*sy)
        assert area >= (36 if key == "indicator" else 55), (key, bounds, area)
        assert bounds[2]-bounds[0] >= (8 if key == "indicator" else 38) and bounds[3]-bounds[1] >= 5, (key, bounds)
        result[key] = {"bounds_pt": bounds, "area_pt2": round(area, 2)}
    return result


def row_colors(picture, rect):
    """Measure the background and repeated, highest-contrast ink in a rendered cell."""
    left, top, right, bottom = rect
    assert 0 <= left < right <= picture.width() and 0 <= top < bottom <= picture.height(), rect
    pixels = Counter(picture.get(x, y) for x in range(left, right) for y in range(top, bottom))
    background, _ = pixels.most_common(1)[0]

    def luminance(rgb):
        srgb = [x / 255 for x in rgb]
        linear = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in srgb]
        return sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))

    base = luminance(background)
    def contrast(rgb):
        light = luminance(rgb)
        return (max(base, light) + .05) / (min(base, light) + .05)

    # Isolated antialiasing noise must not qualify an otherwise blank table.
    foreground = max((rgb for rgb, count in pixels.items() if count >= 4), key=contrast)
    ratio = contrast(foreground)
    assert ratio >= 4.5, (rect, foreground, background, round(ratio, 2))
    return {"foreground": foreground, "background": background, "contrast": round(ratio, 2), "crop_pixels": rect}


def status_ink_evidence(picture, cell, colors, point_scale):
    """Reject an ellipsis or a shortened status even when its dots have strong contrast."""
    left, top, right, bottom = colors["crop_pixels"]
    background, foreground = colors["background"], colors["foreground"]
    threshold = max(16, .30 * max(abs(a-b) for a, b in zip(foreground, background)))
    ink = [(x, y) for x in range(left, right) for y in range(top, bottom)
           if max(abs(a-b) for a, b in zip(picture.get(x, y), background)) >= threshold]
    assert ink, (cell["text"], "empty status")
    width = (max(x for x,y in ink) - min(x for x,y in ink) + 1) / point_scale
    height = (max(y for x,y in ink) - min(y for x,y in ink) + 1) / point_scale
    natural = cell["natural_text_width"]
    drawing = cell["text_drawing_width"]
    metrics = {"text": cell["text"], "natural_width_pt": natural, "drawing_width_pt": drawing,
               "ink_width_pt": round(width, 2), "ink_height_pt": round(height, 2)}
    assert cell["text_fits"] and drawing >= natural + 1, metrics
    # The two Chinese fixture strings fill their advance widths except for
    # side bearings. The literal ellipsis on both 26 and 27 occupied only 10×2 pt.
    assert width >= natural - max(4, natural * .07) and height >= 7, metrics
    return metrics


def product_row_evidence(root, picture, badge, method, table):
    snapshot, ids = table
    assert snapshot["visible"] and snapshot["view"] == "results", snapshot
    positions = {col["id"]: i for i, col in enumerate(snapshot["columns"])}
    native_rows = {item["id"]: item for item in snapshot["rows"]}
    units = [root.winfo_width(), root.winfo_height()]
    position = screen_transform(picture, badge, method, units)
    native_position = screen_transform(picture, badge, method, badge["content_size"])
    evidence = []
    for iid in ids:
        row = native_rows[iid]
        cells = {}
        for col in ("file", "status"):
            cell = row["cells"][positions[col]]
            x, y, w, h = cell["text_frame"]
            assert cell["visible"] and w > 8 and h > 8, (row, col)
            # Exclude the status icon, separators and selection outline. We
            # specifically want the NSCell's text contrast against its row.
            rect = position.rect(x + 1, y + 1, x + w - 1, y + h - 1)
            try:
                cells[col] = row_colors(picture, rect)
                if col == "status":
                    cells[col]["full_status"] = status_ink_evidence(picture, cell, cells[col], native_position.sx)
            except AssertionError as exc:
                raise AssertionError({"row": iid, "column": col, "text": cell["text"],
                    "selected": iid in snapshot["selected"], "cell": cell, "crop_pixels": rect,
                    "tk_units": units, "appkit_units": badge["content_size"], "transform": vars(position),
                    "window_frame_screen": badge.get("window_frame_screen"),
                    "content_frame_screen": badge.get("content_frame_screen"),
                    "pixels": [picture.width(), picture.height()], "error": str(exc)}) from exc
        evidence.append({"title": row["values"][positions["file"]], "status": row["values"][positions["status"]],
                         "selected": iid in snapshot["selected"], "cells": cells})
    assert [r["selected"] for r in evidence] == [True, False], evidence
    a, b = [r["cells"]["file"]["background"] for r in evidence]
    assert max(abs(x - y) for x, y in zip(a, b)) >= 12, f"Selection invisible: {evidence}"
    return evidence


def button_ink_evidence(root, picture, badge, method, button):
    x = button.winfo_rootx() - root.winfo_rootx()
    y = button.winfo_rooty() - root.winfo_rooty()
    w, h = button.winfo_width(), button.winfo_height()
    position = screen_transform(picture, badge, method, [root.winfo_width(), root.winfo_height()])
    # Use the center of the ordinary Aqua push button, excluding its outline,
    # shadow and the application background outside the actual rounded bezel.
    rect = position.rect(x+8, y+.38*h, x+w-8, y+.66*h)
    assert not button.instate(["disabled"]), button
    assert not str(button.cget("style")).endswith("Accent.TButton") and str(button.cget("default")) != "active"
    return dict(row_colors(picture, rect), label=str(button.cget("text")))


def exterior_evidence(root, picture, badge, method, widget):
    """Compare a push button's outer margin to uncovered parent pixels in the same PNG."""
    rx, ry = root.winfo_rootx(), root.winfo_rooty()
    x, y = widget.winfo_rootx() - rx, widget.winfo_rooty() - ry
    w, h = widget.winfo_width(), widget.winfo_height()
    position = screen_transform(picture, badge, method, [root.winfo_width(), root.winfo_height()])
    rect = position.rect(x, y, x+w, y+h)

    def pixel(a, b):
        return picture.get(int(position.left + a*position.sx), int(position.top + b*position.sy))

    parents = []
    parent = widget.master
    while parent:
        parents.append(parent)
        parent = parent.master
    nearby = []
    for fraction in (.12, .32, .5, .68, .88):
        for a, b in ((x + fraction*w, y-2), (x + fraction*w, y+h+1),
                     (x-2, y + fraction*h), (x+w+1, y + fraction*h)):
            a, b = int(a), int(b)
            if 0 <= a < root.winfo_width() and 0 <= b < root.winfo_height():
                hit = root.winfo_containing(rx + a, ry + b)
                if hit in parents:
                    nearby.append((parents.index(hit), pixel(a, b)))
    assert nearby, (str(widget), "could not sample exposed parent", rect)
    nearest = min(rank for rank, rgb in nearby)
    background = Counter(rgb for rank, rgb in nearby if rank == nearest).most_common(1)[0][0]
    checks = []
    # Native focus and default rings trace the rounded bezel. A solid strip
    # across the *widget rectangle*, outside the bezel, is the reported defect.
    for edge, iy in (("top", y+1), ("bottom", y+h-2)):
        strip = [pixel(x + round(t*(w-1)), iy) for t in (.02, .08, .18, .3, .42, .58, .7, .82, .92, .98)]
        color, count = Counter(strip).most_common(1)[0]
        delta = max(abs(a-b) for a, b in zip(background, color))
        checks.append({"edge": edge, "rgb": color, "delta": delta, "samples_agree": count})
        assert not (count >= 8 and delta > 3), (widget.cget("text"), edge, rect, color, background, count)
    label, style = str(widget.cget("text")), str(widget.cget("style"))
    enabled = not widget.instate(["disabled"])
    result = {"label": label, "style": style, "enabled": enabled, "parent_rgb": background,
              "rect_pixels": rect, "exterior": checks}
    if enabled and getattr(widget, "_mw_symbol", None):
        from mac_button_alignment import glyph_alignment
        result["alignment"] = glyph_alignment(picture, rect, scale=position.sx, label=label,
                                              symbol=widget._mw_symbol, primary=style.endswith("Accent.TButton"))
    return result


def link_editor_evidence(root, picture, badge, method, editor):
    assert editor["class"] == "NSTextView" and editor["visible"] and not editor["placeholder_visible"], editor
    lines = editor["text"].splitlines()
    frames = editor["line_frames"]
    assert len(lines) == 2 and len(frames) >= 2 and all(line.startswith("https://music.apple.com/") for line in lines)
    position = screen_transform(picture, badge, method, [root.winfo_width(), root.winfo_height()])
    sampled = []
    for line, frame in zip(lines, frames):
        x, y, w, h = frame
        assert w > 60 and h > 6, (frame, line)
        rect = position.rect(x+2, y+1, x+w-2, y+h-1)
        colors = row_colors(picture, rect)
        sampled.append(dict(colors, text=line, frame=frame))
    assert sampled[0]["crop_pixels"][3] <= sampled[1]["crop_pixels"][1] + 1, sampled
    return {"class": editor["class"], "scroll_class": editor["scroll_class"], "frame": editor["frame"], "lines": sampled}


def raster_evidence(root, path, badge, method, table=None, button=None, audit=(), editor=None, *, ready=True):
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
    result = {"file": path.name, "pixels": [w, h], "colors_sampled": colors, "content_luma": round(brightness, 1),
              "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    if ready:
        result["service_badge"] = service_badge_evidence(picture, badge, method)
    result["capture_geometry"] = {"tk_units": [root.winfo_width(), root.winfo_height()],
                                  "appkit_units": badge["content_size"], "window_frame_screen": badge["window_frame_screen"],
                                  "content_frame_screen": badge["content_frame_screen"]}
    if table:
        result["product_rows"] = product_row_evidence(root, picture, badge, method, table)
    if editor is not None:
        result["link_editor"] = link_editor_evidence(root, picture, badge, method, editor)
    if button is not None:
        result["ordinary_button"] = button_ink_evidence(root, picture, badge, method, button)
    if audit:
        result["button_edges"] = [exterior_evidence(root, picture, badge, method, widget) for widget in audit]
    return result


def capture(root, bridge, path, table=None, button=None, audit=(), *, ready=True):
    errors = []
    state = bridge.snapshot()
    # The app's own view cache can capture its window without Screen Recording access.
    # Use the WindowServer compositor when that cache cannot draw the hosted Tk view.
    for method in ("appkit", "windowserver"):
        try:
            root.update_idletasks()
            if method == "appkit":
                assert bridge.capture_png(path), "AppKit bitmap capture failed"
            else:
                subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-t", "png",
                                "-l", str(state["window_number"]), str(path)], check=True,
                               capture_output=True, timeout=10)
            # The cache/display pass can finish an Auto Layout cycle. Inspect
            # the same post-display native frames that the PNG actually drew.
            state = bridge.snapshot()
            native_rows = (state["table"], table) if table else None
            editor = state["link_editor"] if native_rows else None
            return dict(raster_evidence(root, path, state["service_badge"], method, native_rows, button, audit, editor, ready=ready), method=method,
                        appearance="dark" if state["dark"] else "light",
                        page=state["selected"], window_points=[root.winfo_width(), root.winfo_height()])
        except (AssertionError, OSError, tk.TclError, subprocess.SubprocessError) as exc:
            errors.append(f"{method}: {exc}")
    raise AssertionError(f"{path.name} did not capture the window: {' / '.join(errors)}")


def check_service_actions(app, bridge):
    """Simulate each observed port status; route native clicks through the actual controller."""
    states = []
    for state, readings, title, action_icon, badge_icon in (
        ("unknown", None, "一键准备下载环境", "shippingbox", "questionmark.circle"),
        ("offline", (False, False), "打开解密服务", "terminal", "stop.circle"),
        ("partial", (True, False), "查看服务状态", "info.circle", "exclamationmark.triangle.fill"),
        ("ready", (True, True), "查看服务状态", "info.circle", "checkmark.circle.fill"),
    ):
        if readings is None:
            app.service_state = "unknown"
            app.service.set("等待检查")
            app.set_service_environment_prepared(False)
        else:
            ports = dict(zip((10020, 20020), readings))
            with patch.object(app, "has_existing_service", return_value=True):
                app.show_service_ports(ports)
        bridge.sync()
        snapshot = bridge.snapshot()
        button = snapshot["buttons"]["prepare"]
        badge = snapshot["service_badge"]
        assert app.service_action_text.get() == title
        assert button["title"] == button["tooltip"] == button["accessibility_label"] == title, button
        assert button["symbol"] == action_icon and button["enabled"] and button["hit_test"], button
        assert badge["state"] == state and badge["symbol"] == badge_icon and badge["icon_visible"], badge
        assert badge["accessibility_label"] and badge["accessibility_value"] == badge["text"] == app.service.get(), badge
        red, green, blue = badge["foreground"]
        if state == "ready":
            assert green > red and green > blue, badge
        elif state == "partial":
            assert red > green > blue, badge
        else:
            assert max(red, green, blue) - min(red, green, blue) <= 16, badge
        with (patch.object(app, "open_service") as launch, patch("mac_service_window.show_status") as details):
            assert bridge.press("prepare")
            wait_for(app.root, lambda: launch.called or details.called, f"Missing action for {title}")
            if state in ("partial", "ready"):
                details.assert_called_once_with(app.root, port_state=ports)
                launch.assert_not_called()
            else:
                launch.assert_called_once_with()
                details.assert_not_called()
        states.append({"state": state, "title": title, "symbol": action_icon, "badge_symbol": badge_icon,
                       "foreground": badge["foreground"], "background": badge["background"]})

    app.service_button.state(["disabled"])
    try:
        bridge.sync()
        assert not bridge.snapshot()["buttons"]["prepare"]["enabled"]
        assert not bridge.press("prepare")
    finally:
        app.service_button.state(["!disabled"])
        bridge.sync()
    return states


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def content_button(app, page, label):
    for widget in descendants(app.pages[page]):
        if isinstance(widget, ttk.Button) and widget.winfo_viewable() and str(widget.cget("text")) == label:
            return widget
    raise AssertionError(f"Visible button missing on {page}: {label}")


def audit_buttons(app, page):
    labels = CONTENT_ACTIONS[page]
    if page == "discover":
        return [app.album_download_button, content_button(app, page, labels[1]), app.stop_button]
    controls = [content_button(app, page, label) for label in labels]
    if page == "settings":
        controls.append(app.save_button)
    if page == "convert":
        controls.append(app.convert_button)
    return controls


def content_action_geometry(app, page):
    root = app.root
    evidence = []
    for label in CONTENT_ACTIONS[page]:
        widget = content_button(app, page, label)
        size = [widget.winfo_width(), widget.winfo_height()]
        natural = [widget.winfo_reqwidth(), widget.winfo_reqheight()]
        x, y = widget.winfo_rootx() - root.winfo_rootx(), widget.winfo_rooty() - root.winfo_rooty()
        geometry = {"label": label, "symbol": getattr(widget, "_mw_symbol", None), "frame": [x, y, *size],
                    "requested": natural}
        assert geometry["symbol"] and all(s >= n - 1 for s, n in zip(size, natural)), (page, geometry)
        assert 0 <= x and x + size[0] <= root.winfo_width() + 1, (page, geometry)
        # Canvas pages can map widgets outside their scrollport. Test actions
        # whose center genuinely belongs to the visible widget.
        hit = root.winfo_containing(widget.winfo_rootx() + size[0] // 2, widget.winfo_rooty() + size[1] // 2)
        assert hit == widget, (page, geometry, hit)
        evidence.append(geometry)
    return {"window_points": [root.winfo_width(), root.winfo_height()], "buttons": evidence}


def page_symbol_evidence(app, page):
    headings, buttons = [], []
    for widget in descendants(app.pages[page]):
        symbol = getattr(widget, "_mw_symbol", None)
        if not symbol or not widget.winfo_viewable():
            continue
        if not isinstance(widget, (ttk.Label, ttk.Button)):
            continue
        images = widget.tk.splitlist(widget.cget("image"))
        assert images, (page, widget, symbol)
        image = str(images[0])
        size = [int(widget.tk.call("image", axis, image)) for axis in ("width", "height")]
        assert min(size) > 0, (page, symbol, size)
        item = {"symbol": symbol, "label": str(widget.cget("text")), "size": size}
        if isinstance(widget, ttk.Button):
            buttons.append(item)
        elif str(widget.cget("style")) == "Heading.TLabel":
            headings.append(item)
    assert any(x["symbol"] == PAGE_SYMBOLS[page] for x in headings), (page, headings)
    assert page == "queue" or buttons, (page, "no visible content button has an SF Symbol")
    result = {"headings": headings, "buttons": buttons}
    if page in CONTENT_ACTIONS:
        result["regular"] = content_action_geometry(app, page)
    return result


def check_queue_actions(app):
    root, bridge = app.root, app.native_glass
    queue_state = lambda: bridge.snapshot()["queue"]
    assert bridge.press("queue")
    wait_for(root, lambda: app.current_page == "queue" and
             all(queue_state()["groups"][k]["visible"] for k in ("toolbar", "sections", "logs")),
             "The native task controls did not appear")
    assert all(not row.winfo_ismapped() for row in app.queue_native_fallbacks)
    state = queue_state()
    for key, name in QUEUE_SYMBOLS.items():
        button = state["buttons"][key]
        assert button["class"] == "NSButton" and button["symbol"] == name, (key, button)
        assert button["visible"] and button["title"] and button["accessibility_label"] and button["tooltip"], (key, button)
        assert button["enabled"] == (not app.queue_action_buttons[key].instate(["disabled"])), (key, button)
        if button["enabled"]:
            group = "logs" if key in ("queueCode", "queueLog", "queueScroll", "queueCopy") else "toolbar"
            check_controls(state["buttons"], [key], state["groups"][group]["frame"])
    seg = state["segments"]
    assert seg["class"] == "NSSegmentedControl" and seg["visible"] and seg["hit_test"] and seg["enabled"], seg
    assert seg["labels"] == [str(app.queue_tabs.tab(i, "text")) for i in range(2)], seg
    assert seg["symbols"] == ["list.bullet", "music.note.list"], seg
    assert not state["buttons"]["queueRetry"]["enabled"] and not bridge.press("queueRetry"), state["buttons"]

    # Substitute the command payload. AppKit, the dispatch bridge and the
    # original ttk.Button.invoke() still run, without any file or service I/O.
    calls = []
    for key in QUEUE_SYMBOLS:
        if key == "queueLog":
            continue
        button = app.queue_action_buttons[key]
        previous, disabled = button.cget("command"), button.instate(["disabled"])
        try:
            button.configure(command=lambda k=key: calls.append(k))
            button.state(["!disabled"])
            bridge.sync()
            assert bridge.press(key), (key, queue_state()["buttons"][key])
            wait_for(root, lambda: calls and calls[-1] == key, f"Missing task action {key}")
        finally:
            button.configure(command=previous)
            if disabled:
                button.state(["disabled"])
            bridge.sync()
    assert calls == [k for k in QUEUE_SYMBOLS if k != "queueLog"], calls
    panel = state["log_panel"]
    assert panel["native"] and panel["visible"] and not panel["editable"] and panel["label"] == "任务日志", panel
    assert panel["frame"][3] > 0 and all(state["buttons"][key]["frame"][1] + state["buttons"][key]["frame"][3]
                                        <= panel["frame"][1] for key in ("queueScroll", "queueCopy"))
    assert bridge.press("queueScroll")
    wait_for(root, lambda: queue_state()["log_panel"]["paused"], "Pause did not reach AppKit")
    assert queue_state()["buttons"]["queueScroll"]["symbol"] == "play"
    app.append_log("已完成任务，日志可复制。")
    bridge.sync()
    assert queue_state()["log_panel"]["length"] > panel["length"]
    with patch.object(app, "copy_lines") as copy:
        assert bridge.press("queueCopy")
        wait_for(root, lambda: copy.called, "Task log copy did not reach the controller")
        copy.assert_called_once_with((app.log_view.get("1.0", "end-1c"),), "已复制任务日志")
    app.append_service_log("服务日志测试")
    for expanded in (True, False):
        assert bridge.press("queueLog")
        wait_for(root, lambda: queue_state()["log_expanded"] == expanded, f"Service log did not toggle to {expanded}")
        assert not app.service_log.frame.winfo_ismapped() and not app.log_view.frame.winfo_ismapped()
        current = queue_state()
        assert current["log_panel"]["label"] == ("服务日志" if expanded else "任务日志"), current
        assert current["log_panel"]["visible"] and current["log_panel"]["length"]
        assert all(current["buttons"][key]["visible"] != expanded for key in ("queueScroll", "queueCopy"))
        assert queue_state()["buttons"]["queueLog"]["symbol"] == ("chevron.down" if expanded else "chevron.right")
    assert bridge.press("queueScroll")
    wait_for(root, lambda: not queue_state()["log_panel"]["paused"], "Resume did not reach AppKit")
    for key, index, widget in (("queueResults", 1, app.tree), ("queueDownloads", 0, app.queue_tree),
                               ("queueResults", 1, app.tree)):
        assert bridge.press(key)
        table_view = "results" if index else "downloads"
        wait_for(root, lambda: app.queue_tabs.index("current") == index and widget.master.winfo_ismapped() and
                 queue_state()["segments"]["selected"] == index and bridge.snapshot()["table"]["visible"] and
                 bridge.snapshot()["table"]["view"] == table_view, f"Native segmented control failed {key}")
        assert not widget.winfo_ismapped(), (key, "fallback tree still mapped")
    return {"buttons": state["buttons"], "segments": state["segments"], "groups": state["groups"],
            "routed_actions": calls + ["queueLog", "queueDownloads", "queueResults"], "disabled_retry_blocked": True}


def check_link_editor(app):
    root, bridge = app.root, app.native_glass
    snapshot = lambda: bridge.snapshot()["link_editor"]
    press = bridge.links.press
    model = lambda: app.links.get("1.0", "end-1c")
    assert bridge.press("queueDownloads")
    wait_for(root, lambda: snapshot()["visible"] and snapshot()["hit_test"] and
             bridge.snapshot()["table"]["view"] == "downloads", "The AppKit link editor did not appear")
    empty = snapshot()
    assert empty["class"] == "NSTextView" and empty["scroll_class"] == "NSScrollView", empty
    assert empty["editable"] and empty["wraps"] and empty["allows_undo"] and empty["accessibility_label"], empty
    assert not empty["rich_text"] and not empty["automatic_link_detection"], empty
    assert empty["text"] == model() == "" and empty["placeholder"] and empty["placeholder_visible"], empty
    assert empty["border"] == "none" and not empty["overflow"] and not empty["scroller_visible"], empty
    toolbar = bridge.snapshot()["queue"]["groups"]["toolbar"]["frame"]
    assert all(abs(empty["frame"][i] - toolbar[i]) <= 1 for i in (0, 2)), (empty["frame"], toolbar)
    assert not app.links.winfo_ismapped() and not app.links.frame.winfo_ismapped()
    assert press("focus")
    wait_for(root, lambda: snapshot()["focused"], "The native text view did not become first responder")
    assert press("insert", "試聴")
    wait_for(root, lambda: snapshot()["text"] == model() == "試聴" and not snapshot()["placeholder_visible"],
             "Native typing did not update the existing text model")

    urls = ["https://music.apple.com/gb/album/夜の歌/101?i=11", "https://music.apple.com/gb/song/海辺/102"]
    pasted = urls[0] + "\n\n" + urls[1] + "\n" + urls[0]
    assert press("selectAll") and press("paste", pasted)  # Isolated AppKit pasteboard, no user's clipboard access.
    wait_for(root, lambda: snapshot()["text"] == model() == pasted and
             all(app.queue_rows.get(u, {}).get("status") == "等待中" for u in urls),
             "Pasting Unicode, blank lines and duplicate URLs did not preserve the text and preview both URLs")
    table = bridge.snapshot
    wait_for(root, lambda: [row["id"] for row in table()["table"]["rows"] if row["id"] in urls] == urls,
             "Link input did not reach the real parser and native download queue in order")
    assert press("undo")
    wait_for(root, lambda: snapshot()["text"] == model() == "試聴" and all(u not in app.queue_rows for u in urls),
             "A native undo did not restore the pre-paste text and queue")
    assert press("redo")
    wait_for(root, lambda: snapshot()["text"] == model() == pasted and all(u in app.queue_rows for u in urls),
             "A native redo did not restore the exact pasted text and its queue")
    # Invalid text and overflow exercise the editor only; no downloads are run.
    long_text = "\n".join(f"试听草稿 {number}" for number in range(18))
    assert press("selectAll") and press("insert", long_text)
    wait_for(root, lambda: snapshot()["text"] == model() == long_text and snapshot()["overflow"] and
             snapshot()["scroll_range"] > 1 and (snapshot()["scroller_visible"] or snapshot()["scroll_offset"] > 0)
             and all(u not in app.queue_rows for u in urls),
             "A long edit did not scroll or clear invalid queue previews")
    overflow = snapshot()
    assert overflow["vertical_scroller"], overflow
    assert press("selectAll") and press("deleteBackward")
    wait_for(root, lambda: snapshot()["text"] == model() == "" and snapshot()["placeholder_visible"] and
             not snapshot()["overflow"] and not snapshot()["scroller_visible"], "Clearing did not restore the empty editor")

    assert bridge.press("discover")
    wait_for(root, lambda: app.current_page == "discover" and not snapshot()["visible"], "Link editor remained over discovery")
    assert not press("focus") and not press("insert", "hidden")
    item_ids = app.catalog_tree.get_children()[:2]
    assert len(item_ids) == 2
    app.catalog_tree.selection_set(item_ids)
    selected = [f"https://music.apple.com/gb/album/id/100?i={n}" for n in (101, 102)]
    with patch.object(app, "start_download") as start:
        app.download_tracks()  # Use the normal discovery → queue_links path up to the download boundary.
        start.assert_called_once_with(selected)
    expected = "\n".join(selected)
    assert model() == expected, model()
    assert bridge.press("queue")
    wait_for(root, lambda: snapshot()["visible"] and snapshot()["text"] == expected and
             all(u in app.queue_rows for u in expected.splitlines()), "Catalogue links did not reappear in the native editor")
    short = snapshot()
    assert not short["placeholder_visible"] and not short["overflow"] and not short["scroller_visible"], short
    return {"class": empty["class"], "scroll_class": empty["scroll_class"], "border": empty["border"],
            "accessibility_label": empty["accessibility_label"], "placeholder": empty["placeholder"],
            "plain_text": not empty["rich_text"], "focused_keyboard_input": True, "multiline_paste": True,
            "native_paste_undo_redo": True,
            "preserved_blank_line_and_unicode": True, "deduplicated_preview_count": len(urls),
            "overflow_scroll_range": overflow["scroll_range"], "overflow_scroll_offset": overflow["scroll_offset"],
            "overflow_scroller_visible": overflow["scroller_visible"], "scroller_hidden_when_short": True,
            "native_clear_restored_placeholder": True, "catalog_to_editor": True, "hidden_on_discovery": True,
            "single_visible_editor": True, "screenshot_text": expected}


def check_task_table(app, view, ids):
    root, bridge = app.root, app.native_glass
    downloads = view == "downloads"
    tree = app.queue_tree if downloads else app.tree
    menu = app.queue_menu if downloads else app.result_menu
    detail = "queue_detail_by_id" if downloads else "show_result_by_id"
    native = lambda: bridge.snapshot()["table"]
    press = bridge.tables.press
    assert bridge.press("queueDownloads" if downloads else "queueResults")
    wait_for(root, lambda: native()["visible"] and native()["view"] == view and
             all(i in {r["id"] for r in native()["rows"]} for i in ids), f"Native {view} rows missing")
    state = native()
    assert state["class"] == "NSTableView" and state["scroll_class"] == "NSScrollView", state
    assert state["scroll_implementation"] == "MWTableScroll", state
    assert state["visible"] and state["hit_test"] and state["vertical_scroller"], state
    assert not tree.winfo_ismapped() and tree.master.winfo_ismapped(), view
    keys = list(tree["columns"])
    assert [c["id"] for c in state["columns"]] == keys, state["columns"]
    assert [c["title"] for c in state["columns"]] == [tree.heading(k, "text") for k in keys]
    rows = {r["id"]: r["values"] for r in state["rows"]}
    assert all(rows[i] == [str(v) for v in tree.item(i, "values")] for i in ids), (view, rows)
    if downloads:
        app.update_queue_row(dict(url=ids[0], progress=100, status="完成"))
        wait_for(root, lambda: any(r["id"] == ids[0] and r["values"][2:4] == ["100%", "完成"]
                                   and r["cells"][2]["progress"] == 100.0
                                   for r in native()["rows"]), "A live download update did not reach NSTableView")

    def selected(*expected):
        return set(native()["selected"]) == set(tree.selection()) == set(expected)

    first, second = ids
    tree.selection_set(second)
    tree.focus(second)
    wait_for(root, lambda: selected(second), f"Programmatic {view} selection failed")
    assert press({"type": "selection", "id": first})
    wait_for(root, lambda: selected(first), f"Mouse selection mismatch in {view}")
    assert press({"type": "selection", "id": second, "extend": True})
    wait_for(root, lambda: selected(first, second), f"Multiple selection mismatch in {view}")
    assert press({"type": "selection", "id": first})
    wait_for(root, lambda: selected(first), f"First {view} row did not reselect")
    assert press({"type": "key", "key": "down"})
    wait_for(root, lambda: selected(second), f"Arrow key did not move the {view} selection")
    with patch.object(app, detail) as show:
        assert press({"type": "key", "key": "return"})
        wait_for(root, lambda: show.call_count == 1, f"Return did not open {view} details")
        assert show.call_args.args[0] == second, show.call_args
        assert press({"type": "double", "id": first})
        wait_for(root, lambda: show.call_count == 2 and selected(first), f"Double click did not open {view} details")
        assert show.call_args.args[0] == first, show.call_args
    with patch.object(menu, "tk_popup") as popup:
        assert press({"type": "context", "id": second})
        wait_for(root, lambda: popup.called and selected(second), f"Missing existing {view} menu on right click")
        popup.assert_called_once()
        if downloads:
            assert str(menu.entrycget(1, "state")) == "normal", "Failed download row has no Retry action"
    sort_verified = False
    if downloads:
        def sample_order():
            return [row["id"] for row in native()["rows"] if row["id"] in ids]

        # Exercise the AppKit header delegate, not global pointer events.
        assert press({"type": "sortHeader", "column": "progress"})
        wait_for(root, lambda: sample_order() == [second, first] and selected(second),
                 "Ascending progress sort did not preserve selected ID")
        assert press({"type": "sortHeader", "column": "progress"})
        wait_for(root, lambda: sample_order() == [first, second] and selected(second),
                 "Descending progress sort did not preserve selected ID")
        # Descending order should react to an incremental update, not only a click.
        app.update_queue_row(dict(url=first, progress=20, status="下载中"))
        app.update_queue_row(dict(url=second, progress=50))
        wait_for(root, lambda: sample_order() == [second, first] and selected(second),
                 "A progress update did not reorder the sorted table")
        assert bridge.press("queueResults")
        wait_for(root, lambda: native()["view"] == "results", "Could not switch to the results table")
        assert bridge.press("queueDownloads")
        wait_for(root, lambda: native()["view"] == view and sample_order() == [second, first] and selected(second),
                 "Returning to downloads did not restore sort and selection")
        app.update_queue_row(dict(url=first, progress=100, status="完成"))
        app.update_queue_row(dict(url=second, progress=0))
        sort_verified = True
    return {"class": state["class"], "scroll_class": state["scroll_class"], "columns": state["columns"],
            "visible": state["visible"], "hit_test": state["hit_test"], "vertical_scroller": state["vertical_scroller"],
            "sample_rows": len(ids), "programmatic_selection": True, "multi_selection": True, "arrow_key": True,
            "return_key": True, "double_click": True, "context_menu": True,
            "progress_sort_delegate": sort_verified if downloads else None}


def capture_task_rows(app, report):
    root, bridge, tree = app.root, app.native_glass, app.tree
    samples = (("01 前奏曲.flac", "flac", "完成", "无损转码校验通过"),
               ("02 赋格.m4a", "aac", "已验证并跳过", "已有文件通过校验"))
    before = set(tree.get_children())
    app.events.put(("total", 2))
    for title, preset, status, detail in samples:
        app.events.put(("result", dict(source=title, preset=preset, status=status, detail=detail)))
    wait_for(root, lambda: len(set(tree.get_children()) - before) == 2, "Sample product rows did not render")
    rows = [row for row in tree.get_children() if row not in before]
    downloads = []
    for ident, title, progress, status in (("100", "前奏曲", 45, "下载中"), ("101", "赋格", 0, "失败")):
        url = f"https://music.apple.com/gb/song/{ident}"
        downloads.append(url)
        app.update_queue_row(dict(url=url, title=title, quality="ALAC", progress=progress, status=status))
    tables = {"downloads": check_task_table(app, "downloads", downloads),
              "results": check_task_table(app, "results", rows)}
    assert bridge.tables.press({"type": "selection", "id": rows[0]})
    wait_for(root, lambda: tree.selection() == (rows[0],) and bridge.snapshot()["table"]["selected"] == [rows[0]],
             "First product row must be visibly selected for captures")
    pictures = {}
    for mode in ("light", "dark"):
        assert bridge.set_appearance(mode)
        wait_for(root, lambda: bridge.snapshot()["dark"] == (mode == "dark"), f"Missing {mode} appearance")
        settled = tk.BooleanVar(root)
        root.after(500, lambda: settled.set(True))
        root.wait_variable(settled)
        pictures[mode] = capture(root, bridge, report.with_name(f"{report.stem}-queue-{mode}.png"), rows)
        from mac_button_alignment import glyph_alignment
        picture = tk.PhotoImage(master=root, file=str(report.parent / pictures[mode]["file"]))
        queue = bridge.snapshot()["queue"]
        badge = bridge.snapshot()["service_badge"]
        method = pictures[mode]["method"]
        native = screen_transform(picture, badge, method, badge["content_size"])
        logical = screen_transform(picture, badge, method, [root.winfo_width(), root.winfo_height()])
        checks = []
        for key in ("queueStart", "queueReports"):
            control = queue["buttons"][key]
            gx, gy = queue["groups"]["toolbar"]["frame"][:2]
            bx, by, bw, bh = control["frame"]
            host = ScreenTransform(logical.left + gx*logical.sx, logical.top + gy*logical.sy, native.sx, native.sy)
            px = host.rect(bx, by, bx+bw, by+bh)
            checks.append(glyph_alignment(picture, px, scale=native.sx, label=control["title"], symbol=control["symbol"],
                                          primary=key == "queueStart", button_class="NSButton"))
        pictures[mode]["native_button_alignment"] = checks
    def plain_background(image):
        return sum(image["product_rows"][1]["cells"]["file"]["background"]) / 3
    assert plain_background(pictures["light"]) - plain_background(pictures["dark"]) > 50, pictures
    return pictures, tables


def check_native(app, report):
    root, bridge = app.root, app.native_glass
    snapshot = bridge.snapshot
    state = snapshot()
    assert state["material"] == "NSGlassEffectView" and state["window_number"] > 0, state
    assert state["search"]["material"] == "NSGlassEffectView", state["search"]
    assert not app.sidebar_fallback.winfo_ismapped() and not app.search_fallback.winfo_ismapped()
    assert set(app.pages) == set(PAGES), tuple(app.pages)
    page_symbols = {}
    for page in PAGES:
        assert bridge.press(page), page
        wait_for(root, lambda: app.current_page == page and app.pages[page].winfo_ismapped()
                 and snapshot()["selected"] == page, f"Native sidebar failed to show {page}")
        buttons = snapshot()["buttons"]
        assert [k for k in PAGES if buttons[k]["selected"]] == [page]
        assert all(not w.winfo_ismapped() for key, w in app.pages.items() if key != page)
        if page in ("queue", "extensions"):
            page_symbols[page] = page_symbol_evidence(app, page)
            if page == "extensions":
                ext = app.extensions
                assert not ext.worker and not ext.installing
                shots = {}
                for mode in ("light", "dark"):
                    assert bridge.set_appearance(mode)
                    root.update()
                    bridge.sync()
                    root.update_idletasks()
                    card = app.content_style.lookup("Card.TFrame", "background")
                    assert card == app.ui_colors["panel"]
                    for item in ext.actions.winfo_children():
                        assert item.winfo_viewable() and item.winfo_width() >= item.winfo_reqwidth() - 2
                    path = report.with_name(report.stem+"-extensions-"+mode+".png")
                    # Before any service checks the badge is neutral. Still verify
                    # the native sidebar and Tk panel, using WindowServer if the
                    # macOS 26 view cache omitted the glass content.
                    shots[mode] = capture(root, bridge, path, ready=False)
                    assert shots[mode]["page"] == page and shots[mode]["appearance"] == mode
                assert bridge.set_appearance("system")
                page_symbols[page]["screenshots"] = shots
        else:
            page_symbols[page] = {"sidebar_symbol": PAGE_SYMBOLS[page], "native_content": True}
    prepared, status = app.service_environment_prepared, app.service.get()
    service_state, readings = app.service_state, app.service_port_state
    service_actions = check_service_actions(app, bridge)
    with patch.object(app, "refresh_service") as refresh:
        assert bridge.press("refresh")
        wait_for(root, lambda: refresh.called, "Missing refresh action")
        refresh.assert_called_once_with()

    assert bridge.press("discover")
    wait_for(root, lambda: app.current_page == "discover" and bridge.discover.snapshot()["visible"]
             and bridge.discover.snapshot()["body_frame"][3] > 30, "Missing discovery viewport")
    for mode in ("light", "dark"):
        assert bridge.set_appearance(mode)
        wait_for(root, lambda: snapshot()["dark"] == (mode == "dark"), "Empty table appearance")
        assert bridge.capture_png(report.with_name(f"{report.stem}-discover-empty-{mode}.png"))
    assert bridge.set_appearance("system")
    empty = bridge.discover.snapshot()
    x, y, w, h = empty["empty_frame"]
    bx, by, bw, bh = empty["body_frame"]
    _, hy, _, hh = empty["header_frame"]
    assert empty["empty_text"] and not empty["rows"] and w > 0 and h > 0, empty
    assert bx <= x and x+w <= bx+bw and by <= y and y+h <= by+bh, empty
    assert abs(y+h/2 - by-bh/2) <= 1 and (hy+hh <= y or y+h <= hy), empty
    query = "巴赫"
    titles = ("前奏曲 · C 大调", "赋格 · C 小调", "咏叹调", "萨拉班德")
    songs = [{"kind": "song", "trackId": 101 + n, "collectionId": 100, "trackName": title,
              "artistName": "约翰·塞巴斯蒂安·巴赫", "collectionName": "键盘作品选",
              "trackTimeMillis": (146 + n * 23) * 1000, "primaryGenreName": "古典音乐"}
             for n, title in enumerate(titles)]
    art = tk.PhotoImage(master=root, width=640, height=640)
    art.put("#374f72", to=(0, 0, 640, 640))
    art.put("#aecde1", to=(80, 230, 560, 410))
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "cover.png"
        art.write(str(fixture), format="png")
        cover_source = fixture.read_bytes()
    # Substitute the catalogue and artwork download only; exercise real decoding and display.
    with (patch("apple_music_ui.lookup", return_value={"mode": "search", "country": "gb",
               "url": "", "items": songs}) as lookup,
          patch("music_catalog.fetch_artwork", return_value=cover_source) as fetched_art):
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
        wait_for(root, lambda: app.native_cover and min(bridge.discover.snapshot()["cover_pixels"]) >= 292,
                 "Discovery did not display Retina artwork from the large catalogue image")
        discovery_cover = bridge.discover.snapshot()["cover_pixels"]
        assert not bridge.discover.snapshot()["empty_text"]
        assert fetched_art.call_args.args[1] >= 292 and app.art_image is None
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
    assert bridge.discover.press("output", 0)
    wait_for(root, lambda: app.mode.get() == "both" and bridge.discover.snapshot()["radios"][0]["on"],
             "Could not select the radio used for Retina rendering checks")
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
        badge = state["service_badge"]
        assert badge["state"] == "ready" and badge["symbol"] == "checkmark.circle.fill" and badge["icon_visible"], badge
        assert badge["text"] == "下载服务已就绪"
        assert badge["label_width"] >= badge["text_width"] + 4, badge
        check_controls(state["buttons"], (*PAGES, "prepare", "refresh"), state["frame"])
        search = state["search"]
        check_controls(search["controls"], ("query", "type", "country", "search"), search["frame"])
        discovery = state["discover_page"]
        assert discovery["visible"] and discovery["footer_visible"] and discovery["table"] == "NSTableView"
        assert discovery["rows"] == len(songs) and len(discovery["menu"]) == 3
        assert discovery["open"]["hit_test"] and discovery["album"]["hit_test"], discovery
        assert not app.catalog_tree.winfo_ismapped()
        assert all(r["system_radio"] and r["hit_test"] for r in discovery["radios"]), discovery
        assert sum(r["on"] for r in discovery["radios"]) == 1
        x, _, width, _ = discovery["duration"]
        vx, _, vw, _ = discovery["visible_rect"]
        assert width >= 35 and vx + vw + 1 >= x + width, discovery
        images[layout] = capture(root, bridge, report.with_name(f"{report.stem}-{layout}.png"))
        images[layout]["radio_controls"] = discovery["radios"]
        images[layout]["duration_column"] = {"x": x, "width": width, "table_width": vw}
    # Map AppKit points in the footer onto the full-window PNG that was actually inspected.
    actual = tk.PhotoImage(master=root, file=str(report.with_name(images["compact"]["file"])))
    radio = discovery["radios"][0]
    assert radio["on"] and radio["id"] == "both"
    x, y, width, height = radio["frame"]
    fx, fy, _, _, rw, rh = bridge.discover.frames[1]
    cw, ch = badge["content_size"]
    x += fx*cw/rw
    y += fy*ch/rh
    transform = screen_transform(actual, badge, images["compact"]["method"], (cw, ch))
    region = transform.rect(x, y, x+width, y+height)
    reference = radio_ink(actual, region, (width, height))
    radio_samples = {}
    for scale in (1, 2):
        path = report.with_name(f"{report.stem}-native-radio-{scale}x.png")
        assert bridge.discover.radio_png(scale, path)
        sample = tk.PhotoImage(master=root, file=str(path))
        assert [sample.width(), sample.height()] == [round(width)*scale, round(height)*scale]
        ink = radio_ink(sample, [0, 0, sample.width(), sample.height()], (width, height))
        for element, expected in reference.items():
            bounds, area = ink[element]["bounds_pt"], ink[element]["area_pt2"]
            assert max(abs(a-b) for a,b in zip(bounds, expected["bounds_pt"])) < 3, (element, reference, ink)
            assert .62 <= area/expected["area_pt2"] <= 1.55, (element, reference, ink)
        radio_samples[str(scale)] = {"pixels": [sample.width(), sample.height()], "file": path.name,
                                     "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "ink": ink,
                                     "window_crop_pixels": region, "window_ink": reference}
        if scale == 2:
            split = sum(len({sample.get(x+dx, y+dy) for dx in (0, 1) for dy in (0, 1)}) > 1
                        for x in range(0, sample.width(), 2) for y in range(0, sample.height(), 2))
            assert split >= 20, ("2x radio lacks additional edge samples", split)
            radio_samples["2"]["subpixel_edges"] = split
    assert radio_samples["2"]["pixels"] == [2*n for n in radio_samples["1"]["pixels"]]
    for idx, mode in enumerate(("both", "flac", "aac", "none", "active")):
        assert bridge.discover.press("output", idx)
        wait_for(root, lambda: app.mode.get() == mode and bridge.discover.snapshot()["radios"][idx]["on"],
                 f"Native radio failed to select {mode}")
    assert bridge.discover.press("select", 1)
    wait_for(root, lambda: app.current_item == songs[1], "Native catalogue selection did not update the album header")
    with patch.object(app, "copy_lines") as copy:
        assert bridge.discover.press("copy")
        wait_for(root, lambda: copy.called, "Native catalogue context menu did not copy the link")
        assert len(copy.call_args.args[0]) == 1 and "102" in copy.call_args.args[0][0]
    assert images["light"]["window_points"][0] > images["compact"]["window_points"][0]
    assert images["light"]["content_luma"] - images["dark"]["content_luma"] > 35, images
    assert images["light"]["service_badge"]["foreground"] != images["dark"]["service_badge"]["foreground"]
    root.minsize(min_width, min_height)
    if stress:
        root.geometry(f"{min_width}x{min_height}+0+0")
        wait_for(root, lambda: root.winfo_width() == min_width, "Could not reach the supported page width")
    root.geometry(f"{regular_width}x{regular_height}+0+0")
    wait_for(root, lambda: root.winfo_width() == regular_width and root.winfo_height() == regular_height,
             "Could not restore the window size for page controls")
    from mac_native_library import verify_native_library
    from mac_native_tags import verify_native_tags
    from mac_native_forms import verify_native_forms
    from mac_stability import verify_native_stability
    native_pages = {"library": verify_native_library(app, report), "tags": verify_native_tags(app, report),
                    "forms": verify_native_forms(app, report), "discover": {"table": "NSTableView",
                    "empty_frame": empty["empty_frame"], "catalog_selection": True, "context_copy": True, "output_modes": 5, "radio_renders": radio_samples,
                    "cover_pixels": discovery_cover, "cover_source_pixels": [640, 640]},
                    "window_restore": verify_native_stability(app, report)}
    button_audit = {"light": {}, "dark": {}}
    task_controls = check_queue_actions(app)
    link_editor = check_link_editor(app)
    task_screenshots, task_tables = capture_task_rows(app, report)
    link_editor["screenshots"] = {mode: {"file": frame["file"], "sha256": frame["sha256"], **frame["link_editor"]}
                                 for mode, frame in task_screenshots.items()}
    for mode, frame in task_screenshots.items():
        button_audit[mode]["queue"] = {k: frame[k] for k in ("file", "sha256", "native_button_alignment")}
    assert bridge.press("discover")
    wait_for(root, lambda: app.current_page == "discover" and
             not any(g["visible"] for g in snapshot()["queue"]["groups"].values()), "Task controls remained on discovery")
    assert all(not bridge.press(key) for key in (*QUEUE_SYMBOLS, "queueDownloads", "queueResults"))
    assert not snapshot()["table"]["visible"] and not bridge.tables.press({"type": "key", "key": "down"})
    task_tables["hidden_on_discovery"] = True
    task_controls["hidden_on_discovery"] = True
    assert bridge.set_appearance("system")
    app.service_state, app.service_port_state = service_state, readings
    app.set_service_environment_prepared(prepared)
    app.service.set(status)
    bridge.sync()
    return {"status": "passed", "material": state["material"], "search_material": search["material"],
            "navigation": list(PAGES), "service_buttons": ["prepare", "refresh"],
            "service_actions": service_actions,
            "search_field_received_focus": True, "search_rows": len(songs),
            "screenshots": images, "window_sizes": window_sizes, "page_symbols": page_symbols,
            "task_controls": task_controls, "task_screenshots": task_screenshots, "task_tables": task_tables,
            "button_audit": button_audit, "link_editor": link_editor, "native_pages": native_pages,
            "reduced_transparency": state["reduced_transparency"], "increased_contrast": state["increased_contrast"]}


def probe_queue(app, report):
    """Run the queue’s controls and raster checks on a fresh, offline window."""
    bridge, root = app.native_glass, app.root
    app.render_catalog({"mode": "search", "url": "", "country": "gb", "items": [
        {"kind": "song", "trackId": number, "collectionId": 100, "trackName": title,
         "artistName": "测试艺人", "collectionName": "验收专辑"}
        for number, title in ((101, "前奏曲"), (102, "赋格"))]})
    with patch.object(app, "has_existing_service", return_value=True):
        app.show_service_ports({10020: True, 20020: True})
    root.lift()
    root.focus_force()
    bridge.sync()
    wait_for(root, lambda: bridge.snapshot()["search"]["window_key"], "Queue probe window did not become key")

    footer = {}
    original_mode = app.mode.get()
    try:
        for page, i, mode in (("convert", 1, "flac"), ("queue", 2, "aac")):
            assert bridge.press(page)
            wait_for(root, lambda: app.current_page == page and
                     bridge.discover.snapshot()["footer_visible"] and not bridge.discover.snapshot()["visible"],
                     f"Missing shared output controls on {page}")
            assert bridge.discover.snapshot()["radios"][i]["hit_test"], page
            assert bridge.discover.press("output", i), page
            wait_for(root, lambda: app.mode.get() == mode and bridge.discover.snapshot()["radios"][i]["on"],
                     f"Output selection did not reach the controller from {page}")
            footer[page] = mode
        assert bridge.press("settings")
        wait_for(root, lambda: app.current_page == "settings" and not bridge.discover.snapshot()["footer_visible"],
                 "Shared output controls covered settings")
        assert not bridge.discover.press("output", 0) and app.mode.get() == "aac"
        footer["hidden_on_settings"] = True
    finally:
        app.mode.set(original_mode)
        bridge.sync()

    controls = check_queue_actions(app)
    editor = check_link_editor(app)
    pictures, tables = capture_task_rows(app, report)
    return {"footer": footer, "controls": controls, "link_editor": editor, "tables": tables, "screenshots": pictures}


def check_compact_task_strip(app):
    root = app.root
    page, geometry = app.current_page, root.geometry()
    phase = app.phase.get()
    stop_options = {key: app.stop_button.cget(key) for key in ("text", "state")}
    progress_options = {key: app.progress.cget(key) for key in ("mode", "maximum", "value")}
    assert not app.busy and not app.preparing_download
    evidence = {}
    try:
        width, height = root.minsize()
        root.geometry(f"{width}x{height}")
        wait_for(root, lambda: (root.winfo_width(), root.winfo_height()) == (width, height),
                 f"Window did not reach minimum geometry {width}x{height}")
        app.preparing_download = True
        app.stop_button.configure(text="取消准备", state="normal")
        app.phase.set("正在解析合成任务：" + "很长的曲目名称" * 32)
        for name in ("tags", "library", "extensions", "settings"):
            app.show_page(name)
            root.update_idletasks()
            strip = app.task_strip
            assert strip.winfo_ismapped(), f"Task strip hidden on {name}"
            bounds = {}
            for key, widget in (("stop", app.task_strip_stop), ("view", app.task_strip_view),
                                ("progress", app.task_strip_progress)):
                x, size = widget.winfo_x(), widget.winfo_width()
                assert widget.winfo_ismapped() and size >= widget.winfo_reqwidth(), (name, key, size)
                assert 0 <= x and x + size <= strip.winfo_width(), (name, key, x, size)
                bounds[key] = [x, size]
            assert str(app.task_strip_stop.cget("state")) == "normal"
            assert app.task_strip_progress_mode == "indeterminate"
            evidence[name] = {"strip_width": strip.winfo_width(), "controls": bounds}
        app.preparing_download = False
        app.busy = True
        app.progress.configure(mode="determinate", maximum=8, value=3)
        app.stop_button.configure(text="正在停止…", state="disabled")
        app.sync_task_strip()
        root.update_idletasks()
        assert app.task_strip_progress_mode == "determinate"
        assert float(app.task_strip_progress.cget("maximum")) == 8
        assert float(app.task_strip_progress.cget("value")) == 3
        assert str(app.task_strip_stop.cget("state")) == "disabled"
        evidence["determinate"] = {"maximum": 8, "value": 3, "stop_disabled": True}
        app.busy = False
        app.sync_task_strip()
        root.update_idletasks()
        assert not app.task_strip.winfo_ismapped() and app.task_strip_progress_mode is None
        evidence["window_points"] = [width, height]
        return evidence
    finally:
        app.preparing_download = app.busy = False
        app.progress.configure(**progress_options)
        app.stop_button.configure(**stop_options)
        app.phase.set(phase)
        root.geometry(geometry)
        app.show_page(page)
        root.update_idletasks()


def run_gui_smoke(report, probe_page=None):
    if probe_page is not None:
        from mac_native_tags import verify_native_tags
        from mac_native_library import verify_native_library
        from mac_native_forms import verify_native_forms
        from mac_stability import verify_native_stability
        probes = {"tags": verify_native_tags, "library": verify_native_library,
                  "forms": verify_native_forms, "window_restore": verify_native_stability, "queue": probe_queue}
        if probe_page not in probes:
            raise ValueError(f"Unknown native page probe: {probe_page}")
    report = Path(report)
    report.parent.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    errors = []
    closed = []
    root.bind("<Destroy>", lambda event: closed.append(True) if event.widget is root else None, add="+")
    app = None
    root.report_callback_exception = lambda kind, value, tb: errors.append(f"{kind.__name__}: {value}")
    requires_glass = os.environ.get("MUSIC_WORKBENCH_REQUIRE_GLASS") == "1" or (
        sys.platform == "darwin" and getattr(sys, "frozen", False) and int(platform.mac_ver()[0].split(".")[0]) >= 26)
    try:
        with ExitStack() as stack:
            guards = [stack.enter_context(patch(name, side_effect=AssertionError(name))) for name in SERVICE_OPERATIONS]
            app = AppleMusicApp(root, interactive=False)
            wait_for(root, root.winfo_ismapped, "The app window did not open")
            if requires_glass or probe_page:
                wait_for(root, lambda: getattr(app, "native_glass", None), "The installed window did not attach AppKit")
            bridge = getattr(app, "native_glass", None)
            if probe_page:
                native = {"status": "passed", "native_pages": {probe_page: probes[probe_page](app, report)}}
            elif bridge and (requires_glass or bridge.snapshot()["material"] == "NSGlassEffectView"):
                native = check_native(app, report)
            else:
                for page in PAGES:
                    app.show_page(page)
                    root.update()
                    assert app.current_page == page and app.pages[page].winfo_ismapped(), page
                native = {"status": "fallback", "material": bridge.snapshot()["material"] if bridge else None}
            if probe_page is None:
                native["compact_task_strip"] = check_compact_task_strip(app)
                app.smoke_download_environment()
            root.update()
            for guard in guards:
                guard.assert_not_called()
            native["service_operations"] = sum(guard.call_count for guard in guards)
            if errors:
                raise AssertionError(errors)
            result = {"title": root.title(), "pages": list(app.pages),
                      "callback_errors": errors, "host": platform.platform(), "native_glass": native}
            if probe_page is None:
                result["download_environment_dialog"] = "passed"
            else:
                result["probe_page"] = probe_page
            close_command = root.protocol("WM_DELETE_WINDOW")
            assert close_command, "The main window has no close handler"
            root.tk.call("eval", close_command)
            if not closed:
                wait_for(root, lambda: bool(closed), "Closing the idle main window did not destroy it")
            for guard in guards:
                guard.assert_not_called()
            assert not errors, errors
            result["normal_quit"] = {"route": "WM_DELETE_WINDOW", "window_destroyed": True, "gui_pid": os.getpid()}
            report.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        # LaunchServices does not forward the bundled executable's stderr to CI.
        # Keep the failure and widget state beside any screenshots already taken.
        bridge = getattr(app, "native_glass", None)
        failure = {"host": platform.platform(), "callback_errors": errors + [str(exc)],
                   "traceback": traceback.format_exc(), "window": None if closed else root.geometry()}
        if probe_page:
            failure["probe_page"] = probe_page
        if bridge and not closed:
            try:
                failure["native_glass"] = bridge.snapshot()
            except Exception as bridge_error:
                failure["snapshot_error"] = str(bridge_error)
        report.write_text(json.dumps(failure, ensure_ascii=False, indent=2), encoding="utf-8")
        raise
    finally:
        if not closed:
            for timer in root.tk.splitlist(root.tk.call("after", "info")):
                root.tk.call("after", "cancel", timer)
            root.destroy()
