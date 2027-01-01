"""Offline Mac contracts. No login Keychain, GUI, network or clipboard access."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
import app_updater
from build_extension import build
from extension_host import NAME, NAVIDROME, NAVIDROME_SHA256, TAG, check_package
from extension_tools_ui import Tools, lan_addresses
from music_tags import match_lrc_folder, read_folder_lyric
from release_notice import platform_notes


class Network(unittest.TestCase):
    def test_active_private_interfaces_only(self):
        sample = """
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
    inet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
    inet6 fe80::abc%en0 prefixlen 64
    inet 192.168.1.9 netmask 0xffffff00
    inet 172.19.4.5 netmask 0xffffff00
    inet 172.32.0.4 netmask 0xffffff00
    inet 169.254.1.2 netmask 0xffff0000
    inet 0.0.0.0 netmask 0xff000000
    inet invalid
    status: active
en2: flags=8863<UP,BROADCAST,RUNNING,MULTICAST> mtu 1500
    inet 192.168.1.9 netmask 0xffffff00
    inet 10.5.2.3 netmask 0xffffff00
    status: active
en4: flags=8863<UP,BROADCAST,RUNNING,MULTICAST> mtu 1500
    inet 10.1.2.3 netmask 0xffffff00
    status: inactive
en7: flags=0<BROADCAST,MULTICAST> mtu 1500
    inet 10.1.2.7 netmask 0xffffff00
utun5: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1380
    inet 10.0.0.4 netmask 0xffffff00
"""
        with patch("extension_tools_ui.subprocess.run", return_value=Mock(stdout=sample.encode())) as run:
            self.assertEqual(lan_addresses(8153), ["http://192.168.1.9:8153",
                                                  "http://172.19.4.5:8153", "http://10.5.2.3:8153"])
            run.assert_called_once_with(["/sbin/ifconfig", "-a"], check=True, capture_output=True, timeout=5)
            for port in ("1234", False, 22, 65536):
                with self.assertRaises(ValueError):
                    lan_addresses(port)

    def setUp(self):
        self.t = t = Tools.__new__(Tools)
        t.top, t.address_row, t.address, t.detail = Mock(), Mock(), Mock(), Mock()
        t.copy_address, t.switch_address = Mock(), Mock()
        t.status, t.px = Mock(), lambda *args: args
        t.busy = t.closed = False
        t.server = dict(owned=True, running=True, lan=True, port=4542, url="http://192.168.5.2:4542")
        t.address.get.return_value = t.server["url"]
        def run(*, target, daemon):
            return Mock(start=target)
        self.enterContext(patch("extension_tools_ui.threading.Thread", side_effect=run))

    def test_copy_only_active_listener_and_no_implicit_rebind(self):
        t = self.t
        urls = ["http://10.0.0.5:4542", t.server["url"]]
        with patch("extension_tools_ui.lan_addresses", return_value=urls), patch.object(t, "deploy") as deploy:
            t.show_addresses(t.server)
            t.top.after.call_args.args[1]()
            t.address.current.assert_called_once_with(1)
            t.copy_lan()
            t.top.clipboard_append.assert_called_once_with(urls[1])
            t.address.get.return_value = urls[0]
            t.select_address(True)
            t.copy_lan()
            t.copy_address.configure.assert_called_with(state="disabled")
            t.switch_address.configure.assert_called_with(state="normal")
            t.top.clipboard_append.assert_called_once()
            deploy.assert_not_called()

    def test_stale_result_cannot_replace_newer_probe(self):
        t = self.t
        with patch("extension_tools_ui.lan_addresses", return_value=[t.server["url"]]):
            t.show_addresses(t.server)
            callback = t.top.after.call_args.args[1]
            t.server = dict(t.server)
            callback()
            t.address.current.assert_not_called()
            t.copy_lan()
            t.top.clipboard_append.assert_not_called()

    def test_unavailable_interface_and_read_failure(self):
        t = self.t
        for result in ([], subprocess.TimeoutExpired("ifconfig", 5), ["http://10.1.2.3:4542"]):
            with patch("extension_tools_ui.lan_addresses", side_effect=[result]):
                t.show_addresses(t.server)
                t.top.after.call_args.args[1]()
                t.copy_address.configure.assert_called_with(state="disabled")
                t.copy_lan()
                t.top.clipboard_append.assert_not_called()

    def test_stopped_unmanaged_and_loopback_never_copy(self):
        t = self.t
        for state in (dict(owned=False), dict(running=False), dict(lan=False)):
            t.server = dict(t.server, owned=True, running=True, lan=True)
            t.server.update(state)
            with patch("extension_tools_ui.lan_addresses", return_value=[t.server["url"]]) as read:
                t.show_addresses(t.server)
                if t.server["owned"] and t.server["running"]:
                    t.top.after.call_args.args[1]()
                else:
                    read.assert_not_called()
                t.copy_lan()
                t.top.clipboard_append.assert_not_called()


class Mac044(unittest.TestCase):
    def test_release_notes_and_permissions(self):
        notes = (ROOT.parent/"CHANGELOG-v0.4.4.md").read_text()
        mac = platform_notes(notes, app_updater.APP_VERSION, "darwin")
        self.assertIn("智能歌单", mac)
        self.assertIn("缓存与存储管理", mac)
        self.assertIn("废纸篓", mac)
        self.assertNotIn("Windows", mac)
        self.assertNotIn("Apple Silicon Mac", platform_notes(notes, "0.4.4", "win32"))
        self.assertEqual(TAG, "v0.4.4+macos")
        self.assertEqual(NAME, "mw-ext-navidrome-1.2.0-macos-arm64.zip")
        self.assertIn("ai:metadata-opt-in", NAVIDROME["permissions"])
        self.assertIn("server:user-launchagent", NAVIDROME["permissions"])
        self.assertEqual(NAVIDROME, json.loads((ROOT/"extensions/navidrome/manifest.json").read_text()))
        with tempfile.TemporaryDirectory() as temp:
            data = build(Path(temp)).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), NAVIDROME_SHA256)
            self.assertEqual(set(check_package(data)), {p.stem for p in (ROOT/"extensions/navidrome").glob("nd_*.py")})

    def test_ambiguous_lyrics_ignores_sidecars_and_rechecks_choices(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            audio = root/"歌曲"/"Café.flac"
            lyrics = root/"歌词"
            for name in ("乙", "甲"):
                (lyrics/name).mkdir(parents=True)
                (lyrics/name/"Cafe\u0301.LRC").write_text("[00:00.10] "+name)
                (lyrics/name/"._Cafe\u0301.LRC").write_text("ignore")
            entry = {"path": str(audio)}
            conflict = match_lrc_folder([entry], None, lyrics, threading.Event())[str(audio)]
            self.assertEqual(len(conflict.candidates), 2)
            path = conflict.candidates[0]
            picked = read_folder_lyric(path)
            self.assertFalse(picked.error)
            self.assertIn(path.parent.name, picked.text)
            path.write_text("changed")
            with self.assertRaisesRegex(ValueError, "变化"):
                picked.verify()
            path.unlink()
            path.symlink_to(conflict.candidates[1])
            self.assertTrue(read_folder_lyric(path).error)
            self.assertFalse(audio.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
