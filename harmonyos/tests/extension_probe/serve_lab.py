"""Serve one local test release to the PC simulator. No account, external network or uploads."""
import argparse
from copy import deepcopy
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import ssl
import time

from make_project import release_files

PORT = 45442
CDN = "https://release-assets.githubusercontent.com/github-production-release-asset/42/"
CASES = ("ok", "direct", "missing", "limited", "wrong-tag", "duplicate", "wrong-sum",
         "damaged", "short", "too-large", "bad-location", "twice", "slow", "offline", "slow-sum", "slow-release")


def serve(tls, hap, plugin, seconds):
    _, payload, checksum, release = release_files(hap, plugin, plugin.with_suffix(".hsp.sha256"))
    choice = tls / "case.txt"

    class Request(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, status, data=b"", location=""):
            self.send_response(status)
            self.send_header("Content-Type", "application/json" if self.path == "/release" else "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if location:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            try:
                self.dispatch()
            except (ConnectionError, TimeoutError, ssl.SSLError):
                pass  # A cancelled transfer is expected to disconnect.

        def dispatch(self):
            case = choice.read_text().strip() if choice.exists() else "ok"
            if case not in CASES or self.path not in (
                    "/release", "/sum", "/sum-cdn", "/plugin", "/plugin-cdn", "/test.hsp"):
                return self.respond(404)
            print(case, self.path, flush=True)
            if self.headers.get("Authorization") or self.headers.get("Cookie"):
                return self.respond(400)
            sidecar = checksum
            if case == "wrong-sum":
                sidecar = b"0" * 64 + sidecar[64:]
            if self.path == "/release":
                if case == "slow-release":
                    time.sleep(9)
                if case in ("missing", "limited"):
                    return self.respond(404 if case == "missing" else 429, b"{}")
                record = deepcopy(release)
                if case == "wrong-tag":
                    record["tag_name"] = "v0.1.0+windows"
                if case == "duplicate":
                    record["assets"].append(record["assets"][1])
                record["assets"][0]["digest"] = "sha256:" + sha256(sidecar).hexdigest()
                return self.respond(200, json.dumps(record).encode())
            if self.path == "/sum" and case == "slow-sum":
                time.sleep(9)
            if self.path in ("/sum", "/plugin") and case != "direct":
                target = CDN + self.path[1:] + "?fixture=1"
                if case == "bad-location":
                    target = "https://example.invalid/unexpected"
                return self.respond(302, location=target)
            if self.path in ("/sum", "/sum-cdn"):
                return self.respond(200, sidecar)
            if case == "twice":
                return self.respond(302, location=CDN + "plugin?fixture=1")
            if case == "offline":
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            if case == "slow":
                time.sleep(9)
            content = payload
            if case == "damaged":
                content = bytes([payload[0] ^ 1]) + payload[1:]
            if case == "short":
                content = payload[:-1]
            if case == "too-large":
                content = payload + b"!"
            return self.respond(200, content)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tls / "server.pem", tls / "server.key")
    with ThreadingHTTPServer(("127.0.0.1", PORT), Request) as httpd:
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
        httpd.timeout = 0.5
        print("Ready", len(payload), sha256(payload).hexdigest(), flush=True)
        limit = time.monotonic() + seconds
        while time.monotonic() < limit and not (tls / "stop").exists():
            httpd.handle_request()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, epilog="case.txt choices: " + ", ".join(CASES))
    for name in ("tls", "hap", "plugin"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    serve(args.tls, args.hap, args.plugin, args.seconds)
