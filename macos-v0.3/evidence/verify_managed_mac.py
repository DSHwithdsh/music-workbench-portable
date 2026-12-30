"""Test only the signed Darwin binaries in a disposable macOS GUI login session."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from navidrome_server import Server
from check_navidrome_features import synth
import nd_release as releases
import nd_service as service
from nd_deploy import Deployment


def exercise(work, executable, component):
    assert not service.ROOT.exists() and not service.AGENT.exists() and service.job() is None
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        assert service.probe(port)["mode"] == "busy"
    music = work/"服务端 Music [测试]"
    music.mkdir()
    song = music/"Sample"/"示例.flac"
    synth(os.environ["MUSIC_WORKBENCH_FFMPEG"], song, "Sample")
    original = service.digest(song)
    client = Deployment(threading.Event())
    assert client.run("probe", port, music=str(music))["mode"] == "new"
    print("PASS empty user domain and port collision", flush=True)
    expected = {}
    for version in (releases.OLDER, releases.BASE):
        info = releases.release(version)
        updates = []
        archive = releases.fetch(info, work, lambda: False, updates.append)
        assert updates[-1] == 100 and updates == sorted(updates)
        expected[version] = archive
    print("PASS downloaded and verified both Darwin arm64 releases", flush=True)
    # Run the actual installer from the previous approved local archive.
    with patch.object(releases, "BASE", releases.OLDER):
        state = client.run("install", port, str(music), str(expected[releases.OLDER]))
    test = Server(service.PROGRAM, work/"synthetic")
    test.url = f"http://127.0.0.1:{port}"
    assert state["owned"] and state["running"] and state["version"] == releases.OLDER
    assert state["url"] == test.url and not state["lan"]
    key = state["deployment"]
    print("PASS launchd job, port ownership, loopback-only health and initial install", flush=True)

    def action(op, **kw):
        return client.run(op, port, deployment=key, **kw)

    def guard():
        assert service.digest(song) == original
        assert test.api("getPlaylists")["playlists"]["playlist"][0]["name"] == "QAList"
        row = test.api("getSong", id=sid)["song"]
        assert row["starred"] and int(row["userRating"]) == 4
        assert service.digest(service.CONFIG) == old_config
        assert (service.DATA/"navidrome.db").is_file()
        assert service.job()

    action("stop")
    assert service.job() is None and not service.AGENT.exists()
    try:
        service.network(service.owned(), "192.168.99.20")
    except ValueError as err:
        assert "管理员" in str(err)
    else:
        raise AssertionError("First administrator check missing")
    for bad in ("0.0.0.0", "127.0.0.1", "8.8.8.8", "::", "192.168.01.1"):
        try:
            service.private_address(bad)
        except ValueError:
            continue
        raise AssertionError("Unexpected network address accepted")
    assert service.private_address("192.168.1.80") == "192.168.1.80"
    print("PASS first-admin prerequisite and address policy without exposing a port", flush=True)
    action("start")
    test.web("/auth/createAdmin", {"username":test.user, "password":test.password,
                                   "name":"QA", "email":"qa@example.invalid"})
    old_config = service.digest(service.CONFIG)
    for i in range(60):
        if i in (0, 12, 36):
            test.api("startScan")
        rows = test.api("search3", query="Sample")["searchResult3"].get("song") or []
        if rows:
            break
        time.sleep(.5)
    assert len(rows) == 1, "Expected one temporary audio track"
    sid = rows[0]["id"]
    for op, kw in (("createPlaylist", dict(name="QAList", songId=sid)),
                   ("star", dict(id=sid)), ("setRating", dict(id=sid, rating=4))):
        assert test.api(op, **kw)["status"] == "ok"
    guard()
    action("backup")
    assert list(service.BACKUPS.glob("snapshot-*/*.db"))
    guard()
    action("restart")
    guard()
    print("PASS admin, synthetic music, playlists, favorites, rating, backup and restart", flush=True)
    # Do not depend on GitHub /latest changing after the build. The actual
    # upgrade checks, extraction and prior client state all run normally.
    stable = releases.release(releases.BASE)
    with patch.object(releases, "release", return_value=stable):
        assert action("check")["offer"] == releases.BASE
    with patch.object(service, "verify_new", side_effect=ValueError("simulated validation failure")) as fail:
        try:
            action("upgrade", version=releases.BASE, package=str(expected[releases.BASE]))
        except ValueError as err:
            assert "已恢复旧版" in str(err)
        else:
            raise AssertionError("Restore not performed")
        fail.assert_called_once()
    assert service.owned()["version"] == releases.OLDER
    guard()
    print("PASS rollback after simulated post-migration verification failure", flush=True)
    action("stop")
    assert service.job() is None
    with patch.object(releases, "release", return_value=stable):
        assert action("check")["offer"] == releases.BASE
    state = action("upgrade", version=releases.BASE, package=str(expected[releases.BASE]))
    assert not state["running"] and state["version"] == releases.BASE
    assert action("start")["running"]
    guard()
    print("PASS 0.64.2 to 0.65.0, stopped-state persistence and unchanged user state", flush=True)
    from verify_assistant_cli import exercise as run_cli
    assistant = run_cli(executable, test, work, component, music)
    guard()
    config = service.CONFIG.read_bytes()
    service.write(service.CONFIG, config+b"\n# external")
    try:
        assert not action("probe")["owned"]
        try:
            action("remove")
        except ValueError:
            pass
        else:
            raise AssertionError("Ignored external change")
    finally:
        service.write(service.CONFIG, config)
    state = action("remove")
    assert not state["owned"] and state["mode"] == "blocked"
    assert not service.PROGRAM.exists() and not service.AGENT.exists() and service.job() is None
    assert (service.DATA/"navidrome.db").exists() and service.digest(song) == original
    assert len(list(service.BACKUPS.glob("snapshot-*/*.db"))) >= 4
    print("PASS ownership refusal and removal preserving music, configuration, snapshots and database")
    return dict(initial=releases.OLDER, final=releases.BASE, launch_agent=True, local_only=True,
                ownership_checks=True, admin_prerequisite=True, backup=True, rollback=True, upgrade=True,
                stopped_state=True, music_users_playlists_ratings_preserved=True, removal_preserves_database=True,
                real_lan_listener=False, assistant=assistant)


if __name__ == "__main__":
    assert __debug__ and sys.platform == "darwin" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
    assert not os.path.lexists(service.ROOT) and not os.path.lexists(service.AGENT) and service.job() is None
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--assistant", type=Path, required=True)
    parser.add_argument("--component", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as base:
        try:
            report = exercise(Path(base).resolve(), args.assistant.resolve(strict=True), args.component.resolve(strict=True))
        finally:
            if service.AGENT.exists() and service.RECEIPT.exists():
                service.stop(service.owned())
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(report, indent=2)+"\n")
