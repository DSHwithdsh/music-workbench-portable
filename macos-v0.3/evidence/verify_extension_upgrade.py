"""Upgrade the real 1.1.0 installation in place and check the new grant boundary.

The old and new desktop workers come from the DMGs used in verify_update_restart.
Only an isolated loopback server, disposable Keychain and synthetic FLAC are used.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch


def approved_fixture(root, previous, candidate, store):
    # A CI runner cannot click a secure authorization dialog. Provision only
    # ONE new synthetic Keychain item for the positive path, at creation time.
    import mac_update
    chain = Path(os.environ["MW_TEST_KEYCHAIN"]).resolve(strict=True)
    assert chain.parent.parent == Path(os.environ["RUNNER_TEMP"]).resolve()
    assert chain.name == "qa.keychain-db" and chain.parent.name.startswith("navidrome.")
    create = root/"create-fixture"
    subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Wno-deprecated-declarations",
                    "-framework", "Security", "-framework", "Foundation",
                    Path(__file__).with_name("create_upgrade_fixture.m"), "-o", create], check=True)
    from contextlib import ExitStack
    with ExitStack() as mounts:
        trusted = []
        for version,app in (("0.4.1",previous), ("0.4.3",candidate)):
            mac_update.validate(app, version)
            directory = root/("runtime-"+version)
            directory.mkdir()
            runtime = mounts.enter_context(mac_update.mounted(app/"Contents/Resources/WorkbenchRuntime.dmg", directory))
            subprocess.run(["codesign", "--verify", "--deep", "--strict", runtime], check=True)
            trusted.append(runtime/"Contents/MacOS/MusicWorkbench")
        subprocess.run([create, chain, store.vault.account.decode("ascii"), *trusted], check=True, timeout=30)


def before(stack, legacy, root, state, app, release, binary):
    # Load the prior host before the shared client fixture adds today's source path.
    import extension_host as previous
    assert Path(previous.__file__).parent == legacy
    assert previous.NAVIDROME["version"] == "1.1.0"
    from verify_navidrome import Client, Server, encode, digest
    server = stack.enter_context(Server(binary, root/"previous-server"))
    item, = [a for a in release["verified_public_assets"] if a["name"] == previous.NAME]
    package = root/previous.NAME
    subprocess.run(["curl", "-fsSL", "--retry", "3", "--max-time", "90", item["url"], "-o", package],
                   check=True)
    assert package.stat().st_size == item["bytes"]
    assert digest(package) == previous.NAVIDROME_SHA256 == item["sha256"]
    # The control connection gets a key created by the real previous app,
    # without a grant for the candidate. It must remain completely intact.
    control = root/"授权未确认"
    control.mkdir()
    restricted = previous.Store(control)
    restricted.install(package.read_bytes())
    restricted.enable()
    unapproved = Client(restricted, app/"Contents/MacOS/MusicWorkbench")
    try:
        blocked = unapproved.connect(server, "未授权测试", server.music)
        assert unapproved.call("auto", profile=blocked) == blocked
    finally:
        unapproved.close()
    protected = {str(f.relative_to(control)): digest(f) for f in restricted.state.rglob("*")
                 if f.is_file() and f.name != "worker.lock"}
    assert any(path.endswith("connection.json") for path in protected)
    store = previous.Store(state)
    approved_fixture(root, app, Path("dist/MusicWorkbench.app").resolve(strict=True), store)
    store.install(package.read_bytes())
    store.enable()
    local = state/"Music"
    song = encode(os.environ["MUSIC_WORKBENCH_FFMPEG"], local/"保留.flac", "升级 QA", 1)
    client = Client(store, app/"Contents/MacOS/MusicWorkbench")
    try:
        key = client.connect(server, "保留的连接", server.music)
        assert client.call("auto", profile=key) == key
        client.call("pause", profile=key, value=True)
        assert client.send(key, [song], local)[1]["added"] == 1
        waiting, = client.wait(key, "waiting")
        assert client.call("status")["profiles"][0]["paused"]
    finally:
        client.close()
    assert not list(server.music.rglob("*.flac"))
    assert all(server.password.encode() not in f.read_bytes() for f in store.state.rglob("*") if f.is_file())
    files = {str(f.relative_to(state)): digest(f) for f in store.state.rglob("*")
             if f.is_file() and f.name != "worker.lock"}
    assert any(name.endswith("connection.json") for name in files)
    assert any(name.endswith(".sqlite") for name in files)
    print("PASS released 0.4.1 worker with 1.1.0, encrypted connection and paused FLAC", flush=True)
    return dict(control=str(control), protected=protected, old=item["sha256"], files=files, key=key, job=waiting["id"], song=digest(song),
                state=str(state), app=str(app), music=str(server.music))


def after(context):
    # Use a fresh interpreter so none of the old host or Keychain caches survive.
    subprocess.run([sys.executable, "-u", str(Path(__file__).resolve())], check=True,
                   input=json.dumps(context).encode(), timeout=210)


def verify(data):
    from verify_navidrome import Client, digest
    import extension_host as current
    assert current.NAVIDROME["version"] == "1.2.0"
    assert current.app_updater.APP_VERSION == "0.4.3"
    state = Path(data["state"])
    store = current.Store(state)
    package = (Path("dist")/current.NAME).read_bytes()
    key = data["key"]
    control = Path(data["control"])
    restricted = current.Store(control)
    restricted.install(package)
    restricted.enable()
    denied = Client(restricted, Path(data["app"])/"Contents/MacOS/MusicWorkbench")
    try:
        assert denied.hello.get("keychain") == "authorization", denied.hello.get("keychain")
        assert not denied.hello["profiles"] and not denied.hello["auto"]
    finally:
        denied.close()
    # The desktop can have different per-process access from the worker.
    # Neither should ever ask to read this test item in the background.
    assert restricted.auto.is_file()
    try:
        restricted.on_archive(control/"Music")
    except current.KeychainUnavailable as error:
        assert error.status in (-25308, -25293, -128), error.status
    else:
        raise AssertionError("An unattended archive read must require access to the original key")
    assert all(digest(control/name) == expected for name,expected in data["protected"].items())
    print("PASS prior-app-only Keychain item requires authorization, no prompt or profile edits")
    assert digest(store.package) == data["old"] and store.enabled.is_file()
    assert not store.active() and store.on_archive(state/"Music") is None
    try:
        store.enable()
    except ValueError:
        pass
    else:
        raise AssertionError("Old package cannot be enabled by the new host")
    # Simulate corruption discovered by the last check after the atomic rename.
    check = current.check_package
    def fail_after_replace(raw):
        check(raw)
        if store.package.read_bytes() == package:
            raise ValueError("injected post-replace failure")
    with patch.object(current, "check_package", side_effect=fail_after_replace):
        try:
            store.install(package)
        except ValueError as error:
            assert "injected" in str(error)
        else:
            raise AssertionError("Post-replace failure not exercised")
    assert digest(store.package) == data["old"] and store.enabled.is_file()
    assert not store.active() and not list(store.base.glob("*.old"))
    store.install(package)
    assert not store.enabled.exists() and not store.active()
    assert store.on_archive(state/"Music") is None
    assert all(digest(state/name) == expected for name, expected in data["files"].items())
    assert digest(state/"Music/保留.flac") == data["song"]
    print("PASS disabled old grant, rollback after failed ZIP update and intact state before opt-in")
    store.enable()
    client = Client(store, Path(data["app"])/"Contents/MacOS/MusicWorkbench")
    try:
        assert not client.hello.get("keychain"), client.hello.get("keychain")
        status = client.call("status")
        assert not status["unavailable"] and status["auto"] == key
        profile, = status["profiles"]
        assert profile["id"] == key and profile["paused"] and profile["verified"]
        rows = client.call("rows", profile=key)
        assert len(rows) == 1 and rows[0]["id"] == data["job"] and rows[0]["result"] == "waiting"
        assert client.call("test", profile=key)["admin"]
        assert not client.call("assistant", action="local", profile=key)["paired"]
        assert not client.call("sync", action="status", profile=key)["bound"]
        assert not client.call("deploy", action="probe")["owned"]
        assert not client.call("mix", profile=key, action="info")["configured"]
        assert not list(Path(data["music"]).rglob("*.flac"))
        client.call("pause", profile=key, value=False)
        row, = client.wait(key, "done")
        assert row["id"] == data["job"]
        target, = Path(data["music"]).rglob("*.flac")
        assert digest(target) == data["song"]
        assert len(client.call("manage", profile=key, action="find", query="升级 QA")["songs"]) == 1
        assert client.call("manage", profile=key, action="stats")["songs"] == 1
    finally:
        client.close()
    report = dict(app_volume="exFAT" if os.getenv("MW_UPDATE_VOLUME") else "APFS",
                  from_app="0.4.1", to_app="0.4.3", from_extension="1.1.0", to_extension="1.2.0",
                  previous=data["old"], current=hashlib.sha256(package).hexdigest(),
                  released_worker=True, candidate_worker=True, old_grant_inactive=True, rollback=True,
                  reauthorization=True, encrypted_state_preserved=True, credential_reuse=True,
                  deny_without_authorization=True, unattended_archive_blocked=True, synthetic_grant="two exact verified runtimes",
                  manual_approval_dialog="not exercised",
                  target_kept=True, paused_queue_kept=True, resumed_once=True, sha256_verified=True,
                  no_implicit_pairing_or_sync=True, new_management_commands=True, smart_ai_off=True)
    Path("build/reports/extension-upgrade.json").write_text(json.dumps(report, indent=2)+"\n")
    print("PASS frozen 0.4.3 with 1.2.0, retained credentials, route, queue, resume and new commands")


if __name__ == "__main__":
    assert __debug__ and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted" and sys.platform == "darwin"
    verify(json.load(sys.stdin))
