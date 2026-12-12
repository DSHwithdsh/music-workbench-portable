"""Local Tk contract check. Never opens a browser or launches an update process."""
import sys
from pathlib import Path
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import update_dialog as ui


def main():
    root = tk.Tk()
    try:
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            app = SimpleNamespace(root=root, activity_busy=Mock(return_value=True), service_action=None,
                                  service_checking=False, service_process=None, service_started_by_app=False,
                                  close=Mock(), release_url="")
            info = dict(tag_name="v0.3.7+windows", body="本机模拟更新")
            def button(name):
                for box in app.update_window.winfo_children():
                    for row in box.winfo_children():
                        for child in row.winfo_children():
                            if isinstance(child, ttk.Button) and child.cget("text") == name:
                                return child
                raise AssertionError(name)

            def wait(seconds):
                until = time.monotonic() + seconds
                while time.monotonic() < until:
                    root.update()
                    time.sleep(.02)

            ui.show(app, folder, info)
            button("稍后提醒").invoke()
            assert not ui.skipped(folder, info["tag_name"])
            ui.show(app, folder, info)
            button("跳过此版本").invoke()
            assert ui.skipped(folder, info["tag_name"])
            ui.show(app, folder, info)
            stage = folder / "mock" / "MusicWorkbench"
            with patch.object(ui.update, "prepare", side_effect=[ValueError("校验失败"), stage, stage]), \
                    patch.object(ui.update, "launch") as launch:
                button("立即更新").invoke()
                wait(.4)
                launch.assert_not_called()
                button("重试").invoke()
                wait(.4)
                launch.assert_not_called()
                button("取消更新").invoke()
                wait(.7)
                launch.assert_not_called()
                button("重试").invoke()
                wait(.4)
                launch.assert_not_called()
                app.activity_busy.return_value = False
                wait(.8)
                launch.assert_called_once_with(stage, folder)
                app.close.assert_called_once_with()
            print("OK: defer, skip, error, retry, busy, cancel, idle install")
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
