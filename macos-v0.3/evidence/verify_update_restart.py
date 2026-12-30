"""Upgrade the public Mac 0.4.1 bundle using its own release code, binary helper and either a candidate or a published Mac feed."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import tempfile
import sys
from threading import Event
from unittest.mock import patch

# A separate checkout at the immutable 0.4.1 release commit supplies the
# parsing, download and staging implementation. The candidate cannot serve
# as its own predecessor.
legacy = Path(os.environ["GITHUB_WORKSPACE"]) / "legacy-mac/macos-v0.3/src"
assert (legacy / "app_updater.py").is_file()
sys.path.insert(0, str(legacy))
import app_updater
import mac_update

assert app_updater.APP_VERSION == "0.4.1"
assert Path(mac_update.__file__).parent == legacy


def close_restarted_fixture(app):
    """Release only this job's fresh GUI and wait for its image lease to end."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from verify_mac_storage import image_attachment, monitor_for_volume, process_exists
    image = (app/"Contents/Resources/WorkbenchRuntime.dmg").resolve(strict=True)
    attachment = image_attachment(image)
    assert attachment, "Expected this test application's runtime to be attached"
    mount, = [Path(row["mount-point"]).resolve() for row in attachment["system-entities"]
              if "mount-point" in row and (Path(row["mount-point"])/"MusicWorkbench.app").is_dir()]
    lease = monitor_for_volume(mount)
    assert lease and image_attachment(image), "Missing updated test instance"
    # Normal WM_DELETE_WINDOW cleanup is tested separately in verify_mac_storage.
    # No PID lookup by name and no force-unmount of a live application.
    monitor, gui = lease
    assert gui > 1 and monitor > 1 and lease == monitor_for_volume(mount)
    os.kill(gui, signal.SIGTERM)
    deadline = time.monotonic()+45
    while time.monotonic() < deadline:
        if not process_exists(gui) and not process_exists(monitor) and not mount.is_mount():
            if image_attachment(image) is None:
                print("Updated fixture exited and released its runtime image")
                return
        time.sleep(.3)
    raise AssertionError("Updated test instance did not release the runtime image")


