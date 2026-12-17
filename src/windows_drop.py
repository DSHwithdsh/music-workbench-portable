"""Receive Explorer file drops on Tk's outer Windows frame."""
import ctypes as ct
from ctypes import wintypes as win
from pathlib import Path
from queue import SimpleQueue
import sys

WM_DROPFILES = 0x0233
WM_NCDESTROY = 0x0082


def selection(names, extensions):
    paths = list(dict.fromkeys(Path(name) for name in names))
    if len(paths) == 1 and paths[0].is_dir():
        return "folder", paths
    if not paths or any(p.suffix.lower() not in extensions or not p.is_file() for p in paths):
        raise ValueError("请拖入支持的音频文件，或单独拖入一个文件夹。")
    return "files", paths


if sys.platform == "win32":
    user, shell, controls = ct.windll.user32, ct.windll.shell32, ct.windll.comctl32
    ptr = ct.c_size_t
    signature = (win.HWND, win.UINT, ptr, ct.c_ssize_t)
    Subclass = ct.WINFUNCTYPE(ct.c_ssize_t, *signature, ptr, ptr)

    def api(lib, name, result, *args):
        return ct.WINFUNCTYPE(result, *args)((name, lib))

    ancestor = api(user, "GetAncestor", win.HWND, win.HWND, win.UINT)
    accept = api(shell, "DragAcceptFiles", None, win.HWND, win.BOOL)
    query = api(shell, "DragQueryFileW", win.UINT, win.HANDLE, win.UINT, win.LPWSTR, win.UINT)
    finish = api(shell, "DragFinish", None, win.HANDLE)
    install = api(controls, "SetWindowSubclass", win.BOOL, win.HWND, Subclass, ptr, ptr)
    remove = api(controls, "RemoveWindowSubclass", win.BOOL, win.HWND, Subclass, ptr)
    forward = api(controls, "DefSubclassProc", ct.c_ssize_t, *signature)
    _frames = {}

    def filenames(handle):
        for index in range(query(handle, 0xFFFFFFFF, None, 0)):
            size = query(handle, index, None, 0) + 1
            buffer = ct.create_unicode_buffer(size)
            if query(handle, index, buffer, size):
                yield buffer.value

    @Subclass
    def _receive(hwnd, message, wparam, lparam, uid, data):
        if message == WM_DROPFILES:
            # Never call Tk from the native window procedure. Copy before DragFinish.
            try:
                target = _frames.get(hwnd)
                if target and target.page:
                    target.pending.put((target.page, list(filenames(wparam))))
            finally:
                finish(wparam)
            return 0
        if message == WM_NCDESTROY:
            remove(hwnd, _receive, uid)
            _frames.pop(hwnd, None)
        return forward(hwnd, message, wparam, lparam)


class ExplorerDrop:
    def __init__(self, root):
        self.pending = SimpleQueue()
        self.page = None
        self.hwnd = None
        if sys.platform == "win32":
            root.bind("<Map>", lambda event: self.attach(root) if event.widget is root else None, add="+")
            if root.winfo_ismapped():
                self.attach(root)

    def attach(self, root):
        frame = ancestor(root.winfo_id(), 2)  # GA_ROOT
        if self.hwnd == frame and _frames.get(frame) is self:
            return
        if self.hwnd and _frames.get(self.hwnd) is self:
            accept(self.hwnd, False)
            remove(self.hwnd, _receive, id(self))
            _frames.pop(self.hwnd, None)
        self.hwnd = None
        if frame and install(frame, _receive, id(self), 0):
            self.hwnd = frame
            _frames[frame] = self
            self.enable(self.page)

    def enable(self, page):
        self.page = page if page in ("tags", "convert") else None
        if self.hwnd and _frames.get(self.hwnd) is self:
            accept(self.hwnd, bool(self.page))
