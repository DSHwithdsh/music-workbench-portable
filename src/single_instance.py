"""One Windows desktop window per session, with isolated scopes for custom roots."""
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time


ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183
GA_ROOT = 2
SW_SHOW = 5
SW_RESTORE = 9
HWND_TOPMOST = wintypes.HWND(-1)
HWND_NOTOPMOST = wintypes.HWND(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040

if os.name == "nt":
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _bind(function, result, *args):
        function.argtypes = args
        function.restype = result

    _bind(kernel32.CreateMutexW, wintypes.HANDLE, wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    _bind(kernel32.CloseHandle, wintypes.BOOL, wintypes.HANDLE)
    _bind(user32.GetAncestor, wintypes.HWND, wintypes.HWND, wintypes.UINT)
    _bind(user32.GetLastActivePopup, wintypes.HWND, wintypes.HWND)
    _bind(user32.IsWindow, wintypes.BOOL, wintypes.HWND)
    _bind(user32.IsWindowVisible, wintypes.BOOL, wintypes.HWND)
    _bind(user32.IsIconic, wintypes.BOOL, wintypes.HWND)
    _bind(user32.ShowWindow, wintypes.BOOL, wintypes.HWND, ctypes.c_int)
    _bind(user32.BringWindowToTop, wintypes.BOOL, wintypes.HWND)
    _bind(user32.SetForegroundWindow, wintypes.BOOL, wintypes.HWND)
    _bind(user32.SetWindowPos, wintypes.BOOL, wintypes.HWND, wintypes.HWND,
          ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
    _bind(user32.AllowSetForegroundWindow, wintypes.BOOL, wintypes.DWORD)
    _bind(user32.EnumWindows, wintypes.BOOL, EnumWindowsProc, wintypes.LPARAM)
    _bind(user32.GetWindowThreadProcessId, wintypes.DWORD, wintypes.HWND, wintypes.LPDWORD)
    _bind(user32.GetWindowTextW, ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)


def _scope(root=None, scope_name=None):
    # Source and frozen copies share the desktop scope unless explicitly isolated.
    name = "Local\\MusicWorkbench-SingleInstance"
    if scope_name is None:
        override = os.environ.get("MUSIC_WORKBENCH_ROOT", "").strip()
        if not override or (getattr(sys, "frozen", False)
                            and Path(override).resolve() == Path(sys.executable).resolve().parent):
            return name, "instance-global.json", True
        scope_name = str(Path(override).resolve()).casefold()
    digest = hashlib.sha256(str(scope_name).encode("utf-8")).hexdigest()[:16]
    return f"{name}-{digest}", f"instance-{digest}.json", False


def _is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _window_pid(hwnd):
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
    return owner.value


def _find_by_title():
    found = None
    title = ctypes.create_unicode_buffer(512)

    @EnumWindowsProc
    def visit(hwnd, unused):
        nonlocal found
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = _window_pid(hwnd)
        if not pid or pid == os.getpid():
            return True
        if user32.GetWindowTextW(hwnd, title, len(title)) and "Music 工作台" in title.value:
            found = pid, hwnd
            return False
        return True

    user32.EnumWindows(visit, 0)
    return found


class SingleInstance:
    def __init__(self, root=None, *, scope_name=None, state_dir=None):
        self.mutex_name, state_name, self._allow_title_fallback = _scope(root, scope_name)
        # Keep the original directory too, since resolve() follows junctions.
        if state_dir is None:
            self._directory = Path(tempfile.gettempdir()).resolve() / "MusicWorkbench"
            self.state_path = self._directory / state_name
        else:
            self._directory = Path(state_dir).absolute()
            self.state_path = self._directory.resolve() / state_name
        self._handle = None

    def acquire(self) -> bool:
        if os.name != "nt" or self._handle:
            return True
        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        last_error = ctypes.get_last_error()
        if not handle:
            if last_error != ERROR_ACCESS_DENIED:
                return True
        elif last_error == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
        else:
            self._handle = handle
            return True
        self.activate_existing()
        return False

    def _safe_path(self):
        parent = self.state_path.parent
        if self._directory != parent and _is_link(self._directory):
            return False
        return not _is_link(parent) and not _is_link(self.state_path)

    def _read_state(self):
        try:
            if self._safe_path():
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except (OSError, ValueError, RecursionError):
            pass
        return {}

    def register_window(self, root_or_hwnd) -> None:
        if os.name != "nt":
            return
        try:
            raw = int(root_or_hwnd.winfo_id() if hasattr(root_or_hwnd, "winfo_id") else root_or_hwnd)
            if raw <= 0 or not self._safe_path():
                return
            top = user32.GetAncestor(wintypes.HWND(raw), GA_ROOT) or raw
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            temp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.state_path.parent,
                                               delete=False)
            try:
                with temp:
                    json.dump({"pid": os.getpid(), "hwnd": int(top)}, temp)
                os.replace(temp.name, self.state_path)
            finally:
                Path(temp.name).unlink(missing_ok=True)
        except Exception:
            # A destroyed Tk window or unavailable temp directory must not abort startup.
            pass

    def _registered_window(self):
        data = self._read_state()
        pid, hwnd = data.get("pid"), data.get("hwnd")
        if (type(pid) is int and pid > 0 and pid != os.getpid()
                and type(hwnd) is int and 0 < hwnd <= ctypes.c_size_t(-1).value
                and user32.IsWindow(hwnd) and _window_pid(hwnd) == pid):
            return pid, hwnd
        return None

    def activate_existing(self, *, timeout=1.5) -> bool:
        if os.name != "nt":
            return False
        deadline = time.monotonic() + timeout
        while True:
            window = self._registered_window()
            remaining = deadline - time.monotonic()
            if window or remaining <= 0:
                break
            time.sleep(min(0.05, remaining))
        if not window and self._allow_title_fallback:
            window = _find_by_title()
        if not window:
            return False

        pid, hwnd = window
        popup = user32.GetLastActivePopup(hwnd)
        target = popup if popup and user32.IsWindow(popup) else hwnd
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        elif not user32.IsWindowVisible(hwnd):
            user32.ShowWindow(hwnd, SW_SHOW)
        if target != hwnd:
            if user32.IsIconic(target):
                user32.ShowWindow(target, SW_RESTORE)
            elif not user32.IsWindowVisible(target):
                user32.ShowWindow(target, SW_SHOW)

        user32.AllowSetForegroundWindow(wintypes.DWORD(pid))
        user32.BringWindowToTop(target)
        focused = bool(user32.SetForegroundWindow(target))
        if not focused:
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            try:
                user32.SetWindowPos(target, HWND_TOPMOST, 0, 0, 0, 0, flags)
            finally:
                user32.SetWindowPos(target, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
            user32.BringWindowToTop(target)
            user32.SetForegroundWindow(target)
        return True

    def release(self) -> None:
        if os.name != "nt":
            return
        try:
            if self._read_state().get("pid") == os.getpid():
                self.state_path.unlink()
        except OSError:
            pass
        finally:
            if self._handle:
                kernel32.CloseHandle(self._handle)
                self._handle = None
