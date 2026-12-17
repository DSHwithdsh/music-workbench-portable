"""Freeze the Windows workbench and service manager using a verified tool baseline."""

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "MusicWorkbench"
BASELINE_ARCHIVE = "MusicWorkbench-0.2.0-Portable-Windows-x64.zip"
BASELINE_URL = (
    "https://github.com/DSHwithdsh/music-workbench-portable/releases/download/v0.2.0/"
    + BASELINE_ARCHIVE
)
BASELINE_SHA256 = "1956c71c8435de7345d1041cb8a8cfda66adf8279787cb5a2df6dd084aba75f5"
ASSET_DIRS = {"tools", "service", "licenses"}
ASSET_FILES = {
    "app.ico",
    "一键准备解密服务.cmd",
    "启动独立解密服务.cmd",
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extract_dependencies(baseline, payload):
    if sha256(baseline) != BASELINE_SHA256:
        raise ValueError("Base ZIP SHA256 mismatch")
    copied_files = set()
    copied_dirs = set()
    with zipfile.ZipFile(baseline) as archive:
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            if entry.is_dir():
                continue
            if (
                len(path.parts) < 2
                or path.parts[0] != PACKAGE
                or ".." in path.parts
                or "\\" in entry.filename
                or ":" in entry.filename
            ):
                raise ValueError(f"Unexpected archive path: {entry.filename}")
            parts = path.parts[1:]
            if len(parts) == 1 and parts[0] in ASSET_FILES:
                copied_files.add(parts[0])
            elif len(parts) > 1 and parts[0] in ASSET_DIRS:
                copied_dirs.add(parts[0])
            else:
                continue
            target = payload.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open("xb") as destination:
                shutil.copyfileobj(source, destination)
    if copied_files != ASSET_FILES or copied_dirs != ASSET_DIRS:
        raise ValueError("Required third-party assets or service launchers are missing")


def freeze(source, payload, work, notes):
    # Both entry points ship the same local modules, including diagnostic suites.
    module_args = [f"--hidden-import={path.stem}" for path in sorted(source.glob("*.py"))]
    module_args.extend("--hidden-import="+m for m in ("winreg", "ssl", "http.client", "stat", "getpass",
                                                      "ctypes.wintypes", "struct", "ntpath", "shlex", "unicodedata"))
    module_args.extend(["--hidden-import=sqlite3", "--hidden-import=winsound", "--collect-submodules", "mutagen", "--copy-metadata", "mutagen"])
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--onedir", "--windowed", "--name", PACKAGE,
            "--distpath", str(work / "dist"), "--workpath", str(work / "build"),
            "--specpath", str(work), "--icon", str(payload / "app.ico"),
            "--add-data", f"{notes}:.", *module_args,
            str(source / "portable_entry.py"),
        ],
        cwd=source,
        check=True,
    )
    shutil.copytree(work / "dist" / PACKAGE, payload, dirs_exist_ok=True)

    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--onedir", "--console", "--name", "ServiceManager",
            "--distpath", str(work / "dist"), "--workpath", str(work / "build"),
            "--specpath", str(work), "--icon", str(payload / "app.ico"),
            *module_args,
            str(source / "service_manager.py"),
        ],
        cwd=source,
        check=True,
    )
    shutil.copytree(work / "dist" / "ServiceManager", payload / "service-tools")


def write_package(source, payload, output, version):
    packaged_sources = payload / "source"
    packaged_sources.mkdir()
    for path in sorted(source.glob("*.py")):
        shutil.copy2(path, packaged_sources)
    shutil.copy2(ROOT / "使用说明.md", payload / "使用说明.md")
    shutil.copy2(payload / "_internal" / f"CHANGELOG-v{version}.md", payload / "更新日志.md")
    info = {
        "version": version,
        "platform": "Windows x64",
        "python": platform.python_version(),
        "baseline": {"url": BASELINE_URL, "sha256": BASELINE_SHA256},
        "source_sha256": {p.name: sha256(p) for p in sorted(packaged_sources.glob("*.py"))},
    }
    (payload / "BUILD-INFO.json").write_text(
        json.dumps(info, indent=2) + "\n", encoding="utf-8"
    )
    files = [path for path in sorted(payload.rglob("*")) if path.is_file()]
    manifest = payload / "MANIFEST.sha256"
    manifest.write_text(
        "".join(f"{sha256(path)}  {path.relative_to(payload).as_posix()}\n" for path in files),
        encoding="utf-8",
    )
    archive_path = output / f"MusicWorkbench-{version}-Portable-Windows-x64.zip"
    with zipfile.ZipFile(
        archive_path, mode="x", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        for path in [*files, manifest]:
            archive.write(path, path.relative_to(payload.parent).as_posix())
    archive_path.with_suffix(".zip.sha256").write_text(
        f"{sha256(archive_path)}  {archive_path.name}\n", encoding="ascii"
    )
    print(archive_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    parser.add_argument("--baseline-zip", type=Path, help="Existing copy of the published ZIP")
    parser.add_argument("--version", default="0.4.1")
    args = parser.parse_args()
    if len(args.version.split(".")) != 3 or not all(
        part.isascii() and part.isdecimal() for part in args.version.split(".")
    ):
        parser.error("--version must be a three-part numeric version")
    if (
        sys.platform != "win32"
        or platform.machine().upper() != "AMD64"
        or sys.version_info[:3] != (3, 14, 7)
    ):
        parser.error("Build with Windows x64 CPython 3.14.7")

    source = ROOT / "src"
    notes = ROOT / f"CHANGELOG-v{args.version}.md"
    if not notes.is_file():
        parser.error(f"Missing release notes: {notes.name}")
    sys.path.insert(0, str(source))
    from app_updater import APP_VERSION
    from release_notice import platform_notes
    if args.version != APP_VERSION:
        parser.error(f"Packaged version must match application version {APP_VERSION}")
    windows_notes = platform_notes(notes.read_text(encoding="utf-8-sig"), args.version, "win32")
    if not windows_notes:
        parser.error(f"No Windows or shared notes in {notes.name}")
    if not (source / "portable_entry.py").is_file() or not (ROOT / "使用说明.md").is_file():
        parser.error("Run the script from a complete repository checkout")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    payload = output / PACKAGE
    with tempfile.TemporaryDirectory(prefix="mw-build-", dir=output) as temporary:
        work = Path(temporary)
        packaged_notes = work / notes.name
        packaged_notes.write_text(windows_notes + "\n", encoding="utf-8", newline="\n")
        baseline = args.baseline_zip
        if baseline is None:
            baseline = work / "baseline.zip"
            with urllib.request.urlopen(BASELINE_URL, timeout=120) as response:
                with baseline.open("xb") as stream:
                    shutil.copyfileobj(response, stream)
        extract_dependencies(baseline, payload)
        freeze(source, payload, work, packaged_notes)
    write_package(source, payload, output, args.version)


if __name__ == "__main__":
    main()
