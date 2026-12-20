"""Create a standalone unsigned 2in1 SDK 26 test HAP. No product code, CA or key is copied."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from simulator_project import project  # noqa: E402


def generate(dest):
    ark = ROOT / "ark"
    project(dest, "io.github.dshwithdsh.mwbcompanionlab", "同机传输验证", ark / "Index.ets", network=True)

    def write(rel, data):
        file = dest / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    dark = "entry/src/main/resources/dark/element/color.json"
    (dest / dark).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT.parents[1] / dark.replace("entry/", "mwbkit/", 1), dest / dark)
    profile = json.loads((dest / "build-profile.json5").read_text(encoding="utf-8"))
    profile["app"]["products"][0]["compatibleSdkVersion"] = "26.0.0"
    write("build-profile.json5", profile)
    write("entry/oh-package.json5", {"name": "entry", "version": "1.0.0",
          "dependencies": {"libprobe_io.so": "file:./src/main/cpp/types/libprobe_io"}})
    write("entry/build-profile.json5", {
        "apiType": "stageMode",
        "buildOption": {"externalNativeOptions": {
            "path": "./src/main/cpp/CMakeLists.txt", "abiFilters": ["arm64-v8a"],
            "cppFlags": "-std=c++17 -fexceptions"}},
        "targets": [{"name": "default"}]})
    write("entry/src/main/cpp/types/libprobe_io/oh-package.json5",
          {"name": "libprobe_io.so", "version": "1.0.0", "types": "./index.d.ts"})
    for file, path in {
        "EntryAbility.ets": "ets/entryability/EntryAbility.ets",
        "Client.ets": "ets/pages/Client.ets",
        "Transfer.ets": "ets/pages/Transfer.ets",
        "CMakeLists.txt": "cpp/CMakeLists.txt",
        "output.cpp": "cpp/output.cpp",
        "index.d.ts": "cpp/types/libprobe_io/index.d.ts"
    }.items():
        shutil.copyfile(ark / file, dest / "entry/src/main" / path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    generate(parser.parse_args().directory.resolve())
