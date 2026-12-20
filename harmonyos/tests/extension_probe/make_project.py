"""Build a standalone release-transport check. No installer or personal data is copied."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from simulator_project import project  # noqa: E402


def release_files(hap: Path, plugin: Path, checksum: Path):
    with zipfile.ZipFile(hap) as z:
        pin = z.read("resources/rawfile/navidrome-package.json")
    expected = json.loads(pin)
    data = plugin.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    item = "mwbnavlocal.hsp"
    text = checksum.read_bytes()
    if (len(data) > 2**21 or expected["bytes"] != len(data) or expected["sha256"] != digest or
            text != (digest + "  " + item + "\n").encode("ascii")):
        raise ValueError("use one matching group of HAP, HSP and checksum")
    repo = "DSHwithdsh/music-workbench-portable"
    url = "https://github.com/" + repo + "/releases/"
    api = "https://api.github.com/repos/" + repo + "/releases/"
    tag = "v" + expected["versionName"] + "+harmonyos"
    escaped = quote(tag, safe="")
    assets = []
    for i, (name, body) in enumerate(((item + ".sha256", text), (item, data)), 1):
        assets.append(dict(id=i, state="uploaded", name=name, size=len(body), digest="sha256:" + hashlib.sha256(body).hexdigest(),
                           url=api + "assets/" + str(i), browser_download_url=url + "download/" + escaped + "/" + name))
    release = dict(tag_name=tag, html_url=url + "tag/" + escaped, draft=False, prerelease=False,
                   published_at="2026-01-01T00:00:00Z", assets=assets)
    return pin, data, text, release


def generate(dest: Path, hap: Path, plugin: Path, checksum: Path):
    pin, data, text, release = release_files(hap, plugin, checksum)
    project(dest, "io.github.dshwithdsh.mwbextensionprobe", "组件传输验证", HERE / "Index.ets", network=True)
    base = dest / "entry/src/main"
    raw = base / "resources/rawfile"
    raw.mkdir()
    (raw / "manifest.json").write_bytes(pin)
    (raw / "payload.bin").write_bytes(data)
    (raw / "checksum.txt").write_bytes(text)
    (raw / "release.json").write_text(json.dumps(release), encoding="utf-8")
    ets = base / "ets"
    (ets / "core").mkdir()
    (ets / "optional").mkdir()
    shared = ROOT / "entry/src/main/ets"
    for file in ("Extension.ts", "ExtensionRelease.ts", "Releases.ts", "Library.ts"):
        shutil.copyfile(shared / "core" / file, ets / "core" / file)
    shutil.copyfile(ROOT / "mwbkit/src/main/ets/Https.ets", ets / "optional/Https.ets")
    code = (shared / "optional/OfficialPlugin.ets").read_text(encoding="utf-8")
    assert code.count('async function fetchAsset(') == 1
    # Keep the real request, digest and routing code. Export only in this isolated test build.
    code = code.replace("from 'mwbkit'", "from './Https'").replace("async function fetchAsset(", "export async function fetchAsset(")
    (ets / "optional/OfficialPlugin.ets").write_text(code, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("directory", "hap", "plugin", "checksum"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    generate(args.directory.resolve(), args.hap, args.plugin, args.checksum)
