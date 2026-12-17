"""Build the optional, unprivileged server helper. Never embed it in the desktop ZIP."""

import argparse
import hashlib
from importlib import metadata
from pathlib import Path
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

SOURCE = Path(__file__).resolve().parents[2] / "tools" / "navidrome_assistant"
VERSION = "1.0.0"
NAME = "mw-nd-assistant"
FOLDER = f"{NAME}-{VERSION}-windows-x64"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def collect_licenses(target):
    target.mkdir()
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", target / "Python.txt")
    for package in ("cryptography", "cffi", "pycparser", "pyinstaller"):
        dist = metadata.distribution(package)
        matches = [
            item for item in (dist.files or ()) if item.name.lower().startswith(("license", "copying"))
        ]
        if not matches:
            raise RuntimeError(f"No license in distribution {package}")
        for n, item in enumerate(matches):
            shutil.copyfile(dist.locate_file(item), target / f"{package}-{dist.version}-{n}-{item.name}.txt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output.resolve()
    if sys.platform != "win32" or struct.calcsize("P") != 8:
        parser.error("Windows x64 required")
    for line in (SOURCE / "requirements.txt").read_text("utf8").splitlines():
        name, version = line.split("==")
        if metadata.version(name) != version:
            parser.error(f"Please install {name}=={version} in a separate build environment")
    output.mkdir(exist_ok=True, parents=True)
    asset = output / (FOLDER + ".zip")
    if asset.exists() or asset.with_suffix(".zip.sha256").exists():
        parser.error("Use a clean output directory")
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        tmp = Path(scratch)
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "PyInstaller",
                "--noconfirm",
                "--onedir",
                "--console",
                "--name",
                NAME,
                "--noupx",
                "--exclude-module",
                "tkinter",
                "--exclude-module",
                "asyncssh",
                "--exclude-module",
                "paramiko",
                "--log-level",
                "WARN",
                str(SOURCE / "server.py"),
            ],
            cwd=tmp,
            check=True,
            timeout=300,
        )
        folder = tmp / "dist" / NAME
        exe = folder / (NAME + ".exe")
        clean = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "ND_"))}
        clean["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        if (
            subprocess.check_output([exe, "--version"], cwd=folder, env=clean, timeout=20).strip()
            != VERSION.encode()
        ):
            raise RuntimeError("Unexpected helper build")
        collect_licenses(folder / "licenses")
        for filename in ("README.md", "requirements.txt", "server.py"):
            shutil.copyfile(SOURCE / filename, folder / filename)
        with zipfile.ZipFile(tmp / asset.name, "x", compression=zipfile.ZIP_DEFLATED) as z:
            for file in sorted(folder.rglob("*")):
                if not file.is_file():
                    continue
                if (
                    file.is_symlink()
                    or file.suffix.lower() in (".db", ".sqlite", ".log", ".key", ".pem", ".ini", ".jsonl")
                    or file.name in ("config.json", "invite", "audit-head")
                ):
                    raise RuntimeError("Unexpected runtime files")
                z.write(file, FOLDER + "/" + file.relative_to(folder).as_posix())
        with zipfile.ZipFile(tmp / asset.name) as z:
            if z.testzip() is not None or FOLDER + "/" + exe.name not in z.namelist():
                raise RuntimeError("Archive verification failed")
        (tmp / asset.name).rename(asset)
    digest = sha(asset)
    asset.with_suffix(".zip.sha256").write_text(f"{digest}  {asset.name}\n", encoding="ascii")
    print(asset.name, digest)


if __name__ == "__main__":
    main()
