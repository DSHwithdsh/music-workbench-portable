"""Check both normal launches for the configured upgrade pair."""
from ctypes import POINTER, WINFUNCTYPE, byref, c_int, create_unicode_buffer, windll, wintypes
import subprocess
import time

windll.user32.IsWindow.argtypes = [wintypes.HWND]
windll.user32.IsWindowVisible.argtypes = [wintypes.HWND]
windll.user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, POINTER(wintypes.DWORD)]
windll.user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, c_int]
windll.user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


def visible_windows(pid):
    windows = {}

    @WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        windll.user32.GetWindowThreadProcessId(hwnd, byref(owner))
        if owner.value == pid and windll.user32.IsWindowVisible(hwnd):
            title = create_unicode_buffer(512)
            windll.user32.GetWindowTextW(hwnd, title, len(title))
            windows[title.value] = hwnd
        return True

    windll.user32.EnumWindows(visit, 0)
    return windows


def wait_window(proc, label):
    start = time.monotonic()
    while time.monotonic() - start < 20:
        assert proc.poll() is None
        for title, hwnd in visible_windows(proc.pid).items():
            if label in title:
                return hwnd
        time.sleep(.1)
    raise AssertionError('Window not visible: '+label)


def check(binary, state, previous, version, env):
    state.mkdir()
    notes = state/'.release-notices'
    notes.mkdir()
    (notes/(previous+'.seen')).touch()
    (state/'settings.json').write_bytes(b'{"auto_open_service_on_startup":false,"remember_service_credentials":false}')
    # A stale portable legacy alias next to the data root must not displace the bundled file.
    (state/'更新日志.md').write_text(f'# Music 工作台 v{previous}\nold_release_fixture\n', encoding='utf8')
    env = {**env, 'MUSIC_WORKBENCH_ROOT':str(state), 'MUSIC_WORKBENCH_CRED_DIR':str(state/'profile')}
    for first in (True, False):
        proc = subprocess.Popen([binary], cwd=binary.parent, env=env)
        try:
            main = wait_window(proc, '标签与歌词')
            if first:
                dialog = wait_window(proc, 'v'+version+' 更新内容')
                assert dialog != main
                windll.user32.PostMessageW(dialog, 0x10, 0, 0)
                for _ in range(40):
                    if not windll.user32.IsWindow(dialog):
                        break
                    time.sleep(.1)
                assert not windll.user32.IsWindow(dialog)
            else:
                time.sleep(2)
                assert all('更新内容' not in title for title in visible_windows(proc.pid))
            windll.user32.PostMessageW(main, 0x10, 0, 0)
            assert proc.wait(timeout=20) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    assert (notes/(previous+'.seen')).exists() and (notes/(version+'.seen')).exists()
    return {'previous_seen_retained':True, 'first_launch_visible':True, 'close_button_or_window': 'WM_CLOSE',
            'second_launch_suppressed':True, 'version':version}
