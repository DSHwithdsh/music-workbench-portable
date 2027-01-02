"""Offline Tk checks for the Windows Navidrome tools and extension center."""

from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import extension_ui
from extension_tools_ui import Tools


def px(*values):
    return values[0] if len(values) == 1 else values


def menu_labels(menu):
    return [
        None if menu.type(i) == "separator" else menu.entrycget(i, "label")
        for i in range(menu.index("end") + 1)
    ]


class NavidromeUITests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.errors = []
        self.root.report_callback_exception = lambda kind, error, tb: self.errors.append(error)
        self.app = SimpleNamespace(root=self.root, px=px, interactive=False, heading=Mock(), size_window=Mock())

    def tearDown(self):
        self.root.update()
        self.root.destroy()
        self.assertEqual(self.errors, [])

    def library(self):
        center = SimpleNamespace(
            root=self.root, app=self.app, px=px, current="test", call=Mock(),
            profiles={"test": dict(label="测试", library_name="曲库", url="http://127.0.0.1:4533")},
        )
        tools = Tools(center, "library")
        self.root.update()
        return tools

    def test_library_tabs_and_menus(self):
        tools = self.library()
        self.assertFalse(tools.modal)
        self.assertFalse(tools.top.transient())
        self.assertIsNone(self.root.grab_current())
        self.assertEqual(
            [tools.tabs.tab(tab, "text") for tab in tools.tabs.tabs()],
            ["曲库与歌单", "双向同步", "回收与恢复", "SFTP", "服务器助手", "智能歌单"],
        )
        for name in (
            "query", "playlist", "tracks", "rating", "local", "notice", "diff", "decision", "modes",
            "recycle_list", "sftp_local", "ssh", "helper_url", "pin", "pair_code", "device", "output", "smart",
        ):
            self.assertIsNotNone(getattr(tools, name), name)
        for tab in tools.tabs.tabs()[:5]:
            banner = tools.tabs.nametowidget(tab).pack_slaves()[0]
            self.assertEqual(banner["style"], "Intro.TFrame")
            self.assertTrue(banner.pack_slaves()[0]["text"])
        self.assertEqual(menu_labels(tools.track_menu), [
            "试听", "停止", "设为智能歌单参考", None, "收藏", "取消收藏", None, "加入当前歌单", "移出当前歌单",
        ])
        self.assertEqual(menu_labels(tools.diff_menu), ["查看校验摘要", "按当前所选方式处理…"])
        tools.center.call.assert_not_called()

    def test_smart_dialog_dismiss_leaves_library_non_modal(self):
        tools = self.library()
        dialog, _, dismiss = tools.smart.dialog("测试", 590, 320)
        self.assertIs(self.root.grab_current(), dialog)
        dismiss()
        self.assertIsNone(self.root.grab_current())

    def test_reopen_iconified_library(self):
        top = Mock()
        top.state.return_value = "iconic"
        center = SimpleNamespace(tools_window=SimpleNamespace(top=top))
        extension_ui.ExtensionCenter.tools(center, "library")
        self.assertEqual(top.method_calls, [call.state(), call.deiconify(), call.lift(), call.focus_force()])

    def test_right_click_targets_row_and_preserves_multiple_selection(self):
        tools = self.library()
        for tree, menu in ((tools.tracks, tools.track_menu), (tools.diff, tools.diff_menu)):
            tree.insert("", "end", iid="0")
            tree.insert("", "end", iid="1")
            tree.selection_set("0")
            if tree is tools.diff:
                tree.selection_add("1")
            tree.focus("0")
            with patch.object(tree, "identify_row", return_value="1"), patch.object(menu, "tk_popup") as popup:
                tree.event_generate("<Button-3>", x=10, y=40)
                popup.assert_called_once()
            self.assertEqual(tree.focus(), "1")
        self.assertEqual(tools.tracks.selection(), ("1",))
        self.assertEqual(tools.diff.selection(), ("0", "1"))
        tools.plan = {"offset": 0, "rows": [dict(hashes=[h, None], base=None) for h in ("first", "second")]}
        with patch("extension_tools_ui.messagebox.showinfo") as summary:
            tools.diff_menu.invoke(0)
            self.assertIn("second", summary.call_args.args[1])
        with patch.object(tools, "apply_sync") as apply:
            tools.diff_menu.invoke(1)
            apply.assert_called_once_with(tools.modes[tools.decision.get()])

    def test_pair_settings_toggle(self):
        tools = self.library()
        frame = tools.pair_frame
        order = frame.master.pack_slaves()
        self.assertIn(frame, order)
        self.assertEqual(len(frame.pack_slaves()), 4)
        tools.device.set("测试设备")
        tools.toggle_pair_button.invoke()
        self.assertFalse(frame.winfo_manager())
        self.assertEqual(tools.toggle_pair_button["text"], "配对设置 ▾")
        tools.toggle_pair()
        self.assertEqual(frame.master.pack_slaves(), order)
        self.assertEqual(tools.toggle_pair_button["text"], "配对设置 ▴")
        self.assertEqual(tools.device.get(), "测试设备")

    def test_extension_center(self):
        page = ttk.Frame(self.root)
        page.pack()
        # Inherit the temp folder ACL so restricted Windows tokens can clean up.
        directory = Path(tempfile.gettempdir()) / f"navidrome-ui-{uuid4().hex}"
        directory.mkdir()
        self.addCleanup(directory.rmdir)
        with patch.object(extension_ui, "Store", return_value=extension_ui.Store(directory)):
            center = extension_ui.ExtensionCenter(page, self.app)
        self.root.update()
        self.app.heading.assert_called_once_with(
            page, "扩展中心",
            "可选扩展：只用下载、转码和标签整理时无需安装；需要连接本机或局域网 Navidrome 音乐服务器时在此启用。",
        )
        self.assertEqual(center.manage_button["text"], "打开曲库与智能歌单")
        pages = {center.tabs.tab(tab, "text"): center.tabs.nametowidget(tab) for tab in center.tabs.tabs()}
        for name, text in (
            ("曲库搜索", "快速搜索并试听当前连接的曲库；管理歌单、双向同步或 AI 智能歌单请点击上方「打开曲库与智能歌单」。"),
            ("连接信息", "查看当前服务器连接参数、测试连通性或更新账号凭据。"),
        ):
            hint = pages[name].pack_slaves()[0]
            self.assertEqual(hint["style"], "Muted.TLabel")
            self.assertEqual(hint["text"], text)


if __name__ == "__main__":
    unittest.main()
