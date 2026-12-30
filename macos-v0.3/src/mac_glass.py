"""Host AppKit navigation, search and task controls in the Aqua Tk window."""
import ctypes
import json
import os
import sys
import tkinter as tk
import uuid
from mac_task_tables import NativeTaskTables
from mac_link_editor import NativeLinkEditor
from mac_native_discover import NativeDiscover
from mac_native_forms import NativeForms
from mac_native_library import NativeLibrary
from mac_native_tags import NativeTags


def _load_library():
    from mac_runtime import RESOURCES

    lib = ctypes.CDLL(str(RESOURCES / "native/libWorkbenchGlass.dylib"))
    handle, string = ctypes.c_void_p, ctypes.c_char_p
    number, integer = ctypes.c_double, ctypes.c_int
    signatures = {
        "attach": (handle, (string,)),
        "events": (string, (handle,)),
        "layout": (None, (handle,) + (number,) * 6),
        "search_layout": (None, (handle,) + (number,) * 6),
        "queue_layout": (None, (handle, integer) + (number,) * 6),
        "queue_state": (None, (handle, integer, integer, integer, integer)),
        "queue_log": (None, (handle, string)),
        "sidebar_state": (None, (handle, string, string, string, string, string, integer, string)),
        "search_state": (None, (handle, string, string, string, string, integer)),
        "search_value": (string, (handle, string)),
        "dark": (integer, (handle,)),
        "contrast": (integer, (handle,)),
        "appearance": (integer, (handle, string)),
        "press": (integer, (handle, string)),
        "snapshot": (string, (handle,)),
        "present": (None, (handle, integer)),
        "capture": (integer, (handle, string)),
        "detach": (None, (handle,)),
    }
    for name, (result, args) in signatures.items():
        function = getattr(lib, "mw_glass_" + name)
        function.argtypes = args
        function.restype = result
    return lib


def install(app):
    if sys.platform != "darwin" or app.root.tk.call("tk", "windowingsystem") != "aqua":
        return
    try:
        lib = _load_library()
    except (AttributeError, OSError):
        return  # Source checkouts may run without the optional compiled layer.
    MacGlass(app, lib)


