"""Build a local compatibility test with only the original metadata and progress code.

Supply the exact ZIP previously checked for macOS and a new build directory.
No downloads, dependency resolution, CLI, session or protected-media code.
This program and the extracted sources stay in the disposable test environment.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import zipfile

from check_legacy import PREFIX, REVISION, SHA


UPSTREAM = (
    "bridge_metadata.go",
    "utils/bridgeio/progress.go",
    "utils/bridgeio/progress_test.go",
    "utils/ampapi/track.go",
    "utils/lyrics/raw.go",
)
HERE = Path(__file__).resolve().parent


def build(archive, out):
    if archive.stat().st_size > 8 << 20 or hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
        raise ValueError("source archive differs from the macOS pin")
    out.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive) as src:
        for relative in UPSTREAM:
            path = out / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(src.read(PREFIX + relative))
        (out / "LICENSE.upstream").write_bytes(src.read(f"apmyx-gui-{REVISION}/LICENSE"))
    for item in (HERE.parent / "service").glob("*.go"):
        if item.name.startswith(".") or item.is_symlink():
            continue
        if (out / item.name).exists():
            raise ValueError("conflicting input")
        shutil.copyfile(item, out / item.name)
    shutil.copyfile(HERE / "legacy_fetch.go.in", out / "fetch_adapter.go")
    (out / "go.mod").write_text("module apmyx/legacy\n\ngo 1.24.0\n", encoding="utf-8")
    env = dict(os.environ, GOENV="off", GOWORK="off", GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off",
               CGO_ENABLED="0", GOFLAGS="", GOTELEMETRY="off")
    env.pop("GOARCH", None)
    env.pop("GOOS", None)

    def run(*args):
        subprocess.run(["go", *args], cwd=out, env=env, check=True)

    run("test", "-count=1", "./...")
    run("build", "-trimpath", "-buildvcs=false", "-o", "fetch-host", ".")
    env.update(GOOS="linux", GOARCH="arm64")
    run("test", "-c", "-trimpath", "-buildvcs=false", "-o", "progress-tests", "./utils/bridgeio")
    run("test", "-c", "-trimpath", "-buildvcs=false", "-o", "engine-tests", ".")
    run("build", "-trimpath", "-buildvcs=false", "-o", "fetch-linux-arm64", ".")
    print("Offline inputs verified.", len(UPSTREAM) - 1, "upstream Go files and 1 test.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("fresh_build_dir", type=Path)
    args = parser.parse_args()
    build(args.archive.resolve(), args.fresh_build_dir.resolve())
