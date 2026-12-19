"""Disposable local HTTPS transport experiment. No accounts, downloader or external traffic.

The server needs only Python 3 and OpenSSL. The HAP generator copies only the public
test CA, never a key. This is not a protocol for production transfers.
"""
import argparse
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
from pathlib import Path
import re
import ssl
import struct
import subprocess
import tempfile
import time
import wave

PORT = 38471
BLOCK = 49152


def tone():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        # A deterministic triangle wave. Integer arithmetic gives identical bytes on all hosts.
        out.writeframes(b"".join(struct.pack("<h", (abs(i % 100 - 50) - 25) * 90)
                                 for i in range(44100 * 2)))
    return buf.getvalue()


def issue(directory):
    source = Path(__file__).resolve().parents[1]
    if (source / "hvigorfile.ts").is_file() and source in directory.resolve().parents:
        raise ValueError("keep all test keys outside the source tree")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    old = os.umask(0o077)
    try:
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            root = Path(temp)
            config = root / "test.cnf"
            config.write_text(
                "[req]\ndistinguished_name = dn\nprompt = no\n[dn]\nCN = MusicWorkbench disposable test\n"
                "[test_ca]\nbasicConstraints = critical,CA:TRUE,pathlen:0\n"
                "keyUsage = critical,keyCertSign,cRLSign\nsubjectKeyIdentifier = hash\n"
                "[loopback]\nbasicConstraints = critical,CA:FALSE\n"
                "keyUsage = critical,digitalSignature,keyEncipherment\nextendedKeyUsage = serverAuth\n"
                "subjectAltName = IP:127.0.0.1\nsubjectKeyIdentifier = hash\nauthorityKeyIdentifier = keyid\n",
                encoding="ascii")

            def run(*options):
                subprocess.run(["openssl", *map(str, options)], check=True, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE)

            common = ["req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256", "-config", config]
            run(*common, "-x509", "-days", "2", "-extensions", "test_ca",
                "-keyout", root / "ca.key", "-out", directory / "public-ca.pem")
            run(*common, "-subj", "/CN=127.0.0.1", "-keyout", directory / "server.key", "-out", root / "server.csr")
            run("x509", "-req", "-in", root / "server.csr", "-CA", directory / "public-ca.pem",
                "-CAkey", root / "ca.key", "-sha256", "-set_serial", "2", "-days", "2",
                "-extfile", config, "-extensions", "loopback", "-out", directory / "server.pem")
            run("verify", "-CAfile", directory / "public-ca.pem", directory / "server.pem")
    finally:
        os.umask(old)
    print("Temporary loopback TLS material created. Copy only public-ca.pem for the HAP build.")


def make(dest, ca_file):
    from simulator_project import project
    source = Path(__file__).resolve().parent / "loopback_probe/Index.ets"
    certificate = ca_file.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+-----END CERTIFICATE-----",
                        certificate) or len(certificate) + 1 > 8000:
        raise ValueError("expected one public test CA certificate")
    ssl.PEM_cert_to_DER_cert(certificate)
    project(dest, "io.github.dshwithdsh.mwbloopbacktest", "本机传输验证", source, network=True)
    raw = dest / "entry/src/main/resources/rawfile"
    raw.mkdir(parents=True)
    (raw / "public-ca.pem").write_text(certificate + "\n", encoding="ascii")
    index = dest / "entry/src/main/ets/pages/Index.ets"
    data = tone()
    index.write_text(index.read_text(encoding="utf-8").replace("EXPECTED_SHA256", sha256(data).hexdigest())
                     .replace("EXPECTED_LENGTH", str(len(data))).replace("BLOCK_BYTES", str(BLOCK))
                     .replace("SERVICE_PORT", str(PORT)), encoding="utf-8")


def serve(directory, fault, seconds):
    data = tone()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(directory / "server.pem", directory / "server.key")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") != "127.0.0.1:" + str(PORT):
                self.send_error(400)
                return
            if self.path == "/v1/ready":
                if fault == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/forbidden")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                body = b"MWB-TEST-1"
            elif self.path == "/v1/fixture.wav":
                interval = re.fullmatch(r"bytes=(\d{1,6})-(\d{1,6})", self.headers.get("Range", ""))
                if not interval:
                    self.send_error(416)
                    return
                start, end = map(int, interval.groups())
                if start < 0 or end < start or end >= len(data) or end - start >= BLOCK:
                    self.send_error(416)
                    return
                if fault == "slow" and start:
                    time.sleep(4)
                body = data[start:end + 1]
                if fault == "corrupt" and not start:
                    body = b"x" + body[1:]
                if fault == "short" and start:
                    body = body[:-1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                self.send_header("Content-Type", "audio/wav")
            else:
                self.send_error(404)
                return
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                return
            print("test response", len(body), flush=True)

    class Server(ThreadingHTTPServer):
        def get_request(self):
            sock, addr = super().get_request()
            sock.settimeout(4)
            try:
                return tls.wrap_socket(sock, server_side=True), addr
            except Exception:
                sock.close()
                raise

    # Deliberately no LAN bind option. No arbitrary paths, proxying or writes.
    with Server(("127.0.0.1", PORT), Handler) as server:
        server.timeout = 0.5
        print("Ready", PORT, "bytes", len(data), "SHA-256", sha256(data).hexdigest(), flush=True)
        limit = time.monotonic() + max(1, min(seconds, 900))
        while time.monotonic() < limit:
            server.handle_request()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    keys = commands.add_parser("issue")
    keys.add_argument("directory", type=Path)
    keys.set_defaults(run=lambda a: issue(a.directory))
    build = commands.add_parser("project")
    build.add_argument("dest", type=Path)
    build.add_argument("public_ca", type=Path)
    build.set_defaults(run=lambda a: make(a.dest, a.public_ca))
    start = commands.add_parser("serve")
    start.add_argument("directory", type=Path)
    start.add_argument("--fault", choices=("none", "corrupt", "short", "redirect", "slow"), default="none")
    start.add_argument("--seconds", type=int, default=300)
    start.set_defaults(run=lambda a: serve(a.directory, a.fault, a.seconds))
    options = parser.parse_args()
    options.run(options)
