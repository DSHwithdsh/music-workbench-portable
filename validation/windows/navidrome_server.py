"""Ephemeral loopback fixture. No input from a user's Navidrome or MusicWorkbench."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler

LOCAL = build_opener(ProxyHandler({}))


class Server:
    def __init__(self, exe, base):
        self.exe = Path(exe).resolve(strict=True)
        self.base = Path(base).resolve()
        self.base.mkdir()
        self.data = self.base / "db"
        self.music = self.base / "曲库 & [测试]"
        self.data.mkdir()
        self.music.mkdir()
        self.user = "mwcheck"
        self.password = secrets.token_hex(18)
        self.proc = None
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/qa"
        self.env = {k:v for k,v in os.environ.items() if not k.upper().startswith("ND_")}
        self.env.update(TEMP=str(self.base), TMP=str(self.base), TMPDIR=str(self.base),
                        ND_ENABLEINSIGHTSCOLLECTOR="false", ND_ENABLEEXTERNALSERVICES="false",
                        ND_ENABLEAVATAR="false", ND_ENABLESHARING="false", ND_ENABLESTARRATING="false",
                        ND_DATAFOLDER=str(self.data), ND_MUSICFOLDER=str(self.music),
                        ND_SCANNER_WATCHERWAIT="0s", ND_SCANNER_SCHEDULE="0",
                        ND_BACKUP_PATH=str(self.base/"backups"), ND_LOGLEVEL="warn",
                        ND_FFMPEGPATH=str(self.exe.with_name("ffmpeg.exe")))

    def web(self, path, fields=None, token=None):
        headers = {"Content-Type":"application/json"}
        if token:
            headers["X-ND-Authorization"] = "Bearer " + token
        data = None if fields is None else json.dumps(fields).encode()
        with LOCAL.open(Request(self.url + path, data=data, headers=headers), timeout=4) as r:
            return json.load(r)

    def start(self, create=True):
        with (self.base/"server.log").open("ab") as stream:
            self.proc = subprocess.Popen([self.exe, "-n", "--address=127.0.0.1", f"--port={self.port}",
                                          "--baseurl=/qa"], cwd=self.base, env=self.env, stdout=stream,
                                         stderr=stream, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(200):
                if self.proc.poll() is not None:
                    raise RuntimeError("Test server failed to start")
                try:
                    with LOCAL.open(self.url+"/ping", timeout=.4) as resp:
                        if resp.status == 200:
                            break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError("Loopback Navidrome is not ready")
            if create:
                self.web("/auth/createAdmin", {"username":self.user, "password":self.password,
                                               "name":"QA", "email":"qa@example.invalid"})
            return self
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            self.proc.wait(10)
            self.proc = None
            time.sleep(.4)  # Let Windows release transient SQLite handles before removing the fixture.

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.stop()

    def command(self, *args):
        return subprocess.run([self.exe, "-n", *args], cwd=self.base, env=self.env, capture_output=True,
                              creationflags=subprocess.CREATE_NO_WINDOW, timeout=45, check=True)

    def api(self, name, /, **kw):
        salt = secrets.token_hex(12)
        token = hashlib.md5((self.password + salt).encode()).hexdigest()
        form = dict(u=self.user, t=token, s=salt, c="WorkbenchQA", v="1.16.1", f="json", **kw)
        with LOCAL.open(self.url + "/rest/" + name, data=urlencode(form).encode(), timeout=10) as r:
            return json.load(r)["subsonic-response"]
