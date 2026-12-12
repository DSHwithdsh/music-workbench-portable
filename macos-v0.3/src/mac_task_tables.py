"""Present the two task models in the same AppKit table, one section at a time."""
import ctypes
import json
from pathlib import Path
from tkinter import ttk


def task_drag_path(row):
    """Only published output paths may leave the table, not source/staging paths."""
    if row.get("status") not in ("完成", "已跳过", "已验证并跳过"):
        return ""
    output = row.get("output")
    if isinstance(output, str) and "\0" not in output and Path(output).is_absolute():
        return output
    return ""


class TaskTree(ttk.Treeview):
    """Keep the existing Tk controller API and batch changed rows for AppKit."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.changed_rows = {}
        self.removed_rows = set()
        self.reset_needed = False
        self.scroll_target = None
        self.track_changes = False

    def insert(self, parent, index, iid=None, **kw):
        row = super().insert(parent, index, iid, **kw)
        if self.track_changes:
            self.changed_rows[row] = None
            self.reset_needed |= index != "end" or row in self.removed_rows
            self.removed_rows.discard(row)
        return row

    def item(self, item, option=None, **kw):
        result = super().item(item, option, **kw)
        if kw and self.track_changes:
            self.changed_rows[item] = None
        return result

    def delete(self, *items):
        super().delete(*items)
        if self.track_changes:
            for item in items:
                self.changed_rows.pop(item, None)
                self.removed_rows.add(item)

    def see(self, item):
        super().see(item)
        if self.track_changes:
            self.scroll_target = item

    def consume_changes(self):
        self.changed_rows.clear()
        self.removed_rows.clear()
        self.reset_needed = False
        self.scroll_target = None


class NativeTaskTables:
    def __init__(self, bridge):
        self.bridge, self.lib, self.app = bridge, bridge.lib, bridge.app
        pointer, string, number = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double
        for name, args, restype in (
            ("attach", (pointer,), pointer), ("detach", (pointer,), None),
            ("state", (pointer, string), None), ("layout", (pointer,) + (number,) * 6, None),
            ("snapshot", (pointer,), string), ("press", (pointer, string), ctypes.c_int),
        ):
            method = getattr(self.lib, "mw_table_" + name)
            method.argtypes, method.restype = args, restype
        self.handle = self.lib.mw_table_attach(bridge.handle)
        self.trees = {"downloads": self.app.queue_tree, "results": self.app.tree}
        self.view = self.frame = self.selection = None
        if self.handle:
            for tree in self.trees.values():
                # An unmapped Tk model still receives every controller update but
                # doesn't take keyboard focus or expose duplicate accessible rows.
                for widget in tree.master.pack_slaves():
                    widget.pack_forget()
                for event in ("<Configure>", "<Map>"):
                    tree.master.bind(event, bridge._schedule_layout, add="+")

    def active_view(self):
        if self.app.current_page == "queue":
            return ("downloads", "results")[self.app.queue_tabs.index("current")]

    def layout(self):
        if not self.handle:
            return
        root = self.app.root
        view = self.active_view()
        slot = self.trees[view].master if view else None
        frame = (0, 0, 0, 0, 0, 0)
        if slot and slot.winfo_ismapped():
            frame = (slot.winfo_rootx() - root.winfo_rootx(), slot.winfo_rooty() - root.winfo_rooty(),
                     slot.winfo_width(), slot.winfo_height(), root.winfo_width(), root.winfo_height())
        if frame != self.frame:
            self.lib.mw_table_layout(self.handle, *frame)
            self.frame = frame

    def sync(self):
        if not self.handle:
            return
        view = self.active_view()
        if not view:
            if self.view is not None:
                self.trees[self.view].track_changes = False
                self.trees[self.view].consume_changes()
                self.view = None
            self.layout()
            return
        tree = self.trees[view]
        payload = {}
        if view != self.view:
            if self.view is not None:
                self.trees[self.view].track_changes = False
                self.trees[self.view].consume_changes()
            tree.track_changes = True
            payload["columns"] = [
                {"id": col, "title": tree.heading(col, "text"), "width": tree.column(col, "width"),
                 "minwidth": tree.column(col, "minwidth"), "stretch": bool(tree.column(col, "stretch")),
                 "align": {"w": "left", "e": "right"}.get(str(tree.column(col, "anchor")), "center")}
                for col in tree["columns"]
            ]
        def row(iid):
            item = tree.item(iid)
            tags = item["tags"]
            state = next((role for role, aliases in (("failed", ("failed", "失败")),
                          ("cancelled", ("canceled", "已取消")), ("review", ("pending", "review", "待归档")),
                          ("success", ("ok", "完成")), ("muted", ("skipped", "已跳过")),
                          ("waiting", ("等待中", "排队中")),
                          ("active", ("下载中", "处理中"))) if any(t in tags for t in aliases)), "normal")
            models = self.app.queue_rows if view == "downloads" else self.app.row_results
            return {"id": iid, "values": [str(v) for v in item["values"]], "state": state,
                    "dragPath": task_drag_path(models.get(iid, {}))}
        if payload or tree.reset_needed:
            payload["rows"] = [row(iid) for iid in tree.get_children()]
        else:
            if tree.changed_rows:
                payload["updates"] = [row(iid) for iid in tree.changed_rows]
            if tree.removed_rows:
                payload["removed"] = list(tree.removed_rows)
        selection = (tree.selection(), tree.focus())
        if selection != self.selection or view != self.view:
            payload["selected"], payload["focus"] = selection
        if tree.scroll_target and tree.exists(tree.scroll_target):
            payload["see"] = tree.scroll_target
        if payload:
            payload["view"] = view
            self.lib.mw_table_state(self.handle, json.dumps(payload, ensure_ascii=False).encode())
            self.selection, self.view = selection, view
            tree.consume_changes()
        self.layout()

    def receive(self, event):
        view = event["view"]
        if view != self.active_view() or self.app.closing:
            return
        tree = self.trees[view]
        ids = tuple(iid for iid in event["selected"] if tree.exists(iid))
        if tree.selection() != ids:
            tree.selection_set(ids)
        focus = event.get("focus") or event.get("id") or ""
        tree.focus(focus if focus and tree.exists(focus) else "")
        self.selection = (tree.selection(), tree.focus())
        if event["type"] != "selection":
            self.app.root.after_idle(self.activate, event)

    def activate(self, event):
        app = self.app
        iid, view = event["id"], event["view"]
        if (not self.handle or app.closing or view != self.active_view() or app.root.grab_current()
                or not self.trees[view].exists(iid)):
            return
        if event["type"] == "double":
            if view == "downloads":
                app.queue_detail_by_id(iid)
            else:
                app.show_result_by_id(iid)
        elif event["type"] == "context":
            # Menu commands use both the live selection and focus (for single-item retry).
            # Another right click can move focus without changing a multi-selection.
            tree = self.trees[view]
            if (set(tree.selection()) != set(event.get("selected", ())) or
                    tree.focus() != (event.get("focus") or iid)):
                return
            menu = app.queue_menu if view == "downloads" else app.result_menu
            if view == "downloads":
                app.prepare_queue_menu(menu)
            else:
                app.prepare_result_menu(menu)
            try:
                menu.tk_popup(round(app.root.winfo_rootx() + event["root_x"]),
                              round(app.root.winfo_rooty() + event["root_y"]))
            finally:
                menu.grab_release()

    def press(self, event):
        return bool(self.handle and self.lib.mw_table_press(self.handle, json.dumps(event).encode()))

    def snapshot(self):
        return json.loads(self.lib.mw_table_snapshot(self.handle)) if self.handle else {}

    def close(self):
        if self.handle:
            self.lib.mw_table_detach(self.handle)
            self.handle = None
