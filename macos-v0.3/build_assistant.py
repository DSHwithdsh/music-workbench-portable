"""Build a separately downloadable, ad-hoc signed Mac CLI. It does not go in the DMG."""
import argparse
import hashlib
from importlib import metadata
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


def verify_archive(asset):
    """Exercise the executable as shipped, including its embedded Python and crypto libraries."""
    sidecar = asset.with_suffix(".zip.sha256")
    if (asset.name != FOLDER+".zip" or
            sidecar.read_text(encoding="ascii").split() != [hashlib.sha256(asset.read_bytes()).hexdigest(), asset.name]):
        raise ValueError("Assistant archive or SHA-256 mismatch")
    with tempfile.TemporaryDirectory(prefix="mw-assistant-check-") as scratch:
        tmp = Path(scratch).resolve()
        subprocess.run(["ditto", "-x", "-k", asset, tmp], check=True, timeout=60)
        exe = tmp/FOLDER/NAME
        subprocess.run(["lipo", exe, "-verify_arch", "arm64"], check=True)
        subprocess.run(["codesign", "--verify", "--strict", exe], check=True)
        # Older hosts can launch this incompatible combination even when newer Macs reject it.
        signature = subprocess.run(["codesign", "--display", "--verbose=2", exe], check=True,
                                   capture_output=True, text=True).stderr
        if any("adhoc" in line and "runtime" in line for line in signature.splitlines()
               if line.startswith("CodeDirectory ")):
            raise RuntimeError("The ad-hoc assistant cannot use Team ID based library validation")
        env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp), "TMPDIR": str(tmp)}
        version = subprocess.check_output([exe, "--version"], env=env, timeout=30)
        if version.strip() != VERSION.encode():
            raise RuntimeError("Assistant version mismatch")
        music = tmp/"测试 曲库"
        music.mkdir()
        subprocess.run([exe, "--state", tmp/"state", "init", "--music", music, "--library", "1",
                        "--allow", "upload"], env=env, check=True, timeout=45, stdout=subprocess.DEVNULL)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--verify", type=Path, help="Verify an existing assistant ZIP and its SHA-256 file")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("Use an Apple Silicon Mac")
    if args.verify:
        verify_archive(args.verify.resolve(strict=True))
        return
    dest = args.output.resolve()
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
        # PyInstaller signs ad hoc by default. An explicit "-" is treated as a
        # signing identity and enables hardened runtime without a shared Team ID.
        subprocess.run([sys.executable, "-B", "-m", "PyInstaller", "--onefile", "--console",
                        "--paths", BASE/"extensions/navidrome", "--distpath", folder,
                        "--name", NAME, "--target-architecture", "arm64",
                        "--exclude-module", "tkinter", "--exclude-module", "asyncssh",
                        "--exclude-module", "mutagen", "--log-level", "WARN", SOURCE/"server.py"],
                       cwd=tmp, check=True, timeout=360)
        exe = folder/NAME
        licenses(folder/"licenses")
        shutil.copyfile(SOURCE/"README.md", folder/"README.md")
        for source in (SOURCE/"server.py", SOURCE/"requirements.txt", BASE/"extensions/navidrome/nd_service.py"):
            path = folder/source.relative_to(BASE)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, path)
        staged = tmp / asset.name
        with zipfile.ZipFile(staged, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(folder.rglob("*")):
                if file.is_dir():
                    continue
                if file.is_symlink() or not (file == exe or file.suffix in (".txt",".md",".py")):
                    raise ValueError("Unexpected file in standalone assistant")
                archive.write(file, file.relative_to(tmp))
        with staged.open("rb") as f:
            sha = hashlib.file_digest(f, "sha256").hexdigest()
        staged_checksum = tmp / sidecar.name
        staged_checksum.write_text(sha+"  "+asset.name+"\n", encoding="ascii")
        verify_archive(staged)
        for source, target in ((staged, asset), (staged_checksum, sidecar)):
            with source.open("rb") as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
    print(asset.name, sha)


if __name__ == "__main__":
    run()
