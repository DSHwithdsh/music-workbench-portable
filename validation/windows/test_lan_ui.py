"""Hidden Tk window, synthetic adapters, no changes to clipboard or services."""
from pathlib import Path
import sys
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import extension_tools_ui as ui


class AddressTests(unittest.TestCase):
    def test_filter(self):
        output = b"127.0.0.1\n0.0.0.0\n169.254.9.1\n::1\n192.168.1.2\n192.168.1.2\n10.0.0.2\n"
        with patch.object(ui.subprocess, "run", return_value=Mock(stdout=output)):
            self.assertEqual(ui.lan_addresses(5555), ["http://192.168.1.2:5555", "http://10.0.0.2:5555"])

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        t = self.tool = ui.Tools.__new__(ui.Tools)
        t.top = self.root
        t.closed = t.busy = False
        t.px = lambda *args: args[0] if len(args) == 1 else args
        t.deploy = t.status = Mock()
        t.deployment(self.root)
        self.data = dict(owned=True, running=True, lan=True, port=5555, version="test",
                         url="http://127.0.0.1:5555", music="", program="", data="", backups="")

    def show(self, addresses, **changes):
        t = self.tool
        callbacks = []
        with patch.object(ui, "lan_addresses", return_value=addresses), patch.object(
            ui.threading, "Thread", side_effect=lambda target, daemon: Mock(start=target)
        ), patch.object(self.root, "after", side_effect=lambda ms, fn: callbacks.append(fn)):
            t.show_server(dict(self.data, **changes))
        return callbacks

    def test_choose_and_copy(self):
        urls = ["http://192.168.1.2:5555", "http://10.0.0.2:5555"]
        self.show(urls)[0]()
        t = self.tool
        self.assertEqual(t.address.get(), urls[0])
        t.address.current(1)
        with patch.object(self.root, "clipboard_clear"), patch.object(self.root, "clipboard_append") as copy:
            t.copy_address.invoke()
            copy.assert_called_once_with(urls[1])
        self.assertEqual(t.server["url"], self.data["url"])

    def test_refresh_and_disabled(self):
        late = self.show(["http://10.0.0.2:5555"])[0]
        self.assertFalse(self.show([], lan=False))
        late()
        self.assertIn("仅本机", self.tool.address.get())
        self.assertFalse(self.show([], running=False))
        self.assertIn("停止", self.tool.address.get())
        for result, text in [([], "未找到"), (None, "失败")]:
            self.show(result)[0]()
            self.assertIn(text, self.tool.address.get())
            self.assertTrue(self.tool.copy_address.instate(["disabled"]))
        self.show([], owned=False, mode="existing", detail="test")
        self.assertFalse(self.tool.address_row.winfo_manager())


if __name__ == "__main__":
    unittest.main()
