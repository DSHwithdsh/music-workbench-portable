"""Build a paused synthetic task in 0.4.0, then check migration using 0.4.3."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from navidrome_server import Server
from verify_navidrome import Client, encode


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", action="store_true")
    for k in ("app", "package", "server"):
        parser.add_argument("--" + k, type=Path, required=True)
    args = parser.parse_args()
    app = args.app.resolve(strict=True)
    case = app.parent / "upgrade-fixture"
    if (
        os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
        or not app.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
        or not __debug__
    ):
        raise SystemExit("Only disposable Windows CI candidates are supported")
    env = app.parent / "qa-credentials"
    os.environ.update(MUSIC_WORKBENCH_ROOT=str(app), MUSIC_WORKBENCH_CRED_DIR=str(env))
    # Each invocation imports the host actually shipped in the installed version.
    sys.path.insert(0, str(app / "source"))
    from extension_host import Store, NAVIDROME

    store = Store(app)
    exe = app / "MusicWorkbench.exe"
    result = case / "expected.json"
    if args.stage:
        assert NAVIDROME["version"] == "1.0.0" and not store.base.exists()
        case.mkdir()
        store.install(args.package.read_bytes())
        store.enable()
        with Server(args.server, case / "loopback") as server:
            worker = Client(store, exe)
            try:
                key = worker.connect(server, "QA", server.music)
                worker.call("pause", profile=key, value=True)
                worker.call("auto", profile=key)
                song = encode(app / "tools/amdl/wsl1/deps-win/ffmpeg.exe", case / "合成.flac", "QA", 6)
                worker.send(key, [song], case)
                (job,) = worker.call("rows", profile=key)
                assert store.route() == key
                conn = store.profile_dir(key) / "connection.json"
                assert server.password.encode() not in conn.read_bytes()
                result.write_text(
                    json.dumps(
                        dict(
                            profile=key,
                            task=job["id"],
                            secret=sha(server.password.encode()),
                            connection=sha(conn.read_bytes()),
                        )
                    ),
                    "utf8",
                )
            finally:
                worker.close()
        print("PASS 0.4.0 frozen worker, synthetic credentials, paused queue and automatic routing")
        return
    expect = json.loads(result.read_text("utf8"))
    assert NAVIDROME["version"] == "1.2.0" and not store.active() and not store.route()
    assert (
        sha(store.package.read_bytes()) == "16d5ec8b4d547833d3ce5992d8b598cd2f7f5c70cf3b409f6da34e9514c3022f"
    )
    store.install(args.package.read_bytes())
    assert not store.active() and not store.route()
    store.enable()
    worker = Client(store, exe)
    try:
        status = worker.call("status")
        (profile,) = status["profiles"]
        key = profile["id"]
        assert key == expect["profile"] == status["auto"] and profile["paused"]
        (job,) = worker.call("rows", profile=key)
        assert job["id"] == expect["task"]
        conn = (store.profile_dir(key) / "connection.json").read_bytes()
        assert sha(conn) == expect["connection"]
        assert (
            sha(store.vault.open(key, "connection", json.loads(conn))["secret"].encode()) == expect["secret"]
        )
    finally:
        worker.close()
    store.disable(uninstall=True)
    assert (store.profile_dir(key) / "queue.sqlite").exists() and not store.package.exists()
    print("PASS upgrade to 0.4.3, component 1.0.0 to 1.2.0, consent gate, DPAPI, queue and target preserved")


if __name__ == "__main__":
    main()
