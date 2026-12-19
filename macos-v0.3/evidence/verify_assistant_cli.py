"""Pair a real unpacked assistant with a disposable worker. Never log tokens."""
from pathlib import Path
import os
import re
import signal
import subprocess
import sys
import tempfile

from verify_navidrome import Client, digest, encode


def exercise(executable, server, work, component, music, *, worker_executable=None):
    assert __debug__ and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted" and sys.platform == "darwin"
    from extension_host import Store
    from music_core import Settings
    import nd_service
    assert nd_service.owned()["music"] == str(music)
    app = work/"助手客户端"
    app.mkdir()
    store = Store(app)
    store.install(Path(component).read_bytes())
    store.enable()
    client = Client(store, worker_executable)
    proc = None
    try:
        key = client.connect(server, "QA management", "")
        info = client.call("status")["profiles"][0]
        assert info["id"] == key
        home = work/"助手私有目录"
        command = [executable, "--state", home]
        def call(*args):
            return subprocess.run([*command, *args], cwd=work, capture_output=True, check=True,
                                  timeout=40, env={"HOME":str(Path.home()),"PATH":"/usr/bin:/bin"}).stdout.decode()
        call("init", "--music", music, "--library", str(info["library"]), "--allow", "upload",
             "--allow", "backup", "--allow", "restart", "--allow", "logs", "--log", nd_service.LOG)
        output = call("invite")
        pin = re.search(r"SHA-256 ([0-9a-f]{64})", output)[1]
        token = re.search(r" ([0-9a-f]{16})\s*$", output)[1]
        del output
        proc = subprocess.Popen([*command, "serve", "--port", "0"], cwd=work, start_new_session=True,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env={"HOME":str(Path.home()),"PATH":"/usr/bin:/bin"})
        header = proc.stdout.readline().decode()
        port = int(re.search(r"'127.0.0.1', ([0-9]+)", header)[1])
        def invoke(action, **kw):
            return client.call("assistant", action=action, profile=key, **kw)
        pair = invoke("pair", url=f"https://127.0.0.1:{port}", pin=pin, code=token, device="Mac QA")
        assert pair["free"] > 0 and not (home/"invite").exists()
        assert token not in "".join(client.replies)
        assert "Mac QA" in call("devices")
        client.close()
        client.start()
        assert invoke("local")["paired"] and invoke("status")["version"] == "1.0.0"
        assert "logs" in invoke("logs")
        sample = encode(Settings().ffmpeg, work/"助手发送.flac", "助手发送", 2)
        rel = "助手/" + sample.name
        result = invoke("upload", file=str(sample), relative=rel)
        assert result["sha256"] == digest(sample) == digest(music/rel)
        assert invoke("upload", file=str(sample), relative=rel, fail=True)
        assert invoke("upgrade", fail=True)
        assert invoke("backup")["size"] > 4096
        assert invoke("restart")["restarted"]
        assert invoke("audit")["history"]
        assert invoke("forget")["revoked"] and not call("devices").strip()
        assert not invoke("local")["paired"]
        assert all(token.encode() not in file.read_bytes() and server.password.encode() not in file.read_bytes()
                   for file in store.state.rglob("*") if file.is_file() and file.name != "worker.lock")
    finally:
        client.close()
        if proc is not None:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            proc.wait(30)
    print("PASS standalone arm64 CLI pair, reopen, capacity, scrubbed logs, exclusive upload, backup, restart and revocation")
    return dict(packaged=True, pair=True, reopen=True, capacity=True, logs=True, upload=True,
                no_replace=True, no_upgrade=True, backup=True, restart=True, revoke=True)
