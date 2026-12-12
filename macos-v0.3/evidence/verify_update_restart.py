"""On a disposable runner replay the built DMG as a staged upgrade, without publishing."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Event
from unittest.mock import patch

import app_updater
import mac_update


def main():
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
    subprocess.run(["ditto", "dist/MusicWorkbench.app", app], check=True)
    initial = app.stat()
    version = app_updater.APP_VERSION
    disk = Path("dist") / f"MusicWorkbench-{version}-arm64.dmg"
    checksum = disk.with_suffix(".dmg.sha256")
    with disk.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    # The payload is the real build. Simulate a prior version only in the feed comparison.
    tag = "v" + version + "+macos"
    assets = [dict(name=p.name, state="uploaded", size=p.stat().st_size, digest="sha256:" + digest,
                   browser_download_url=app_updater.RELEASES + "/download/" + tag + "/" + p.name)
              for p in (disk, checksum)]
    pkg = mac_update.package(dict(tag_name=tag, assets=assets), "0.3.5")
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
    assert not stage.exists() and json.loads((state / "settings.json").read_text())["output"] == "synthetic"
    print("Same-build DMG restaging, app replacement, GUI acknowledgement and settings verified")


if __name__ == "__main__":
    main()