def check_new_helper(root, previous, candidate):
    """Separate rehearsal for updates initiated by 0.4.3, on real signed bundles."""
    state = root / "recovery-state"
    state.mkdir()
    (state / ".release-notices").mkdir()
    (state / ".release-notices/no-auto-check").touch()
    (state / "settings.json").write_text('{"output":"recover-this"}')
    temp = Path(tempfile.mkdtemp(dir=candidate.parent, prefix="恢复升级 # ")).resolve()
    app, stage = temp / "MusicWorkbench.app", temp / ".mwb-update-candidate"
    stage.mkdir()
    new = stage / "MusicWorkbench.app"
    for source, target in ((previous, app), (candidate, new)):
        subprocess.run(["ditto", source, target], check=True)
    env = dict(os.environ, MUSIC_WORKBENCH_ROOT=str(state))
    helper = candidate / "Contents/MacOS/UpdateHelper"
    subprocess.run([helper, "--check", app, stage], check=True, env=env)
    fixture = state / "stop-after-swap"
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-fobjc-arc", "-O2", "-DMW_UPDATE_TEST",
                    Path(__file__).resolve().parents[1] / "native_update.m", "-framework", "Foundation",
                    "-o", fixture], check=True)
    parent = subprocess.Popen(["/usr/bin/true"])
    parent.wait()
    args = [app, stage, state, str(parent.pid)]
    interrupted = subprocess.run([fixture, *args], input=b"Y", env=dict(env, MW_STOP_AT="installed"), timeout=90)
    assert interrupted.returncode == 77
    pending, = state.glob(".mwb-update-*.pending")
    initial = pending.read_bytes()
    report = state / "unexpected.json"
    blocked = subprocess.run([app / "Contents/MacOS/MusicWorkbench", "--offline-self-test", report],
                             env=env, capture_output=True, timeout=35)
    assert blocked.returncode == 1 and "上次更新未完成" in blocked.stderr.decode(errors="replace"), blocked.returncode
    assert not report.exists() and pending.read_bytes() == initial
    # The stop hook exists solely in the throwaway fixture. From here on, run the DMG binaries.
    subprocess.run([helper, "--recover", app, state], check=True, env=env, timeout=90)
    assert not pending.exists()
    mac_update.validate(app, "0.4.1")
    mac_update.validate(new, "0.4.3")
    subprocess.run([helper, *args], input=b"Y", env=env, check=True, timeout=150,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mac_update.validate(app, "0.4.3")
    assert not pending.exists() and len(list(state.glob(".mwb-update-*.plist"))) == 1
    assert json.loads((state / "settings.json").read_text())["output"] == "recover-this"
    close_restarted_fixture(app)
    print("Mac 0.4.3 packaged launcher gate, verified recovery, same-version retry and GUI acknowledgement passed")



def main(stack):
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    root = Path(tempfile.mkdtemp(prefix="更新 演练 # ", dir=os.environ["RUNNER_TEMP"])).resolve()
    state = root / "data"
    state.mkdir()
    (state / "settings.json").write_text('{"output":"synthetic"}')
    (state / ".release-notices").mkdir()
    (state / ".release-notices/no-auto-check").touch()
    volume = os.environ.get("MW_UPDATE_VOLUME")
    app = (Path(tempfile.mkdtemp(prefix="应用程序 外置 # ", dir=volume)) if volume else root) / "MusicWorkbench.app"
    if volume:
        assert app.parent.stat().st_dev != root.stat().st_dev
    release = json.loads((Path(__file__).resolve().parents[2] /
                          "validation/releases/v0.4.1+macos.json").read_text())
    old = next(a for a in release["verified_public_assets"] if a["name"].endswith(".dmg"))
    image = root / old["name"]
    subprocess.run(["curl", "--retry", "3", "-fsSL", old["url"], "-o", image], check=True)
    with image.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == old["sha256"]
    with mac_update.mounted(image, root) as source:
        mac_update.validate(source, app_updater.APP_VERSION)
        subprocess.run(["ditto", source, app], check=True)
    mac_update.validate(app, app_updater.APP_VERSION)
    (state / "Music").mkdir()
    sentinel = state / "Music/未改动"
    sentinel.write_text("synthetic")
    extension = state / "data/extensions/navidrome/state"
    extension.mkdir(parents=True)
    (extension / "fixture").write_text("keep")
    migration = None
    if binary := os.environ.get("MW_MIGRATE_SERVER"):
        import verify_extension_upgrade
        migration = verify_extension_upgrade.before(stack, legacy, root, state, app, release, Path(binary))
    initial = app.stat()
    version = "0.4.3"
    disk = Path(os.environ.get("MW_UPDATE_DIST", "dist")) / f"MusicWorkbench-{version}-arm64.dmg"
    checksum = disk.with_suffix(".dmg.sha256")
    with disk.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    tag = "v" + version + "+macos"
    if os.getenv("MW_VERIFY_PUBLISHED") == "true":
        result = app_updater.check_latest_release(timeout=45)
        assert result["status"] == "update_available" and result["latest"] == tag, result.get("status")
        assert "扩展中心" in result["notes"] and "Windows" not in result["notes"]
        pkg = mac_update.package(result["entry"], app_updater.APP_VERSION)
        assert pkg.digest == digest and pkg.name == disk.name and pkg.size == disk.stat().st_size
        stage = mac_update.prepare(app, pkg, Event(), lambda *_: None)
        print("Previous updater selected and downloaded the published Mac DMG", pkg.digest)
    else:
        # Simulate only future GitHub release metadata and transport, without publishing it.
        assets = [dict(name=p.name, state="uploaded", size=p.stat().st_size, digest="sha256:" + digest,
                       browser_download_url=app_updater.RELEASES + "/download/" + tag + "/" + p.name)
                  for p in (disk, checksum)]
        notes = (Path(__file__).resolve().parents[2]/"CHANGELOG-v0.4.3.md").read_text()
        entry = dict(tag_name=tag, assets=assets, body=notes)
        with patch.object(app_updater, "_release_json", return_value=[
                dict(tag_name="v0.4.3+windows", assets=assets), entry]):
            result = app_updater.check_latest_release()
            assert result["entry"] == entry and result["latest"] == tag
            assert "扩展中心" in result["notes"] and "WinError" not in result["notes"]
        pkg = mac_update.package(entry, app_updater.APP_VERSION)
        with patch.object(mac_update, "fetch", side_effect=lambda url: {pkg.url:disk, pkg.checksum:checksum}[url].open("rb")):
            stage = mac_update.prepare(app, pkg, Event(), lambda *_: None)
    helper = app / "Contents/MacOS/UpdateHelper"
    parent = subprocess.Popen(["/usr/bin/true"])
    parent.wait()
    # The GUI instance is private to the ephemeral job and cleaned up by the runner.
    subprocess.run([helper, app, stage, state, str(parent.pid)], input=b"Y", check=True, timeout=120,
                   env=dict(os.environ, MUSIC_WORKBENCH_ROOT=str(state)), stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    assert app.is_dir() and not os.path.samestat(initial, app.stat())
    mac_update.validate(app, version)
    print("Verified replacement at", app)
    # 0.4.1 retains the old copy. RENAME_SWAP and the exFAT fallback
    # store it under different names, both described by the update receipt.
    import plistlib
    receipt, = state.glob(".mwb-update-*.plist")
    record = plistlib.loads(receipt.read_bytes())
    assert record["stage"] == stage.name and record["name"] in ("MusicWorkbench.app", "previous.app")
    backup = stage/record["name"]
    assert os.path.samestat(initial, backup.stat())
    mac_update.validate(backup, "0.4.1")
    print("Verified retained 0.4.1 backup and its receipt")
    assert json.loads((state / "settings.json").read_text())["output"] == "synthetic"
    assert sentinel.read_text()=="synthetic" and (extension/"fixture").read_text()=="keep"
    close_restarted_fixture(app)
    if migration:
        verify_extension_upgrade.after(migration)
    print("Mac 0.4.1 to 0.4.3 via previous updater, GUI acknowledgement, settings and music verified")
    check_new_helper(root, backup, app)


if __name__ == "__main__":
    with ExitStack() as stack:
        main(stack)
