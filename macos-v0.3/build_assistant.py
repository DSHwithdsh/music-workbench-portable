"""Build a separately downloadable, ad-hoc signed Mac CLI. It does not go in the DMG."""
import argparse
import hashlib
from importlib import metadata
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

BASE = Path(__file__).resolve().parent
SOURCE = BASE/"tools/navidrome_assistant"
VERSION = "1.0.0"
NAME = "mw-nd-assistant"
FOLDER = f"{NAME}-{VERSION}-macos-arm64"


def licenses(dest):
    dest.mkdir()
    python = [Path(sysconfig.get_path("stdlib"))/"LICENSE.txt", Path(sys.base_prefix)/"LICENSE.txt"]
    shutil.copyfile(next(p for p in python if p.is_file()), dest/"Python.txt")
    for package in ("cryptography", "cffi", "pycparser", "pyinstaller"):
        dist = metadata.distribution(package)
        matches = [f for f in (dist.files or ()) if f.name.lower().startswith(("license","copying"))]
        if not matches:
            raise RuntimeError(f"Missing license for {package}")
        for i, item in enumerate(matches):
            shutil.copyfile(dist.locate_file(item), dest/f"{package}-{dist.version}-{i}-{item.name}.txt")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    dest = parser.parse_args().output.resolve()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("Use an Apple Silicon Mac")
    for line in (SOURCE/"requirements.txt").read_text().splitlines():
        package, version = line.split("==")
        if metadata.version(package) != version:
            parser.error("Install the dedicated assistant requirements first")
    dest.mkdir(exist_ok=True, parents=True)
    asset = dest/(FOLDER+".zip")
    sidecar = dest/(asset.name+".sha256")
    if asset.exists() or sidecar.exists():
        parser.error("Use a new output directory")
    with tempfile.TemporaryDirectory(prefix="mw-assistant-") as scratch:
        tmp = Path(scratch)
        folder = tmp/FOLDER
        folder.mkdir()
        subprocess.run([sys.executable, "-B", "-m", "PyInstaller", "--onefile", "--console",
                        "--paths", BASE/"extensions/navidrome", "--distpath", folder,
                        "--name", NAME, "--target-architecture", "arm64", "--codesign-identity", "-",
                        "--exclude-module", "tkinter", "--exclude-module", "asyncssh",
                        "--exclude-module", "mutagen", "--log-level", "WARN", SOURCE/"server.py"],
                       cwd=tmp, check=True, timeout=360)
        exe = folder/NAME
        subprocess.run(["lipo", exe, "-verify_arch", "arm64"], check=True)
        subprocess.run(["codesign", "--verify", "--strict", exe], check=True)
        version = subprocess.check_output([exe, "--version"], env={"PATH":"/usr/bin:/bin",
                                          "HOME":os.environ["HOME"]}, timeout=30)
        if version.strip() != VERSION.encode():
            raise RuntimeError("Assistant version mismatch")
        licenses(folder/"licenses")
        shutil.copyfile(SOURCE/"README.md", folder/"README.md")
        for source in (SOURCE/"server.py", SOURCE/"requirements.txt", BASE/"extensions/navidrome/nd_service.py"):
            path = folder/source.relative_to(BASE)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, path)
        with zipfile.ZipFile(asset, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(folder.rglob("*")):
                if file.is_dir():
                    continue
                if file.is_symlink() or not (file == exe or file.suffix in (".txt",".md",".py")):
                    raise ValueError("Unexpected file in standalone assistant")
                archive.write(file, file.relative_to(tmp))
    with asset.open("rb") as f:
        sha = hashlib.file_digest(f, "sha256").hexdigest()
    sidecar.write_text(sha+"  "+asset.name+"\n", encoding="ascii")
    print(asset.name, sha)


if __name__ == "__main__":
    run()
