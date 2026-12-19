"""Anonymous post-release checks on a disposable Mac against the exact CI artifacts."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import quote

import app_updater
import extension_host
import mac_update


def main():
    assert __debug__ and sys.platform == "darwin" and os.environ["RUNNER_ENVIRONMENT"] == "github-hosted"
    tag = extension_host.TAG
    escaped = quote(tag, safe="")
    entry = app_updater._release_json(app_updater.API_URL + "/tags/" + escaped, 40)
    assert entry["tag_name"] == tag and not entry["draft"] and not entry["prerelease"]
    helper = "mw-nd-assistant-1.0.0-macos-arm64.zip"
    names = [f"MusicWorkbench-{app_updater.APP_VERSION}-arm64.dmg", extension_host.NAME, helper]
    names += [n+".sha256" for n in names]
    assert sorted(a["name"] for a in entry["assets"]) == sorted(names)
    dist = Path("dist")
    for item in entry["assets"]:
        local = dist/item["name"]
        with local.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        assert item["state"] == "uploaded" and item["size"] == local.stat().st_size
        assert item["digest"] == "sha256:"+digest
        url = item["browser_download_url"]
        assert url in {f"{app_updater.RELEASES}/download/{ref}/{local.name}" for ref in (tag, escaped)}
        if local.name.startswith(helper):
            with mac_update.fetch(url) as stream:
                raw = stream.read(item["size"]+1)
            assert len(raw) == item["size"] and hashlib.sha256(raw).hexdigest() == digest
            if local.name.endswith(".sha256"):
                assert raw.decode("ascii").split() == [hashlib.sha256((dist/helper).read_bytes()).hexdigest(), helper]
        print("Published metadata matches the CI artifact", item["name"], digest)
    status = app_updater.check_latest_release(timeout=45)
    assert status["status"] == "up_to_date" and status["latest"] == tag, status.get("status")
    # Resolve, authenticate and install the optional ZIP through the actual client.
    data = extension_host.download_package()
    assert data == (dist/extension_host.NAME).read_bytes()
    with tempfile.TemporaryDirectory() as root:
        store = extension_host.Store(root)
        store.install(data)
        assert store.package.read_bytes() == data and not store.active()
    print("Current app is up to date. Published extension installed and left disabled.")


if __name__ == "__main__":
    main()