class MacGlass:
    def __init__(self, app, lib):
        self.app = app
        self.root = app.root
        self.lib = lib
        self.handle = None
        self.event_timer = None
        self.pages = {}
        self.attempted = False
        self.layout_idle = None
        self.geometry = None
        self.sidebar_state = self.search_state = self.appearance = None
        self.queue_state = None
        self.queue_geometry = None
        self.tables = None
        self.links = None
        for slot in (app.sidebar_slot, app.search_slot, app.queue_links_slot, *app.queue_native_slots):
            slot.bind("<Map>", self._schedule_layout, add="+")
            slot.bind("<Configure>", self._schedule_layout, add="+")
        app.queue_tabs.bind("<<NotebookTabChanged>>", self._sync_queue_controls, add="+")
        self.root.bind("<Destroy>", self._destroy, add="+")
        self._schedule_layout()

    def _schedule_layout(self, event=None):
        if self.layout_idle is None and (self.handle or not self.attempted):
            self.layout_idle = self.root.after_idle(self._layout)

    def _layout(self):
        self.layout_idle = None
        if not self.app.search_slot.winfo_viewable() or self.root.winfo_width() <= 1:
            return
        if not self.handle:
            if self.attempted:
                return
            self.attempted = True
            # Tk's drawable ID is not an NSWindow*. The temporary unique title
            # distinguishes this root from other windows, including test roots.
            title = self.root.title()
            marker = "Music Workbench " + uuid.uuid4().hex
            self.root.title(marker)
            try:
                self.root.update_idletasks()
                self.handle = self.lib.mw_glass_attach(marker.encode())
            finally:
                self.root.title(title)
            if not self.handle:
                return
            self.app.native_glass = self
            self.app.search_slot.configure(height=max(self.app.px(58), self.app.search_fallback.winfo_reqheight()))
            self.app.search_slot.pack_propagate(False)
            self.app.sidebar_fallback.pack_forget()
            self.app.search_fallback.pack_forget()
            self.app.install_native_queue_rows()
            if hasattr(self.lib, "mw_table_attach"):
                self.tables = NativeTaskTables(self)
            self.links = NativeLinkEditor.attach(self)
            self.discover = NativeDiscover.attach(self)
            self.library = NativeLibrary.attach(self)
            self.tags = NativeTags.attach(self)
            self.forms = NativeForms.attach(self)
            self.pages = {"discover": self.discover, "library": self.library, "tags": self.tags, "forms": self.forms}
            self.event_timer = self.root.after(15, self._drain_events)
            self.root.bind("<<WorkbenchReopened>>", self._present, add="+")
            self.root.bind("<Command-f>", self._focus_search, add="+")
            for i, page in enumerate(self.app.pages, 1):
                self.root.bind(f"<Command-Key-{i}>", lambda _, key=page: self._page_shortcut(key), add="+")
            for var in (self.app.query, self.app.search_type, self.app.catalog_country):
                var.trace_add("write", self._schedule_search)
            self.sync()
        left, top = self.root.winfo_rootx(), self.root.winfo_rooty()
        size = self.root.winfo_width(), self.root.winfo_height()
        frames = [(slot.winfo_rootx() - left, slot.winfo_rooty() - top,
                   slot.winfo_width(), slot.winfo_height(), *size)
                  for slot in (self.app.sidebar_slot, self.app.search_slot)]
        if frames != self.geometry:
            self.lib.mw_glass_layout(self.handle, *frames[0])
            self.lib.mw_glass_search_layout(self.handle, *frames[1])
            self.geometry = frames
        if self.app.current_page == "queue":
            queue_frames = tuple(
                (slot.winfo_rootx() - left, slot.winfo_rooty() - top,
                 slot.winfo_width(), slot.winfo_height(), *size)
                if slot.winfo_ismapped() else (0, 0, 0, 0, *size)
                for slot in self.app.queue_native_slots
            )
            if queue_frames != self.queue_geometry:
                for group, frame in enumerate(queue_frames):
                    self.lib.mw_glass_queue_layout(self.handle, group, *frame)
                self.queue_geometry = queue_frames
        if self.tables:
            self.tables.sync()
        if self.links:
            self.links.layout()
        for page in self.pages.values():
            page.layout()

    def _sync_queue_controls(self, event=None):
        if not self.handle:
            return
        app = self.app
        if self.tables:
            self.tables.sync()
        if self.links:
            self.links.layout()
        if app.current_page != "queue":
            if self.queue_geometry is not None:
                for group in range(len(app.queue_native_slots)):
                    self.lib.mw_glass_queue_layout(self.handle, group, 0, 0, 0, 0, 0, 0)
                self.queue_geometry = None
            return
        if self.queue_geometry is None:
            self._schedule_layout()
        # Mask order is shared with native_glass.m. The Tk buttons still own
        # enablement, so a disabled task can never be run from the native bar.
        keys = ("queueStart", "queueRetry", "queueMatch", "queueReveal", "queueReports", "queueLog", "queueCode",
                "queueScroll", "queueCopy")
        enabled = sum(1 << index for index, key in enumerate(keys)
                      if not app.queue_action_buttons[key].instate(["disabled"]))
        state = (enabled, app.queue_tabs.index("current"), app.service_log_expanded, app.log_scroll_paused)
        changed_view = self.queue_state is None or self.queue_state[2] != app.service_log_expanded
        if state != self.queue_state:
            self.lib.mw_glass_queue_state(self.handle, *state)
            self.queue_state = state
        # Keep the bounded Tk buffers as the source for copy and fallback. Only
        # transfer text after a batch of writes or when switching log panels.
        view = app.service_log if app.service_log_expanded else app.log_view
        if changed_view or view.edit_modified():
            self.lib.mw_glass_queue_log(self.handle, view.get("1.0", "end-1c").encode())
            view.edit_modified(False)

    def _schedule_search(self, *_):
        if self.handle:
            self.root.after_idle(self._sync_search)

    def _sync_search(self):
        if not self.handle:
            return
        app = self.app
        state = (app.query.get(), app.search_type.get(), app.catalog_country.get(),
                 tuple(app.country_box["values"]), not app.search_button.instate(["disabled"]))
        if self.search_state != state:
            self.search_state = state
            query, kind, country, choices, enabled = state
            self.lib.mw_glass_search_state(self.handle, query.encode(), kind.encode(), country.encode(),
                                           json.dumps(choices, ensure_ascii=False).encode(), enabled)

    def sync(self):
        """Reflect current controller state; all service interaction stays user-initiated."""
        if not self.handle:
            return
        app = self.app
        update = str(app.release_button["text"]) if app.update_badge.winfo_manager() else ""
        service_button = app.service_button
        service_symbol = "terminal" if app.service_environment_prepared else "shippingbox"
        if app.service_state in ("ready", "partial"):
            service_symbol = "info.circle"
        state = (app.current_page, app.service.get(), app.service_state, app.service_action_text.get(), service_symbol,
                 not service_button.instate(["disabled"]), update)
        if self.sidebar_state != state:
            self.sidebar_state = state
            page, service, status, title, symbol, enabled, update = state
            self.lib.mw_glass_sidebar_state(self.handle, page.encode(), service.encode(), status.encode(),
                                            title.encode(), symbol.encode(), enabled, update.encode())
        self._sync_search()
        self._sync_queue_controls()
        for page in self.pages.values():
            page.layout()
            page.sync()
        appearance = bool(self.lib.mw_glass_dark(self.handle)), bool(self.lib.mw_glass_contrast(self.handle))
        if appearance != self.appearance:
            from mac_theme import apply_appearance
            self.appearance = appearance
            apply_appearance(app, *appearance)

    def _present(self, _event):
        if self.handle and not self.app.closing:
            grabbed = self.root.grab_current()
            modal = grabbed is not None and grabbed.winfo_toplevel() is not self.root
            self.lib.mw_glass_present(self.handle, int(modal))

    def _focus_search(self, _):
        if not self.root.grab_current() and self.press("searchFocus"):
            return "break"

    def _page_shortcut(self, page):
        if not self.root.grab_current():
            self.app.show_page(page)
            return "break"

    def _read_search(self):
        for key, var in (("query", self.app.query), ("type", self.app.search_type),
                         ("country", self.app.catalog_country)):
            raw = self.lib.mw_glass_search_value(self.handle, key.encode())
            if raw is not None:
                value = raw.decode("utf-8")
                if value != var.get():
                    var.set(value)

    def _drain_events(self):
        # AppKit target/action can be invoked from a nested NSApplication event
        # loop. Only dispatch into Python/Tk from a Tcl-owned timer callback.
        self.event_timer = None
        try:
            for action in json.loads(self.lib.mw_glass_events(self.handle)):
                if not self.handle or self.app.closing:
                    break
                self._action(action)
        finally:
            if self.handle:
                self.event_timer = self.root.after(15, self._drain_events)

    def _action(self, action):
        if not self.handle or not action:
            return
        if action == "linksChanged":
            # Opening a Tk dialog can make AppKit commit the last marked text as
            # its view loses focus. A modal grab must not discard that edit.
            if self.links and not self.app.closing:
                self.links.receive()
            return
        if self.root.grab_current():
            return
        key, sep, payload = action.partition("Event:")
        if sep and key == "drop":
            event = json.loads(payload)
            self.app.handle_drop(event["page"], event["paths"])
        elif sep and key in self.pages:
            self.pages[key].receive(json.loads(payload))
        elif action.startswith("tableEvent:"):
            if self.tables:
                self.tables.receive(json.loads(action.removeprefix("tableEvent:")))
        elif action in ("linksEditing", "searchEditing"):
            # AppKit has already installed its field editor as first responder.
            # A deferred Tk focus_set here would take focus back from that editor.
            return
        elif action == "searchChanged":
            self._read_search()
        else:
            self._perform(action)

    def _perform(self, action):
        if not self.handle or self.root.grab_current():
            return
        app = self.app
        if action in app.pages:
            app.show_page(action)
        elif action in app.queue_action_buttons and app.current_page == "queue":
            button = app.queue_action_buttons[action]
            if not button.instate(["disabled"]):
                button.invoke()
                if self.handle:
                    self._sync_queue_controls()
        elif action in ("queueDownloads", "queueResults") and app.current_page == "queue":
            app.queue_tabs.select(0 if action == "queueDownloads" else 1)
            self._sync_queue_controls()
        elif action == "search" and not app.search_button.instate(["disabled"]):
            self._read_search()
            app.search_catalog()
        elif action == "prepare" and not app.service_button.instate(["disabled"]):
            app.service_action()
        elif action == "refresh":
            app.refresh_service()
        elif action == "update" and app.release_url:
            app.release_button.invoke()

    def _destroy(self, event):
        if event.widget is self.root:
            self.close()

    def close(self):
        if self.handle:
            if self.event_timer is not None:
                self.root.after_cancel(self.event_timer)
                self.event_timer = None
            for page in self.pages.values():
                page.close()
            self.pages.clear()
            if self.links:
                self.links.close()
            if self.tables:
                self.tables.close()
            self.lib.mw_glass_detach(self.handle)
            self.handle = None
            self.app.native_glass = None

    def press(self, key):
        return bool(self.handle and self.lib.mw_glass_press(self.handle, key.encode()))

    def set_appearance(self, mode):
        if mode not in ("light", "dark", "system") or not self.handle:
            return False
        changed = bool(self.lib.mw_glass_appearance(self.handle, mode.encode()))
        self.sync()
        return changed

    def snapshot(self):
        if not self.handle:
            return {}
        state = json.loads(self.lib.mw_glass_snapshot(self.handle))
        if self.tables:
            state["table"] = self.tables.snapshot()
        if self.links:
            state["link_editor"] = self.links.snapshot()
        for key, page in self.pages.items():
            state[key + "_page"] = page.snapshot()
        return state

    def capture_png(self, path):
        return bool(self.handle and self.lib.mw_glass_capture(self.handle, os.fsencode(path)))
