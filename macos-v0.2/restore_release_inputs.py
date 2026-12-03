"""Restore the binary inputs shared by the published v0.2.1 and local v0.2.2 kits."""
import hashlib
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
URL = ("https://github.com/DSHwithdsh/music-workbench-portable/releases/download/"
       "v0.2.1/MusicWorkbench-0.2.1-Mac-ARM64-BuildKit.zip")
INPUTS = {
    "downloads/freac-1.1.7-macos11.dmg": "22e29d73bdaf6dcb851a03bfe344028e38457c85b21e7378ffac8625a8ed4f12",
    "licenses/freac-1.1.7.tar.gz": "617d51759315f65e387fcaf1f1b455c97a2fb53bfdbd2521c9c586b3271f3528",
    "resources/service/Wrapper.arm64.latest.zip": "8de5da67e375038ff5a08761c71ccaf90ac5ec711a6d0924ba7328b5e116e0a6",
    "resources/tools/amdl/downloader": "53cd31e0f5c66c2e827da15e5abdd30a77d0cb5fbe615288f7a325b099c3e9b1",
}

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        kit = Path(temp) / "kit.zip"
        with urllib.request.urlopen(URL, timeout=120) as response, kit.open("wb") as target:
            shutil.copyfileobj(response, target)
        with kit.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != "4c2d22cd2c457f6c755c3c18d5d4264f15494c1b4322c03b67e31ef24cd37e37":
                raise ValueError("Baseline build kit checksum mismatch")
        with zipfile.ZipFile(kit) as archive:
            for path, digest in INPUTS.items():
                data = archive.read("MusicWorkbench-Mac-v0.2.1/" + path)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError(path)
                output = ROOT / path
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(data)
        (ROOT / "resources/tools/amdl/downloader").chmod(0o755)
