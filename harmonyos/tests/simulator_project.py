"""Create an isolated ArkUI test bundle with a small, explicit source allowlist."""
from pathlib import Path
import json
import shutil


def project(dest: Path, identifier: str, label: str, index: Path, *, network=False):
    root = Path(__file__).resolve().parents[1]
    dest = dest.resolve()
    if dest == root or root in dest.parents:
        raise ValueError("use a fresh directory outside the source project")
    dest.mkdir(exist_ok=False, parents=True)
    for path in ("hvigorfile.ts", "hvigor/hvigor-config.json5", "entry/hvigorfile.ts",
                 "AppScope/resources/base/media/app_icon.svg", "entry/src/main/resources/base/element/string.json",
                 "entry/src/main/resources/base/element/color.json", "entry/src/main/resources/base/profile/main_pages.json"):
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        source = path.replace("entry/", "mwbkit/", 1) if path.endswith("element/color.json") else path
        shutil.copyfile(root / source, dest / path)
    def write(path, data):
        file = dest / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    def read(path):
        return json.loads((root / path).read_text())
    identity = read("AppScope/app.json5")
    identity["app"]["bundleName"] = identifier
    write("AppScope/app.json5", identity)
    write("AppScope/resources/base/element/string.json", {"string": [{"name": "app_name", "value": label}]})
    write("oh-package.json5", read("oh-package.json5"))
    write("entry/oh-package.json5", {"name": "entry", "version": "0.1.0", "dependencies": {}})
    profile = read("build-profile.json5")
    profile["modules"] = [m for m in profile["modules"] if m["name"] == "entry"]
    profile["app"].pop("signingConfigs", None)
    for product in profile["app"]["products"]:
        product.pop("signingConfig", None)
    write("build-profile.json5", profile)
    write("entry/build-profile.json5", {"apiType": "stageMode", "targets": [{"name": "default"}]})
    module = read("entry/src/main/module.json5")["module"]
    module.pop("requestPermissions", None)
    if network:
        module["requestPermissions"] = [{"name": "ohos.permission.INTERNET"}]
    module["abilities"][0].update(minWindowWidth=350, minWindowHeight=300)
    write("entry/src/main/module.json5", {"module": module})
    for name in ("pages/Index.ets", "entryability/EntryAbility.ets"):
        target = dest / "entry/src/main/ets" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        file = index if target.name == "Index.ets" else root / "tests/drag_source/EntryAbility.ets"
        shutil.copyfile(file, target)
