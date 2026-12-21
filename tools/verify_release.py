"""Compare a recorded MusicWorkbench release with its public GitHub assets."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import Request, urlopen

REPO = "DSHwithdsh/music-workbench-portable"
API = "https://api.github.com/repos/" + REPO
PUBLIC = "https://github.com/" + REPO + "/releases"


def read_url(url):
    return urlopen(Request(url, headers={"User-Agent": "MusicWorkbench-release-verifier"}), timeout=60)


def read_json(url):
    with read_url(url) as response:
        return json.load(response)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(manifest, download=False, latest=False):
    tag = manifest["tag"]
    require(re.fullmatch(r"v\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+|\+(?:windows|macos))?", tag), "Invalid tag")
    encoded_tag = quote(tag, safe="")
    release = read_json(f"{API}/releases/tags/{encoded_tag}")
    require(not release["draft"] and release["tag_name"] == tag, "Tag is not published")
    require(release["html_url"] == manifest["release"] == f"{PUBLIC}/tag/{encoded_tag}", "Unexpected release URL")
    obj = read_json(f"{API}/git/ref/tags/{encoded_tag}")["object"]
    while obj["type"] == "tag":
        obj = read_json(f"{API}/git/tags/{obj['sha']}")["object"]
    require(obj["type"] == "commit" and obj["sha"] == manifest["source"], "Tag commit differs")
    if latest:
        require(read_json(API + "/releases/latest")["id"] == release["id"], "Release is not latest")

    records = manifest["verified_public_assets"]
    expected = {item["name"]: item for item in records}
    remote = {item["name"]: item for item in release["assets"]}
    require(bool(records) and len(expected) == len(records) and expected.keys() == remote.keys(),
            "Asset inventory differs")
    for name, item in expected.items():
        url = f"{PUBLIC}/download/{encoded_tag}/{quote(name, safe='')}"
        digest = item["sha256"]
        asset = remote[name]
        require(re.fullmatch(r"[0-9a-f]{64}", digest), f"Invalid SHA-256: {name}")
        require(asset["state"] == "uploaded" and asset["size"] == item["bytes"] and
                asset["digest"] == "sha256:" + digest and asset["browser_download_url"] == item["url"] == url,
                f"Public metadata differs: {name}")
        if name.endswith(".sha256"):
            with read_url(url) as stream:
                raw = stream.read(4097)
            require(len(raw) <= 4096 and hashlib.sha256(raw).hexdigest() == digest, f"Invalid checksum file: {name}")
            base = name.removesuffix(".sha256")
            require(raw.decode("utf-8-sig").split() == [expected[base]["sha256"], base], f"Checksum mismatch: {base}")
        else:
            require(name + ".sha256" in expected, f"Missing checksum file: {name}")
            if download:
                with read_url(url) as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                require(actual == digest, f"Downloaded bytes differ: {name}")
        print(f"OK  {name}", flush=True)
    print(f"{tag}  {obj['sha']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="JSON file in validation/releases")
    parser.add_argument("--download", action="store_true", help="Read and hash every complete binary")
    parser.add_argument("--latest", action="store_true", help="Also require the release to be the current latest")
    args = parser.parse_args()
    verify(json.loads(args.manifest.read_text(encoding="utf-8-sig")), args.download, args.latest)
