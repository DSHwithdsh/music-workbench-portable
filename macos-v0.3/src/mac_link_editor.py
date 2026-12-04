"""Bind the queue's local Tk text model to its macOS multiline editor."""
import ctypes
import json


class NativeLinkEditor:
    @classmethod
    def attach(cls, bridge):
        ptr, string, number = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double
        signatures = (
            ("attach", (ptr,), ptr), ("layout", (ptr,) + (number,) * 6, None),
            ("set", (ptr, string), None), ("value", (ptr,), string),
            ("snapshot", (ptr,), string), ("press", (ptr, string, string), ctypes.c_int),
            ("detach", (ptr,), None),
        )
        for name, args, result in signatures:
            function = getattr(bridge.lib, "mw_links_" + name, None)
            if function is None:
                return None
            function.argtypes, function.restype = args, result
        handle = bridge.lib.mw_links_attach(bridge.handle)
        return cls(bridge, handle) if handle else None

    def __init__(self, bridge, handle):
        self.app, self.lib, self.handle = bridge.app, bridge.lib, handle
        self.root, self.model, self.slot = self.app.root, self.app.links, self.app.queue_links_slot
        self.frame = self.pending_sync = None
        self.value = ""
        self.slot.configure(height=self.app.px(72))
        self.slot.pack_propagate(False)
        self.app.queue_links_fallback.pack_forget()
        self.model.bind("<<Modified>>", self.schedule_sync, add="+")
        self.sync_model()

    def schedule_sync(self, _event=None):
        # Catalogue actions can delete then insert several links in one callback.
        # Publish their final value, without transiently emptying the native field.
        if self.handle and self.pending_sync is None:
            self.pending_sync = self.root.after_idle(self.sync_model)

    def sync_model(self):
        self.pending_sync = None
        if self.handle:
            value = self.model.get("1.0", "end-1c")  # Only the implicit Tk newline is excluded.
            if value != self.value:
                self.value = value
                self.lib.mw_links_set(self.handle, json.dumps(value, ensure_ascii=False).encode("utf-8"))

    def receive(self):
        raw = self.lib.mw_links_value(self.handle)
        if raw is None:
            return
        value = json.loads(raw)
        self.value = value
        if value != self.model.get("1.0", "end-1c"):
            # Existing <<Modified>> handlers handle the queue preview. The echo
            # sees self.value and leaves AppKit's selection, scroll and undo alone.
            self.model.replace("1.0", "end-1c", value)

    def layout(self):
        frame = (0, 0, 0, 0, 0, 0)
        if self.app.current_page == "queue" and self.slot.winfo_ismapped():
            frame = (self.slot.winfo_rootx() - self.root.winfo_rootx(),
                     self.slot.winfo_rooty() - self.root.winfo_rooty(),
                     self.slot.winfo_width(), self.slot.winfo_height(),
                     self.root.winfo_width(), self.root.winfo_height())
        if frame != self.frame:
            self.lib.mw_links_layout(self.handle, *frame)
            self.frame = frame

    def snapshot(self):
        return json.loads(self.lib.mw_links_snapshot(self.handle)) if self.handle else {}

    def press(self, action, text=""):
        return bool(self.handle and self.lib.mw_links_press(self.handle, action.encode(), text.encode()))

    def close(self):
        if self.pending_sync is not None:
            self.root.after_cancel(self.pending_sync)
            self.pending_sync = None
        if self.handle:
            self.lib.mw_links_detach(self.handle)
            self.handle = None
