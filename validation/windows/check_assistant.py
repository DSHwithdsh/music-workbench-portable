"""Standalone test of a non-admin helper, using only local synthetic data."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import argparse
import json
import subprocess
import os
import tempfile
import threading
import uuid
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("src", "extensions/navidrome", "tools/navidrome_assistant")]
import server
from nd_engine import _open_db
from nd_api import Access
from nd_sync import get_setting
import nd_remote
from extension_host import Store


def denied(go):
    try:
        go()
    except (server.Denied, Access, ValueError, OSError):
        return
    raise AssertionError("unexpected permission")


def suite(tmp, ffmpeg=None):
    home = tmp / "state"
    root = tmp / "曲库"
    root.mkdir()
    log = tmp / "fake.log"
    log.write_text(
        "2030-01-10T10:30:00 info scanner private=synthetic-secret\nwarn backup fake-private-path", "utf8"
    )
    server.init(home, root, "3", ["upload", "logs"], log=log)
    address = ("127.0.0.1", 0)
    h = server.Server(home, *address)
    thread = threading.Thread(target=h.serve_forever, daemon=True)
    thread.start()
    db = _open_db(tmp / "queue.sqlite")
    try:
        port = h.server_address[1]
        d = SimpleNamespace(
            profile=dict(library="3", url="http://127.0.0.1:4533"),
            key=uuid.uuid4().hex,
            api=Mock(),
            store=Store(tmp),
            db=db,
        )
        remote = nd_remote.Assistant(
            SimpleNamespace(stop=threading.Event(), cancel=None, progress=lambda _: None)
        )
        url = f"https://127.0.0.1:{port}"
        auth = dict(url=url, **server.invitation(home))
        pin = auth["pin"]

        def pair(**values):
            return remote.handle(d, "pair", device="Windows QA", **dict(auth, **values))

        denied(lambda: pair(pin="0" * 64))
        assert server.read(home / "invite")["tries"] == 0
        denied(lambda: pair(code="f" * 16 if auth["code"] != "f" * 16 else "e" * 16))
        paired = pair()
        assert paired["total"] >= paired["free"] > 0
        assert not (home / "invite").exists()
        denied(
            lambda: nd_remote.request(
                d, dict(url=url, pin=pin), "pair", params=dict(device="test", code=auth["code"])
            )
        )
        denied(lambda: nd_remote.request(d, dict(url=url, pin=pin), "status"))
        config = get_setting(d, "assistant")
        assert "ENCRYPTED PRIVATE KEY" in config["pem"]
        assert config["password"].encode() not in (tmp / "queue.sqlite").read_bytes()
        assert remote.handle(d, "status")["version"] == server.VERSION
        print(
            "PASS non-admin TLS 1.3, server pin before code, one-use invite, client certificate, encrypted state"
        )
        denied(lambda: remote.handle(d, "upgrade"))
        denied(lambda: nd_remote.request(d, config, "exec"))
        denied(lambda: remote.handle(d, "restart"))
        denied(lambda: remote.handle(d, "backup"))
        logs = json.dumps(remote.handle(d, "logs"))
        assert "scanner" in logs and "synthetic-secret" not in logs and "private" not in logs
        for invalid in ("../x.flac", "C:/x.flac", ".hidden/x.flac", "x.bat", "dir/NUL.flac", "x.flac:ads"):
            denied(lambda: server.destination(root, invalid))
        print("PASS least privilege, no generic RPC or upgrade, scrubbed logs, root and path protections")
        sample = tmp / "合成.flac"
        sample.write_bytes(b"fLaC" + os.urandom(750000))
        relative = "QA/合成.flac"

        def send(expected):
            return nd_remote.request(
                d,
                config,
                "upload",
                upload=(sample, relative, expected),
                stop=threading.Event(),
                progress=lambda _: None,
            )

        denied(lambda: send("0" * 64))
        assert not (root / relative).exists() and not list(root.rglob("*.part"))
        result = send(server.hash_file(sample))
        assert result["bytes"] == sample.stat().st_size and server.hash_file(
            root / relative
        ) == server.hash_file(sample)
        denied(lambda: send(server.hash_file(sample)))
        assert [
            row["result"] for row in remote.handle(d, "audit")["history"] if row["action"] == "upload"
        ] == ["begin", "failed", "begin", "ok"]
        print("PASS chunk hashes, failed whole-file digest, atomic upload, no overwrite, audit")
        if ffmpeg:
            # Go through the same verify -> hash -> stream -> scan path as the desktop command.
            audio = tmp / "助手 实测.flac"
            subprocess.run([str(ffmpeg), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=937:sample_rate=44100:duration=2", str(audio)],
                           check=True, timeout=30)
            d.ffmpeg = ffmpeg
            result = remote.handle(d, "upload", file=str(audio), relative="测试/" + audio.name)
            uploaded = root / "测试" / audio.name
            assert result["sha256"] == server.hash_file(audio) == server.hash_file(uploaded)
            assert result["bytes"] == audio.stat().st_size == uploaded.stat().st_size
            d.api.scan.assert_called_once_with(d.profile, ["测试"])
            denied(lambda: remote.handle(d, "upload", file=str(audio), relative="测试/" + audio.name))
            assert not list(root.rglob("*.part"))
            print("PASS real FLAC via Assistant.handle, verified file, scan, and no overwrite")
        assert remote.handle(d, "forget")["revoked"]
        denied(lambda: nd_remote.request(d, config, "status"))
        assert not get_setting(d, "assistant")
        auth.update(server.invitation(home))
        auth2 = pair()
        server.revoke(home, auth2["id"])
        denied(lambda: remote.handle(d, "status"))
        path = home / "operations.jsonl"
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b'"action":"init"', b'"action":"fake"'))
        denied(lambda: server.history(home))
        print("PASS client and server revocation plus audit tamper detection")
    finally:
        db.close()
        h.shutdown()
        h.server_close()
        thread.join(5)


if __name__ == "__main__":
    if not server.standard_user():
        raise SystemExit("This test requires a standard (non-administrator) user.")
    parser = argparse.ArgumentParser()
    parser.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as scratch:
        suite(Path(scratch).resolve(), args.ffmpeg)
