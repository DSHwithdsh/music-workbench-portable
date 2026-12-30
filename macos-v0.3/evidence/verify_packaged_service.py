"""Test the DMG worker, exact component and separate CLI together on a fresh runner."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import tempfile

from verify_navidrome import Client, Server, digest
from verify_assistant_cli import exercise as verify_pair

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"extensions/navidrome"))
import nd_service
from extension_host import Store, NAVIDROME_SHA256
import mac_update


def exercise(work, args):
    mac_update.validate(args.app, "0.4.1")
    assert digest(args.component) == NAVIDROME_SHA256
    exe = args.app/"Contents/MacOS/MusicWorkbench"
    admin = work/"管理员工作台"
    admin.mkdir()
    store = Store(admin)
    store.install(args.component.read_bytes())
    store.enable()
    music = work/"独立曲库"
    music.mkdir()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    client = Client(store, exe)
    def deploy(action, **params):
        return client.call("deploy", action=action, port=port, **params)
    try:
        assert deploy("probe", music=str(music))["mode"] == "new"
        state = deploy("install", music=str(music), package=str(args.archive))
        assert state["owned"] and not state["lan"] and state["running"] and state["version"] == "0.65.0"
        assert nd_service.owned()["id"] == state["deployment"]
        server = Server(nd_service.PROGRAM, work/"server-fixture")
        server.url = f"http://127.0.0.1:{port}"
        assert state["url"] == server.url
        server.web("/auth/createAdmin", {"username":server.user, "password":server.password,
                                         "name":"QA", "email":"qa@example.invalid"})
    finally:
        client.close()
    assert nd_service.job() and server.api("ping")["status"] == "ok"
    print("PASS app worker installed the official archive, created a loopback server and left it running on exit")
    pairing = verify_pair(args.assistant, server, work, args.component, music, worker_executable=exe)
    file, = music.rglob("*.flac")
    original = digest(file)
    client.start()
    try:
        current = deploy("probe")
        assert current["running"] and current["deployment"] == state["deployment"]
        assert deploy("backup", deployment=current["deployment"])["running"]
        removed = deploy("remove", deployment=current["deployment"])
        assert not removed["owned"] and not nd_service.PROGRAM.exists() and nd_service.job() is None
        assert not nd_service.AGENT.exists() and (nd_service.DATA/"navidrome.db").exists()
        assert len(list(nd_service.BACKUPS.glob("snapshot-*/*.db"))) >= 3
        assert digest(file) == original
    finally:
        client.close()
    print("PASS same-build Mac DMG + component ZIP + assistant ZIP, backup and uninstall preserve audio and database")
    return dict(desktop="0.4.1", extension="1.1.0", extension_sha256=NAVIDROME_SHA256,
                server="0.65.0", helper="1.0.0", packaged_worker=True, packaged_helper=True,
                loopback=True, install=True, survives_exit=True, pairing=pairing,
                local_backup=True, removal=True, data_preserved=True)


if __name__ == "__main__":
    assert __debug__ and sys.platform == "darwin" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
    assert not os.path.lexists(nd_service.ROOT) and not os.path.lexists(nd_service.AGENT) and nd_service.job() is None
    parser = argparse.ArgumentParser()
    for key in ("app", "component", "assistant", "archive"):
        parser.add_argument("--"+key, type=lambda name: Path(name).resolve(strict=True), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as tmp:
        try:
            report = exercise(Path(tmp).resolve(), args)
        finally:
            if nd_service.AGENT.exists() and nd_service.RECEIPT.exists():
                nd_service.stop(nd_service.owned())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2)+"\n")
