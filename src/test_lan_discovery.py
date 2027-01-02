"""Offline Navidrome discovery tests. Only the HTTP fixture opens real loopback sockets."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import subprocess
import threading
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import lan_discovery as lan
from extension_ui import ConnectionDialog


LOOPBACK = "127.0.0.1"
PING = "/rest/ping.view?f=json&v=1.16.1&c=MusicWorkbench"
REPLY = b'{"subsonic-response":{"status":"failed","type":"navidrome","serverVersion":"0.65.0"}}'
APP = b"<title>Navidrome</title><script>window.__APP_CONFIG__ = {};</script>"
EXCLUDED = ["8.8.8.8", "0.0.0.0", "169.254.1.2", "224.0.0.1", "255.255.255.255", "240.0.0.1",
            "127.0.0.2", "100.64.1.1", "192.0.2.4", "172.15.0.1", "172.32.0.1", "::1", "localhost",
            "10.2.1.0", "10.2.1.255", "192.168.1.2.example.org"]


def server(host, port=4533, local=False):
    return lan.DiscoveredServer(f"http://{host}:{port}", host, port, "0.65.0", local)


class AddressTests(unittest.TestCase):
    def test_candidates_order_cap_and_boundaries(self):
        local = ["10.2.1.9", "10.2.1.9", "192.168.1.20", "10.2.1.7", "172.31.4.5", "10.9.1.1"]
        neighbors = ["10.9.1.50", "10.2.1.9", "192.168.1.88", "10.2.1.45", "10.2.1.45", "10.2.2.10"]
        hosts = lan.candidate_hosts(EXCLUDED + local, neighbors + EXCLUDED)
        self.assertEqual(hosts[:8], [LOOPBACK, "10.2.1.9", "192.168.1.20", "10.2.1.7", "172.31.4.5",
                                     "192.168.1.88", "10.2.1.45", "10.2.1.1"])
        self.assertEqual(len(hosts), 1 + 3 * 254)
        expected = {f"{prefix}.{i}" for prefix in ("10.2.1", "192.168.1", "172.31.4") for i in range(1, 255)}
        self.assertEqual(set(hosts), expected | {LOOPBACK})
        self.assertEqual(len(lan.candidate_hosts(local, neighbors, max_subnets=1)), 255)
        self.assertEqual(lan.candidate_hosts(local, neighbors, max_subnets=0), [LOOPBACK])
        self.assertEqual(lan.candidate_hosts(EXCLUDED, local), [LOOPBACK])

    @patch.object(lan.os, "name", "nt")
    @patch.object(lan.subprocess, "run")
    def test_windows_profile_preference_and_neighbors(self, run):
        run.return_value.stdout = ("10.0.1.5 DomainAuthenticated\n192.168.1.5 Private\n"
                                   "192.168.1.5 Private\n10.0.0.6 Public\n8.8.8.8 Private")
        self.assertEqual(lan.local_private_ipv4s(), ["192.168.1.5"])
        self.assertEqual(run.call_args.kwargs["timeout"], 6)
        self.assertEqual(run.call_args.kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
        run.return_value.stdout = "10.1.0.1 DomainAuthenticated\n169.254.0.1 Private"
        self.assertEqual(lan.local_private_ipv4s(), ["10.1.0.1"])
        run.return_value.stdout = ""
        with patch.object(socket, "getaddrinfo") as lookup:
            self.assertEqual(lan.local_private_ipv4s(), [])
            lookup.assert_not_called()
        run.return_value.stdout = "10.0.0.9\n8.8.8.8\n10.0.0.9\n169.254.1.1\n192.0.2.1\n127.0.0.1"
        self.assertEqual(lan.neighbor_private_ipv4s(), ["10.0.0.9"])

    @patch.object(lan.os, "name", "nt")
    @patch.object(lan.subprocess, "run", side_effect=subprocess.TimeoutExpired("powershell", 6))
    def test_interface_fallback_and_neighbor_failure(self, run):
        addresses = ["10.0.1.10", LOOPBACK, "10.0.1.10", "172.16.2.3", "0.0.0.0", "224.0.0.1", "8.8.8.8"]
        with patch.object(socket, "getaddrinfo", return_value=[(0, 0, 0, "", (ip, 0)) for ip in addresses]):
            self.assertEqual(lan.local_private_ipv4s(), ["10.0.1.10", "172.16.2.3"])
        self.assertEqual(lan.neighbor_private_ipv4s(), [])


class ProbeTests(unittest.TestCase):
    @patch.object(socket, "create_connection")
    def test_invalid_targets_and_cancellation_never_connect(self, connect):
        for host in EXCLUDED:
            self.assertIsNone(lan.probe_navidrome(host), host)
        for port in (0, -1, 65536, True, 1.5, "4533", None):
            self.assertIsNone(lan.probe_navidrome(LOOPBACK, port))
        cancel = threading.Event()
        cancel.set()
        self.assertIsNone(lan.probe_navidrome(LOOPBACK, cancel=cancel))
        connect.assert_not_called()

    @patch.object(lan.http.client, "HTTPConnection")
    @patch.object(socket, "create_connection")
    def test_stop_before_http(self, connect, http):
        connect.side_effect = ConnectionRefusedError()
        self.assertIsNone(lan.probe_navidrome("10.0.1.1"))
        connect.side_effect = None
        cancel = threading.Event()
        connect.return_value.__exit__.side_effect = lambda *_: cancel.set()
        self.assertIsNone(lan.probe_navidrome("10.0.1.1", cancel=cancel))
        http.assert_not_called()

    @patch.object(lan, "probe_navidrome")
    def test_discover_port_filtering_local_flags_and_sort(self, probe):
        hosts = [LOOPBACK, "10.0.0.1", "10.0.0.12", "10.0.0.2"]
        probe.side_effect = lambda host, port, **kwargs: server(host, port)
        with patch.object(lan, "candidate_hosts", return_value=hosts):
            found = lan.discover_lan_servers(ports=(65535, 0, 1, 65535, 65536, False, "1"),
                                             local_ips=["10.0.0.1"], neighbors=[], max_workers=2)
        self.assertEqual(probe.call_count, 8)
        self.assertEqual(found, [server(host, port, host in hosts[:2])
                                 for host in ["10.0.0.2", "10.0.0.12", "10.0.0.1", LOOPBACK]
                                 for port in (1, 65535)])

    @patch.object(lan, "local_private_ipv4s")
    @patch.object(lan, "probe_navidrome")
    def test_cancel_stops_discovery(self, probe, interfaces):
        cancel = threading.Event()
        cancel.set()
        self.assertEqual(lan.discover_lan_servers(cancel=cancel), [])
        interfaces.assert_not_called()
        probe.assert_not_called()
        cancel.clear()
        probe.side_effect = lambda *args, **kwargs: cancel.set()
        self.assertEqual(lan.discover_lan_servers(cancel=cancel, local_ips=[], neighbors=[]), [])
        probe.assert_called_once()


class HttpTests(unittest.TestCase):
    def setUp(self):
        routes = self.routes = {PING: (200, REPLY)}
        requests = self.requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path, self.headers))
                status, body = routes.get(self.path, (404, b""))
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/app/")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        httpd = ThreadingHTTPServer((LOOPBACK, 0), Handler)
        self.port = httpd.server_port
        thread = threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(httpd.shutdown)

    def test_unauthenticated_ping_and_discovery(self):
        expected = server(LOOPBACK, self.port, True)
        self.assertEqual(lan.probe_navidrome(LOOPBACK, self.port), expected)
        self.assertEqual(lan.discover_lan_servers(ports=[self.port], local_ips=[], neighbors=[]), [expected])
        self.assertEqual([path for path, _ in self.requests], [PING, PING])
        for _, headers in self.requests:
            self.assertEqual(set(headers.keys()), {"Host", "Accept-Encoding"})

    def test_identity_in_auth_error_needs_no_web_fallback(self):
        self.routes[PING] = (401, b'{"subsonic-response":{"type":"Navidrome"}}')
        result = lan.probe_navidrome(LOOPBACK, self.port)
        self.assertEqual((result.host, result.version), (LOOPBACK, ""))
        self.assertEqual([path for path, _ in self.requests], [PING])

    def test_web_app_and_root_fallback(self):
        for status, path in ((200, "/app/"), (404, "/")):
            with self.subTest(path=path):
                self.routes.clear()
                self.requests.clear()
                self.routes[PING] = (status, b"not JSON")
                self.routes[path] = (200, APP)
                result = lan.probe_navidrome(LOOPBACK, self.port)
                self.assertEqual(result.version, "")
                self.assertEqual(result.url, f"http://{LOOPBACK}:{self.port}")
                self.assertEqual([p for p, _ in self.requests], [PING, "/app/"] + (["/"] if path == "/" else []))

    def test_unrelated_websites_and_response_limit(self):
        self.routes["/"] = (200, APP)
        for body in (b"<title>Music</title>", b"Navidrome", b"__APP_CONFIG__", b" " * 16384 + APP):
            self.routes[PING] = (200, REPLY.replace(b"navidrome", b"another"))
            self.routes["/app/"] = (200, body)
            self.assertIsNone(lan.probe_navidrome(LOOPBACK, self.port))

    def test_no_redirect_or_fallback_on_http_errors(self):
        self.routes["/app/"] = (200, APP)
        for status in (302, 401, 500):
            self.routes[PING] = (status, b"")
            self.assertIsNone(lan.probe_navidrome(LOOPBACK, self.port))
        self.assertEqual([p for p, _ in self.requests], [PING] * 3)


class DialogTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args)
        app = SimpleNamespace(interactive=True, size_window=lambda top, *a, **kw: top.withdraw())
        self.center = SimpleNamespace(root=self.root, app=app, worker=None, call=Mock(),
                                      px=lambda *args: args[0] if len(args) == 1 else args)
        self.remote = server("192.168.1.20")
        self.scan = self.enterContext(patch.object(lan, "discover_lan_servers", return_value=[self.remote]))

    def dialog(self, local=None):
        self.center.dialog = dialog = ConnectionDialog(self.center, local)
        self.addCleanup(dialog.close, force=True)
        return dialog

    def wait_for(self, condition, timeout=3):
        deadline = time.monotonic() + timeout
        while not condition():
            self.root.update()
            self.assertFalse(self.errors, self.errors)
            self.assertLess(time.monotonic(), deadline, "Tk callback timed out")
            time.sleep(0.005)

    def pump(self):
        done = threading.Event()
        self.root.after(130, done.set)
        self.wait_for(done.is_set)

    def delayed_scan(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.scan.side_effect = lambda **kwargs: [self.remote] if release.wait(3) else []
        dialog = self.dialog()
        self.wait_for(lambda: self.scan.called)
        self.assertTrue(dialog.scanning)
        self.assertTrue(dialog.scan_button.instate(["disabled"]))
        return dialog, release

    def test_automatic_scan_and_dropdown_preserve_manual_credentials(self):
        dialog = self.dialog()
        self.wait_for(lambda: bool(dialog.discovered))
        self.scan.assert_called_once_with(ports=(4533,), cancel=dialog.scan_cancel)
        self.assertEqual(dialog.url.get(), self.remote.url)
        self.assertEqual(dialog.label.get(), "局域网 Navidrome (192.168.1.20)")
        self.assertIn("v0.65.0", dialog.message.cget("text"))
        self.assertEqual((dialog.user.get(), dialog.secret.get()), ("", ""))
        dialog.user.insert(0, "manual")
        dialog.secret.insert(0, "typed")
        self.scan.return_value = [self.remote, server(LOOPBACK, local=True)]
        dialog.scan_button.invoke()
        self.wait_for(lambda: not dialog.scanning)
        dialog.url.current(1)
        dialog.url.event_generate("<<ComboboxSelected>>")
        self.assertTrue(dialog.url_edited)
        self.assertEqual(dialog.label.get(), "本机 Navidrome")
        dialog.label.insert("end", " custom")
        dialog.url.current(0)
        dialog.url.event_generate("<<ComboboxSelected>>")
        self.assertEqual(dialog.label.get(), "本机 Navidrome custom")
        self.assertEqual((dialog.user.get(), dialog.secret.get()), ("manual", "typed"))

    def test_edit_during_scan_and_custom_port_rescan(self):
        dialog, release = self.delayed_scan()
        custom = "https://music.example.org:8443/nd"
        dialog.url.set(custom)
        dialog.label.insert(0, "My music")
        dialog.start_lan_scan()
        release.set()
        self.wait_for(lambda: not dialog.scanning)
        self.assertEqual(self.scan.call_count, 1)
        self.assertEqual(dialog.url.get(), custom)
        self.assertEqual(dialog.label.get(), "My music")
        self.assertEqual(tuple(dialog.url.cget("values")), (self.remote.url,))
        dialog.scan_button.invoke()
        self.wait_for(lambda: not dialog.scanning)
        self.assertEqual(self.scan.call_args.kwargs["ports"], (4533, 8443))

    def test_close_during_scan_discards_late_result(self):
        dialog, release = self.delayed_scan()
        token = dialog.scan_cancel
        dialog.close()
        self.assertTrue(token.is_set())
        release.set()
        self.pump()
        self.assertTrue(dialog.closed)
        self.assertFalse(dialog.discovered)
        self.assertFalse(dialog.top.winfo_exists())

    def test_close_before_automatic_scan_cancels_timer(self):
        dialog = self.dialog()
        dialog.close()
        self.pump()
        self.scan.assert_not_called()

    def test_failed_scan_allows_retry_and_preserves_custom_label(self):
        self.scan.side_effect = OSError("unavailable")
        dialog = self.dialog()
        self.wait_for(lambda: self.scan.called and not dialog.scanning)
        self.assertFalse(dialog.scan_button.instate(["disabled"]))
        self.assertEqual(dialog.discovered, {})
        dialog.label.insert(0, "Home")
        self.scan.side_effect = None
        dialog.scan_button.invoke()
        self.wait_for(lambda: not dialog.scanning)
        self.assertEqual(dialog.label.get(), "Home")
        self.assertEqual(dialog.url.get(), self.remote.url)

    def test_login_and_step_two_cancel_scan(self):
        dialog, release = self.delayed_scan()
        dialog.discover()
        self.assertTrue(dialog.scan_cancel.is_set())
        self.assertFalse(dialog.scan_button.instate(["disabled"]))
        dialog.start_lan_scan()
        dialog.connected(dict(url=self.remote.url, folders=[dict(name="Music", id=1)],
                              admin=False, user="manual", version="0.65.0"))
        self.assertTrue(dialog.scan_cancel.is_set())
        self.assertEqual(dialog.step, 2)
        release.set()
        self.pump()
        self.assertFalse(dialog.discovered)
        self.assertIn("manual", dialog.message.cget("text"))

    def test_no_automatic_scan_with_local_or_noninteractive(self):
        dialog = self.dialog({"url": "http://127.0.0.1:7777"})
        self.pump()
        self.scan.assert_not_called()
        self.assertEqual(dialog.url.get(), "http://127.0.0.1:7777")
        dialog.close()
        self.center.app.interactive = False
        dialog = self.dialog()
        self.pump()
        self.scan.assert_not_called()
        dialog.set_busy(True, "busy")
        self.assertTrue(dialog.scan_button.instate(["disabled"]))
        dialog.set_busy(False, "")
        self.scan.return_value = []
        dialog.scan_button.invoke()
        self.wait_for(lambda: not dialog.scanning)
        self.assertIn("未在局域网", dialog.message.cget("text"))
        self.assertFalse(dialog.scan_button.instate(["disabled"]))


if __name__ == "__main__":
    unittest.main()
