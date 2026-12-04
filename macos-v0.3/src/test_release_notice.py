from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest

from release_notice import ReleaseNotice


class ReleaseNoticeTests(unittest.TestCase):
    def test_close_mute_and_reenable_across_versions(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "更新日志.md").write_text("# 测试更新\n修复登录问题。", encoding="utf-8")
            root = tk.Tk()
            self.addCleanup(root.destroy)
            notice = ReleaseNotice(root, state, "9.0.1")
            self.assertIn("修复登录", notice.show(automatic=True).get("1.0", "end"))
            def click(name):
                row = next(child for child in notice.text.frame.master.winfo_children() if isinstance(child, ttk.Frame))
                row.nametowidget(name).invoke()
            click("close")
            self.assertFalse(notice.dialog.winfo_exists())
            self.assertIsNone(ReleaseNotice(root, state, "9.0.1").show(automatic=True))
            notice = ReleaseNotice(root, state, "9.0.2")
            self.assertIsNotNone(notice.show(automatic=True))
            click("mute")
            click("close")
            notice = ReleaseNotice(root, state, "9.0.3")
            self.assertIsNone(notice.show(automatic=True))
            self.assertIsNotNone(notice.show())
            click("mute")
            click("close")
            self.assertIsNotNone(ReleaseNotice(root, state, "9.0.4").show(automatic=True))
