"""A real, short-lived SFTP v3 endpoint confined to a synthetic Navidrome fixture."""

import asyncio
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import threading

import asyncssh


@contextmanager
def ssh_fixture(root, music):
    server_key = asyncssh.generate_private_key("ssh-ed25519")
    user_key = asyncssh.generate_private_key("ssh-ed25519")

    class Session(asyncssh.SSHServer):
        def begin_auth(self, username):
            return True

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == "mwtest" and key == user_key.convert_to_public()

    identity = root / "private-qa-key"
    identity.write_bytes(user_key.export_private_key("openssh"))
    system = Path(os.environ["SystemRoot"]) / "System32"
    user = subprocess.check_output([system / "whoami.exe", "/user", "/fo", "csv", "/nh"]).decode(
        errors="ignore"
    )
    sid = user.strip().split('","')[-1].strip('"')
    if not sid.startswith("S-1-"):
        raise RuntimeError("Unable to set private test-key permissions")
    for args in (["/setowner", "*" + sid], ["/inheritance:r"], ["/grant:r", "*" + sid + ":F"]):
        subprocess.run([system / "icacls.exe", identity, *args], check=True, capture_output=True, timeout=8)
    hosts = root / "known hosts"
    loop = asyncio.new_event_loop()
    worker = threading.Thread(target=loop.run_forever, daemon=True)
    worker.start()

    async def start():
        return await asyncssh.create_server(
            Session,
            "127.0.0.1",
            0,
            server_host_keys=[server_key],
            sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=str(music.parent)),
        )

    server = asyncio.run_coroutine_threadsafe(start(), loop).result(15)
    try:
        port = server.get_port()
        hosts.write_bytes(f"[127.0.0.1]:{port} ".encode() + server_key.export_public_key("openssh"))
        yield dict(
            host="127.0.0.1",
            port=port,
            user="mwtest",
            folder="/" + music.name,
            identity=str(identity),
            hosts=str(hosts),
        )
    finally:
        loop.call_soon_threadsafe(server.close)
        asyncio.run_coroutine_threadsafe(server.wait_closed(), loop).result(10)
        loop.call_soon_threadsafe(loop.stop)
        worker.join(10)
        loop.close()
