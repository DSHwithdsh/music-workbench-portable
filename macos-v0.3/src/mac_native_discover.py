"""AppKit discovery view backed by the existing catalogue and download controller."""
import base64
import ctypes
import json
import os


class NativeDiscover:
    @classmethod
    def attach(cls, bridge):
        ptr, string, num = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double
        for name, args, result in (("attach", (ptr,), ptr), ("layout", (ptr, ctypes.c_int) + (num,) * 6, None),
                                   ("set", (ptr, string), None), ("snapshot", (ptr,), string),
                                   ("press", (ptr, string, ctypes.c_int), ctypes.c_int),
                                   ("radio_png", (ptr, ctypes.c_int, string), ctypes.c_int), ("detach", (ptr,), None)):
            fn = getattr(bridge.lib, "mw_discover_" + name)
            fn.argtypes, fn.restype = args, result
        handle = bridge.lib.mw_discover_attach(bridge.handle)
        return cls(bridge, handle) if handle else None

    def __init__(self, bridge, handle):
        self.app, self.lib, self.handle = bridge.app, bridge.lib, handle
        self.slot = self.app.pages["discover"]
        self.frames = {}
        self.last_state = self.revision = None
        self.last_cover = None
        for child in self.slot.pack_slaves():
            child.pack_forget()
        self.footer = self.app.workflow_footer
        # Give AppKit two lines of radio buttons at compact widths and retain
        # the existing output model for shortcuts and ongoing tasks.
        self.footer.pack_propagate(False)
        self.footer.configure(height=self.app.px(84))
        for child in self.footer.pack_slaves():
            child.pack_forget()
        for slot in (self.slot, self.footer):
            for event in ("<Map>", "<Configure>"):
                slot.bind(event, bridge._schedule_layout, add="+")

    def layout(self):
        root = self.app.root
        for idx, slot in enumerate((self.slot, self.footer)):
            visible = self.app.current_page in (("discover", "queue", "convert") if idx else ("discover",))
            frame = (0, 0, 0, 0, 0, 0)
            if visible and slot.winfo_ismapped():
                frame = (slot.winfo_rootx() - root.winfo_rootx(), slot.winfo_rooty() - root.winfo_rooty(),
                         slot.winfo_width(), slot.winfo_height(), root.winfo_width(), root.winfo_height())
            if self.frames.get(idx) != frame:
                self.lib.mw_discover_layout(self.handle, idx, *frame)
                self.frames[idx] = frame

    def sync(self):
        self.layout()
        app = self.app
        if app.current_page not in ("discover", "queue", "convert"):
            return
        tree = app.catalog_tree
        state = dict(title=str(app.album_title["text"]), artist=str(app.album_artist["text"]),
                     kind=str(app.album_kind["text"]), detail=str(app.album_detail["text"]),
                     note=app.catalog_note.get(), selected=list(tree.selection()),
                     album_title=str(app.album_download_button["text"]),
                     album_enabled=not app.album_download_button.instate(["disabled"]),
                     tracks_enabled=not app.track_download_button.instate(["disabled"]),
                     output=app.mode.get(), preset=app.active_output.get(),
                     output_enabled=not app.preset_buttons[0].instate(["disabled"]),
                     phase=app.phase.get(), stop_title=str(app.stop_button["text"]), stop_enabled=not app.stop_button.instate(["disabled"]),
                     busy=bool(app.busy or getattr(app, "preparing_download", False)), indeterminate=str(app.progress["mode"]) == "indeterminate",
                     progress=float(app.progress["value"]) if str(app.progress["mode"]) == "determinate" else 0,
                     maximum=float(app.progress["maximum"]))
        changed = state != self.last_state
        self.last_state = state.copy()
        if self.revision != app.catalog_revision:
            self.revision = app.catalog_revision
            state["rows"] = [dict(id=i, values=list(tree.item(i, "values"))) for i in tree.get_children()]
            changed = True
        if self.last_cover is not app.native_cover:
            self.last_cover = app.native_cover
            state["cover"] = base64.b64encode(app.native_cover or b"").decode("ascii")
            changed = True
        if changed:
            self.lib.mw_discover_set(self.handle, json.dumps(state, ensure_ascii=False).encode())

    def receive(self, event):
        app, tree = self.app, self.app.catalog_tree
        kind = event["type"]
        toolbar = kind in ("output", "stop", "library")
        if app.current_page != "discover" and (app.current_page not in ("convert", "queue") or not toolbar):
            return
        # A queued toolbar click can outlive the search rows attached to it.
        if not toolbar and "ids" in event:
            ids = [i for i in event["ids"] if tree.exists(i)]
            if len(ids) != len(event["ids"]):
                return
            if tuple(tree.selection()) != tuple(ids):
                tree.selection_set(ids)
            if ids:
                focus = event.get('focus')
                tree.focus(focus if focus in ids else ids[0])
            app.select_catalog()
        if kind == "album" and not app.album_download_button.instate(["disabled"]):
            app.download_album()
        elif kind == "tracks" and not app.track_download_button.instate(["disabled"]):
            app.download_tracks()
        elif kind == "open":
            app.open_apple()
        elif kind == "expand":
            app.expand_album()
        elif kind == "queueSelected":
            app.queue_links(app.selected_catalog_links())
        elif kind == "viewSelected":
            app.view_catalog_selection()
        elif kind == "copy":
            app.copy_lines(app.selected_catalog_links())
        elif kind == "library":
            app.open_output()
        elif kind == "output" and not app.preset_buttons[0].instate(["disabled"]):
            if event.get("value") in ("both", "flac", "aac", "none", "active"):
                app.mode.set(event["value"])
        elif kind == "stop" and not app.stop_button.instate(["disabled"]):
            app.request_stop()
        self.sync()

    def snapshot(self):
        return json.loads(self.lib.mw_discover_snapshot(self.handle))

    def press(self, key, index=0):
        return bool(self.lib.mw_discover_press(self.handle, key.encode(), index))

    def radio_png(self, scale, path):
        return bool(self.lib.mw_discover_radio_png(self.handle, scale, os.fsencode(path)))

    def close(self):
        self.lib.mw_discover_detach(self.handle)
