"""Assemble and verify a local, unsigned HarmonyOS PC development kit. Never publish."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from prepare import ARCHIVES, ROOT

REPO = ROOT.parent
VALIDATION = "validation/harmonyos-v0.1.0"
SCOPES = ("harmonyos", VALIDATION)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", str(REPO), *args]).decode("utf-8").strip()


def copy(source, dest):
    if source.is_symlink() or not source.is_file() or dest.exists():
        raise ValueError(f"expected a regular input and a new destination for {dest.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def app_files(folder, plugin, *, app=None, hap=None, hsp=None):
    folder.mkdir()
    main, module = folder / "entry-default.hap", folder / "navidrome-default.hsp"
    extra, digest = folder / "mwbnavlocal.hsp", folder / "mwbnavlocal.hsp.sha256"
    copy(plugin, extra)
    copy(plugin.with_name(plugin.name + ".sha256"), digest)
    check = [sys.executable, "-B", str(ROOT / "tools/check_hap.py"), str(main),
             "--hsp", str(module), "--plugin", str(extra), "--checksum", str(digest)]
    if app:
        dist = folder / "MusicWorkbench-default-unsigned.app"
        copy(app, dist)
        with zipfile.ZipFile(dist) as pack:
            for file in (main, module):
                file.write_bytes(pack.read(file.name))
        check += ["--app", str(dist)]
    else:
        copy(hap, main)
        copy(hsp, module)
    subprocess.run(check, check=True)


def service(temp, kit, sources):
    # Only compile the committed service. Do not copy a local runtime directory.
    base = temp / "build"
    with zipfile.ZipFile(sources) as archive:
        for name in archive.namelist():
            if name.startswith("harmonyos/service/") and name.endswith((".go", "/go.mod")):
                archive.extract(name, base)
    source = base / "harmonyos/service"
    env = dict(os.environ, CGO_ENABLED="0", GOARCH="arm64", GOTOOLCHAIN="local", GOPROXY="off",
               GOFLAGS="", GOWORK="off", GOENV="off", GOTELEMETRY="off", TMPDIR=str(temp))
    go = Path(subprocess.check_output(["go", "env", "GOROOT"], env=env, cwd=source, text=True).strip())
    for file in ("LICENSE", "PATENTS"):
        copy(go / file, kit / "service" / ("GO-" + file + ".txt"))
    for system in ("linux", "darwin"):
        exe = kit / "service" / f"mwb-amdl-{system}-arm64"
        subprocess.run(["go", "build", "-trimpath", "-buildvcs=false", "-o", str(exe), "."],
                       cwd=source, env=dict(env, GOOS=system), check=True)


def collect(temp, kit, args, commit):
    kit.mkdir()
    app_files(kit / "release", args.release_plugin, app=args.app)
    app_files(kit / "debug", args.debug_plugin, hap=args.debug_hap, hsp=args.debug_hsp)
    source = kit / ("harmonyos-" + commit[:7] + ".zip")
    git("archive", "--format=zip", "-o", str(source), commit, "--", *SCOPES)
    forbidden = {".p12", ".pem", ".key", ".p7b", ".cer", ".keystore", ".jks", ".db", ".sqlite",
                 ".log", ".hap", ".hsp", ".app", ".hds"}
    with zipfile.ZipFile(source) as archive:
        if archive.testzip():
            raise ValueError("damaged source snapshot")
        for name in archive.namelist():
            item = Path(name)
            if (item.is_absolute() or ".." in item.parts or item.suffix.lower() in forbidden or
                    any(p.startswith("._") or p in {".DS_Store", "local.properties"} for p in item.parts)):
                raise ValueError("unexpected source snapshot member")
    with zipfile.ZipFile(source) as archive:
        launcher = kit / "service/start.sh"
        launcher.parent.mkdir(exist_ok=True)
        launcher.write_bytes(archive.read("harmonyos/service/start.sh"))
    for name in ("navidrome_module.py", "check_hap.py"):
        copy(ROOT / "tools" / name, kit / "tools" / name)
    copy(ROOT / "docs/development-kit.md", kit / "使用说明.md")
    (kit / "COMMIT.txt").write_text(commit + "\n", encoding="ascii")
    sample = REPO / VALIDATION / "http-source"
    for manifest, audio in (("sample.json", "音阶 #1 & 100%.wav"), ("full.json", "rondo.flac")):
        copy(sample / manifest, kit / "sample" / manifest)
        record, = json.loads((kit / "sample" / manifest).read_text(encoding="utf-8"))["items"]
        if (record["object"] != audio or record["allowExport"] is not True or
                (sample / audio).stat().st_size != record["bytes"] or sha(sample / audio) != record["sha256"]):
            raise ValueError(f"unexpected synthetic sample in {manifest}")
        copy(sample / audio, kit / "sample" / audio)
    for url, expected in ARCHIVES.values():
        name = url.rsplit("/", 1)[-1]
        dest = kit / "third-party" / name
        copy(args.cache / name, dest)
        if sha(dest) != expected:
            raise ValueError(f"unexpected source digest for {name}")
    service(temp, kit, source)
    paths = sorted(p for p in kit.rglob("*") if p.is_file())
    hashes = {p.relative_to(kit).as_posix(): sha(p) for p in paths}
    listing = kit / "SHA256SUMS"
    listing.write_bytes("".join(f"{value}  {name}\n" for name, value in hashes.items()).encode())
    hashes["SHA256SUMS"] = sha(listing)
    return hashes


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("app", "release-plugin", "debug-hap", "debug-hsp", "debug-plugin", "cache", "output"):
        cli.add_argument("--" + flag, type=Path, required=True)
    args = cli.parse_args()
    if not __debug__ or git("status", "--porcelain", "--", *SCOPES):
        raise SystemExit("Run normal Python from a clean HarmonyOS checkout at the tested commit.")
    commit = git("rev-parse", "HEAD")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    name = "MusicWorkbench-HarmonyOS-PC-AMDL-Dev-" + commit[:7]
    folder = output / name
    bundle = output / (name + ".zip")
    sidecar = output / (bundle.name + ".sha256")
    if any(os.path.lexists(p) for p in (folder, bundle, sidecar)):
        raise SystemExit("Destination already exists. Select another output directory.")
    with tempfile.TemporaryDirectory(prefix="mwb-kit-") as work:
        temp = Path(work)
        kit = temp / name
        hashes = collect(temp, kit, args, commit)
        archive = temp / bundle.name
        with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for file in hashes:
                z.write(kit / file, name + "/" + file)
        with zipfile.ZipFile(archive) as z:
            if z.testzip() or len(z.namelist()) != len(hashes) or any(
                    hashlib.sha256(z.read(name + "/" + p)).hexdigest() != digest for p, digest in hashes.items()):
                raise ValueError("development archive did not verify")
        if git("rev-parse", "HEAD") != commit or git("status", "--porcelain", "--", *SCOPES):
            raise SystemExit("Checkout changed while packaging.")
        shutil.copytree(kit, folder, copy_function=shutil.copy)
        with archive.open("rb") as src, bundle.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        if sha(bundle) != sha(archive) or any(sha(folder / p) != value for p, value in hashes.items()):
            raise ValueError("destination did not verify")
        with sidecar.open("x", encoding="ascii", newline="\n") as file:
            file.write(sha(bundle) + "  " + bundle.name + "\n")
        print(f"Verified {len(hashes)} files in {folder} and {bundle.name}")


if __name__ == "__main__":
    main()
