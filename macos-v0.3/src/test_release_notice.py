from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch
import sys

from release_notice import ReleaseNotice, platform_notes


def sample(version):
    return (f"# Music 工作台 v{version}\n## 通用\n所有平台\n"
            "## Windows 安装版和便携版\n修复登录问题。\n### 详细说明\n窗口修复\n"
            "## Apple Silicon Mac\n苹果界面修复\n## 未识别的平台\n其他系统内容\n")


class ReleaseNoticeTests(unittest.TestCase):
    def test_only_matching_sections_and_version_are_shown(self):
        for platform, present, absent in (("darwin", "苹果界面修复", "窗口修复"),
                                          ("win32", "窗口修复", "苹果界面修复")):
            excerpt = platform_notes(sample("1.2.3"), "1.2.3", platform)
            self.assertIn("所有平台", excerpt)
            self.assertIn(present, excerpt)
            self.assertNotIn(absent, excerpt)
            self.assertNotIn("其他系统内容", excerpt)
        self.assertEqual(platform_notes(sample("1.2.3"), "1.2.4", "darwin"), "")

    @unittest.skipUnless(sys.platform == "darwin", "Mac bundle")
    def test_current_mac_first_launch_and_platform_filter(self):
        with TemporaryDirectory() as tmp:
            root = tk.Tk()
            self.addCleanup(root.destroy)
            notice = ReleaseNotice(root, tmp)
            text = notice.show(automatic=True)
            root.update()
            self.assertTrue(text.winfo_ismapped())
            self.assertTrue(text.tag_ranges("bullet"))
            body = text.get("1.0", "end")
            self.assertIn("Apple Silicon Mac", body)
            self.assertNotIn("Windows 安装版和便携版", body)
            self.assertNotIn("WSL", body)
            self.assertIn("智能歌单", body)
            self.assertIn("缓存与存储管理", body)
            self.assertIn("废纸篓", body)
            self.assertIn("1.2.0", body)
            self.assertNotIn("MSI", body)
            notice.dialog.destroy()
            self.assertIsNone(ReleaseNotice(root, tmp).show(automatic=True))

    def test_close_mute_and_reenable_across_versions(self):
        with TemporaryDirectory() as tmp:
            state = Path(tmp) / "用户数据"
            state.mkdir()
            (state / "更新日志.md").write_text("旧缓存", encoding="utf-8")
            for version in ("9.0.1", "9.0.2", "9.0.3", "9.0.4"):
                (Path(tmp) / f"CHANGELOG-v{version}.md").write_text(sample(version), encoding="utf-8")
            bundle = patch.object(sys, "_MEIPASS", tmp, create=True)
            bundle.start()
            self.addCleanup(bundle.stop)
            root = tk.Tk()
            self.addCleanup(root.destroy)
            notice = ReleaseNotice(root, state, "9.0.1")
            platform = "苹果界面修复" if sys.platform == "darwin" else "窗口修复"
            other = "窗口修复" if sys.platform == "darwin" else "苹果界面修复"
            initial = notice.show(automatic=True).get("1.0", "end")
            self.assertTrue(notice.text.tag_ranges("title"))
            self.assertTrue(notice.text.tag_ranges("section"))
            self.assertNotIn("##", initial)
            self.assertIn(platform, initial)
            self.assertNotIn(other, initial)
            self.assertNotIn("旧缓存", initial)
            def click(name):
                row = next(child for child in notice.text.master.master.winfo_children()
                           if isinstance(child, ttk.Frame) and child is not notice.text.master)
                row.nametowidget(name).invoke()
            click("close")
            self.assertFalse(notice.dialog.winfo_exists())
            self.assertIsNone(ReleaseNotice(root, state, "9.0.1").show(automatic=True))
            self.assertEqual(notice.show().get("1.0", "end"), initial)
            click("close")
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
