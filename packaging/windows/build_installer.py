"""Build the Windows setup EXE from a clean portable payload and the checked-in Inno recipe."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess

from build_portable import ROOT, sha256


def manifest_files(root):
    entries = {}
    for line in (root / "MANIFEST.sha256").read_text(encoding="utf-8-sig").splitlines():
        digest, name = line.split("  ", 1)
        path = PurePosixPath(name)
        if (not re.fullmatch("[a-f0-9]{64}", digest) or not path.parts or path.is_absolute()
                or ".." in path.parts or "\\" in name or ":" in name or name != path.as_posix()
                or path in entries):
            raise ValueError(f"Invalid manifest entry: {name}")
        source = root / path
        if not source.resolve().is_relative_to(root.resolve()) or sha256(source) != digest:
            raise ValueError(f"Payload checksum mismatch: {name}")
        entries[path] = digest
    return entries


def build(payload, output, compiler):
    entries = manifest_files(payload)
    packaged = {path.relative_to(payload).as_posix() for path in payload.rglob("*") if path.is_file()}
    if packaged != {str(path) for path in entries} | {"MANIFEST.sha256"}:
        raise ValueError("Use the clean MusicWorkbench directory from build_portable.py")
    version = json.loads((payload / "BUILD-INFO.json").read_text(encoding="utf-8"))["version"]
    recipe = ROOT / "packaging/v0.2-local"
    definition = re.search(r'^#define AppVersion "([0-9]+\.[0-9]+\.[0-9]+)"$',
                           (recipe / "installer.iss").read_text(encoding="utf-8-sig"), re.MULTILINE)
    if not definition or definition[1] != version:
        raise ValueError("Portable BUILD-INFO.json and installer.iss versions differ")
    output.mkdir(parents=True, exist_ok=False)
    staging = output / "payload/MusicWorkbench"
    for item in [*entries, PurePosixPath("MANIFEST.sha256")]:
        dest = staging / item
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(payload / item, dest)
    marker = staging / ".music-workbench-installer"
    with marker.open("xb") as file:
        file.write((version + "\n").encode("ascii"))
    with (staging / "MANIFEST.sha256").open("a", encoding="utf-8", newline="\n") as file:
        file.write(f"{sha256(marker)}  {marker.name}\n")
    for name in ("installer.iss", "安装提示.txt"):
        shutil.copy2(recipe / name, output / name)
    subprocess.run([compiler, output / "installer.iss"], cwd=output, check=True)
    installer = output / "release" / f"MusicWorkbench-{version}-Setup-x64.exe"
    installer.with_suffix(".exe.sha256").write_bytes(f"{sha256(installer)}  {installer.name}\n".encode("ascii"))
    print(installer)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload", type=Path, required=True, help="Freshly built MusicWorkbench directory")
    parser.add_argument("--output", type=Path, required=True, help="New directory for the Inno staging tree and EXE")
    parser.add_argument("--iscc", default="ISCC.exe", help="Inno Setup compiler path or executable on PATH")
    args = parser.parse_args()
    compiler = shutil.which(args.iscc)
    if not compiler:
        parser.error("Install Inno Setup with ChineseSimplified.isl or specify --iscc")
    build(args.payload.resolve(), args.output.resolve(), Path(compiler).resolve())
