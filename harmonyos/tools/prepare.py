"""Fetch only the checksum-pinned C/C++ sources. Run before the first DevEco sync."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DEPS = ROOT / ".deps"
ARCHIVES = {
    "ffmpeg-8.1.4": (
        "https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz",
        "8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac",
    ),
    "flac-1.5.0": (
        "https://downloads.xiph.org/releases/flac/flac-1.5.0.tar.xz",
        "f2c1c76592a82ffff8413ba3c4a1299b6c7ab06c734dee03fd88630485c2b920",
    ),
    "taglib-2.3.2": (
        "https://taglib.org/releases/taglib-2.3.2.tar.gz",
        "3ca2d8afaa7f1cf7f6ed10e511ebc368bfacd6dcaa3dbfa690b89e502e8963dc",
    ),
}


def prepare(name, url, expected, cache, offline):
    destination = DEPS / name
    stamp = destination / ".verified"
    if stamp.is_file() and stamp.read_text().strip() == expected:
        return
    if destination.exists():
        raise SystemExit(f"Unverified source tree. Move it aside and retry: {destination}")
    archive = cache / url.rsplit("/", 1)[-1]
    with tempfile.TemporaryDirectory(dir=DEPS) as temp:
        staged = Path(temp) / archive.name
        if archive.is_file():
            shutil.copyfile(archive, staged)
        elif offline:
            raise SystemExit(f"Missing offline archive: {archive.name}")
        else:
            subprocess.run(["curl", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
                            "--retry", "3", "--max-time", "300", "-o", str(staged), url], check=True)
        if hashlib.sha256(staged.read_bytes()).hexdigest() != expected:
            raise SystemExit(f"SHA-256 mismatch: {archive.name}")
        if not archive.exists():
            cache.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(staged, archive)
        subprocess.run(["tar", "-xf", str(staged), "-C", temp], check=True)
        (Path(temp) / name).rename(destination)
        stamp.write_text(expected + "\n")
    print(f"{name} verified")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--cache", type=Path, default=Path(os.environ.get("MWB_SOURCE_CACHE", DEPS / "archives")))
    cli.add_argument("--offline", action="store_true")
    args = cli.parse_args()
    DEPS.mkdir(exist_ok=True)
    for name, (url, sha) in ARCHIVES.items():
        prepare(name, url, sha, args.cache.resolve(), args.offline)
    licenses = ROOT / "entry/src/main/resources/rawfile/licenses"
    licenses.mkdir(parents=True, exist_ok=True)
    for source, name in [
        ("ffmpeg-8.1.4/COPYING.LGPLv2.1", "FFmpeg-LGPL.txt"),
        ("ffmpeg-8.1.4/LICENSE.md", "FFmpeg.txt"),
        ("flac-1.5.0/COPYING.Xiph", "libFLAC.txt"),
        ("taglib-2.3.2/COPYING.MPL", "TagLib-MPL.txt"),
        ("taglib-2.3.2/COPYING.LGPL", "TagLib-LGPL.txt"),
        ("taglib-2.3.2/3rdparty/utfcpp/LICENSE", "utfcpp.txt"),
    ]:
        data = (DEPS / source).read_bytes()
        output = licenses / name
        if not output.exists() or output.read_bytes() != data:
            output.write_bytes(data)


if __name__ == "__main__":
    main()
