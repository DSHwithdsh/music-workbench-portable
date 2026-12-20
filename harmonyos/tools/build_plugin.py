"""Build the HarmonyOS 7 self-distributed plugin from the same source as the optional HSP."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / ".deps"
NAME = "mwbnavlocal"
IDENTITY = "io.github.dshwithdsh.musicworkbench.navidrome"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def build(work, release):
    ignore = shutil.ignore_patterns("._*", ".DS_Store", "*.key", "*.p12", "*.p7b", "*.pem",
                                    ".hvigor", ".idea", "node_modules", "oh_modules", "build")
    for folder in ("AppScope", "hvigor", "mwbkit", "navidrome"):
        shutil.copytree(ROOT / folder, work / folder, ignore=ignore)
    for source in ("hvigorfile.ts", "oh-package.json5"):
        shutil.copyfile(ROOT / source, work / source)
    app = work / "AppScope/app.json5"
    identity = load(app)
    identity["app"].update(bundleName=IDENTITY, bundleType="appPlugin")
    write(app, identity)
    project = load(ROOT / "build-profile.json5")
    project["modules"] = [m for m in project["modules"] if m["name"] in ("mwbkit", "navidrome")]
    for module in project["modules"]:
        if module["name"] == "navidrome":
            module["name"] = NAME
    write(work / "build-profile.json5", project)
    scope = work / "navidrome"
    config = scope / "src/main/module.json5"
    data = load(config)
    data["module"].update(name=NAME, deliveryWithInstall=True)
    write(config, data)
    package = scope / "oh-package.json5"
    write(package, dict(load(package), name=NAME))
    subprocess.run(["ohpm", "install", "--all"], cwd=work, check=True)
    mode = "release" if release else "debug"
    subprocess.run(["hvigorw", "--mode", "module", "-p", f"module={NAME}@default", "-p", "product=default",
                    "-p", f"buildMode={mode}", "assembleHsp", "--no-daemon"], cwd=work, check=True)
    output = scope / "build/default/outputs/default"
    package = output / f"{NAME}-default-unsigned.hsp"
    # Signing is an explicit developer step outside this build. Pin the actual bytes that
    # will be installed. A signed copy must have the same contents as the fresh build.
    if os.environ.get("MWB_PLUGIN_PACKAGE"):
        selected = Path(os.environ["MWB_PLUGIN_PACKAGE"])
        if not selected.is_absolute() or not selected.is_file():
            raise ValueError("Specify the absolute path to the matching signed appPlugin HSP.")
        with zipfile.ZipFile(package) as generated, zipfile.ZipFile(selected) as supplied:
            if sorted(generated.namelist()) != sorted(supplied.namelist()) or any(
                    generated.read(k) != supplied.read(k) for k in generated.namelist()):
                raise ValueError("The selected package does not match this plugin build.")
        package = selected
    for dest, source in ((DEST / f"{NAME}.har", output / f"{NAME}.har"), (DEST / f"{NAME}.hsp", package)):
        temporary = work / dest.name
        shutil.copyfile(source, temporary)
        os.replace(temporary, dest)
    content = (DEST / f"{NAME}.hsp").read_bytes()
    if not 1024 <= len(content) <= 2 * 1024 * 1024:
        raise ValueError("Plugin size is outside the supported range")
    pin = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(),
           "versionCode": identity["app"]["versionCode"], "versionName": identity["app"]["versionName"]}
    checksum = f"{NAME}.hsp.sha256"
    temporary = work / checksum
    temporary.write_bytes((pin["sha256"] + "  " + NAME + ".hsp\n").encode("ascii"))
    os.replace(temporary, DEST / checksum)
    temporary = work / "navidrome-package.json"
    write(temporary, pin)
    os.replace(temporary, ROOT / "entry/src/main/resources/rawfile/navidrome-package.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("app", "debug"))
    mode = parser.parse_args().mode
    if DEST.is_symlink():
        raise SystemExit("Do not use a linked dependency directory")
    DEST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEST, prefix="navplugin-") as target:
        build(Path(target), mode == "app")
