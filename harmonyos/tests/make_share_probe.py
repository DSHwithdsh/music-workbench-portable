"""Create a separate PC test project. The real app contains no simulated peer or test entry point."""
from pathlib import Path
import argparse
import json
import shutil
from test_core import tone


def make(dest: Path):
    source = Path(__file__).resolve().parents[1]
    dest = dest.resolve()
    if source in dest.parents or dest == source:
        raise ValueError("use an unused directory outside the source project")
    dest.mkdir(exist_ok=False, parents=True)
    skip = shutil.ignore_patterns("navidrome-package.json", "._*", ".DS_Store", ".cxx", "oh_modules", ".deps", ".hvigor",
                                  "build", ".idea", "local.properties", "*.p7b", "*.p12", "*.pem", "*.cer",
                                  "*.keystore", "*.jks", "__pycache__")
    for folder in ("AppScope", "entry/src/main", "tools", "hvigor", "mwbkit"):
        shutil.copytree(source / folder, dest / folder, ignore=skip)
    for path in ("hvigorfile.ts", "oh-package.json5", "entry/hvigorfile.ts", "entry/build-profile.json5",
                 "entry/oh-package.json5"):
        shutil.copyfile(source / path, dest / path)

    def write(path, data):
        (dest / path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def read(path):
        return json.loads((source / path).read_text(encoding="utf-8"))

    profile = read("build-profile.json5")
    profile["modules"] = [m for m in profile["modules"] if m["name"] in ("entry", "mwbkit")]
    # The probe exercises the actual workspace, without the optional plugin loader.
    entry = read("entry/oh-package.json5")
    entry.pop("dynamicDependencies", None)
    write("entry/oh-package.json5", entry)
    options = read("entry/build-profile.json5")
    options["buildOption"].pop("arkOptions", None)
    write("entry/build-profile.json5", options)
    for folder in ("ui", "optional"):
        shutil.rmtree(dest / "entry/src/main/ets" / folder)
    profile["app"].pop("signingConfigs", None)
    for product in profile["app"]["products"]:
        product.pop("signingConfig", None)
    write("build-profile.json5", profile)
    identity = read("AppScope/app.json5")
    identity["app"]["bundleName"] = "io.github.dshwithdsh.mwbtransferprobe"
    write("AppScope/app.json5", identity)
    write("AppScope/resources/base/element/string.json", {"string": [{"name": "app_name", "value": "传送诊断"}]})
    config = read("entry/src/main/module.json5")
    config["module"].pop("requestPermissions", None)
    write("entry/src/main/module.json5", config)

    base = dest / "entry/src/main"
    for file, name, field in [("SongShare", "Registration", "registration"), ("SongInbox", "InboxRequest", "active")]:
        path = base / "ets/adapters" / (file + ".ets")
        # Expose only on the throwaway copy, keeping real kit registration and app callbacks.
        before = path.read_text(encoding="utf-8")
        assert before.count(f"private {field}?: {name};") == 1
        after = before.replace(f"private {field}?: {name};", f"{field}?: {name};")
        path.write_text(after.replace(f"class {name} {{", f"export class {name} {{"), encoding="utf-8")
    shutil.copyfile(source / "tests/transfer_probe/Index.ets", base / "ets/pages/Index.ets")
    sample = base / "resources/rawfile/synthetic.wav"
    sample.parent.mkdir(exist_ok=True, parents=True)
    tone(sample, seconds=0.37)
    print(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("new_directory", type=Path)
    make(parser.parse_args().new_directory)
