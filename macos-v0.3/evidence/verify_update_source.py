"""Exercise public release downloads without installing anything or making a release."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from urllib.error import HTTPError
import json
import os
import subprocess

import app_updater
import mac_update


def main():
    assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
    # Use a previously published, pinned platform release. Test only the wire protocol.
    expected = json.loads((Path(__file__).resolve().parents[2] /
                           "validation/releases/v0.4.1+macos.json").read_text())
    url = app_updater.API_URL + "/tags/v0.4.1%2Bmacos"
    try:
        entry = app_updater._release_json(url, 30)
    except HTTPError as exc:
        # Hosted runners share an anonymous IP quota. Use the workflow's
        # read-only access only for this pinned repository metadata request.
        if exc.code not in (403, 429) or not os.environ.get("GH_TOKEN"):
            raise
        exc.close()
        print("Retrying the pinned release lookup with the read-only Actions token")
        entry = json.loads(subprocess.check_output([
            "gh", "api", "--hostname", "github.com",
            f"repos/{app_updater.REPOSITORY}/releases/tags/v0.4.1%2Bmacos",
        ], timeout=35))
    pkg = mac_update.package(entry, "0.4.0")
    assert pkg.version == "0.4.1"
    assert any(item["name"] == pkg.name and item["sha256"] == pkg.digest and item["bytes"] == pkg.size
               for item in expected["verified_public_assets"])
    stop = Event()
    with TemporaryDirectory() as temp:
        try:
            mac_update.download(pkg, Path(temp), stop, lambda *_: stop.set())
        except mac_update.Cancelled:
            pass
        else:
            raise AssertionError("Download was not cancelled")
    stop.clear()
    with TemporaryDirectory() as temp:
        done = []
        disk = mac_update.download(pkg, Path(temp), stop, lambda count, size: done.append(count))
        assert disk.stat().st_size == done[-1] == pkg.size
        assert len(done) > 1 and done == sorted(done)
        with mac_update.mounted(disk, Path(temp)) as app:
            mac_update.validate(app, pkg.version)
        print("Verified public GitHub metadata, cancellation, fresh retry, SHA-256 and mounted bundle", pkg.digest)


if __name__ == "__main__":
    main()
