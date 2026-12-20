"""Create an isolated debug-only AppGallery and self-distribution test worktree."""
import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from pc_service_probe import issue  # noqa: E402

IDENTITY = "io.github.dshwithdsh.mwbextensionlab"


def edit(file, old, new):
    data = file.read_text(encoding="utf-8")
    if data.count(old) != 1:
        raise ValueError(f"unexpected test source in {file.name}")
    file.write_text(data.replace(old, new), encoding="utf-8")


def transport(project, tls):
    if json.loads((project / "AppScope/app.json5").read_text())["app"]["bundleName"] != IDENTITY:
        raise ValueError("use a disposable test app")
    pub = subprocess.check_output(["openssl", "x509", "-in", str(tls / "server.pem"), "-pubkey", "-noout"])
    der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "der"], input=pub)
    pin = base64.b64encode(hashlib.sha256(der).digest()).decode("ascii")
    ca = (tls / "public-ca.pem").read_text(encoding="ascii")
    if "PRIVATE" in ca or ca.count("BEGIN CERTIFICATE") != 1:
        raise ValueError("expected one test CA")
    folder = project / "entry/src/main/ets/optional"
    code = (HERE / "FixtureHttps.ets").read_text(encoding="utf-8")
    (folder / "FixtureHttps.ets").write_text(code.replace("TEST_CA", json.dumps(ca)).replace("TEST_PIN", json.dumps(pin)))
    edit(folder / "LocalPlugin.ets", "import { Https, httpsFile }", "import { FixtureHttps } from './FixtureHttps';\n"
         "import { Https, httpsFile }")
    edit(folder / "LocalPlugin.ets", "const net = new Https();", "const net = new FixtureHttps();")


def generate(dest):
    dest = dest.resolve()
    if dest == ROOT.parent or ROOT.parent in dest.parents:
        raise ValueError("use a fresh directory outside the repository")
    dest.mkdir(exist_ok=False, parents=True, mode=0o700)
    project = dest / "harmonyos"
    files = subprocess.check_output(["git", "ls-files", "-z", "--", "AppScope", "entry", "mwbkit",
        "navidrome", "hvigor", "hvigorfile.ts", "oh-package.json5", "build-profile.json5", "tools"], cwd=ROOT)
    for name in files.decode().split("\0"):
        if name and (ROOT / name).is_file() and not (ROOT / name).is_symlink():
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, project / name)
    profile = project / "build-profile.json5"
    if "signingConfig" in profile.read_text():
        raise ValueError("use an unsigned checkout")
    app = project / "AppScope/app.json5"
    edit(app, '"io.github.dshwithdsh.musicworkbench"', json.dumps(IDENTITY))
    labels = project / "AppScope/resources/base/element/string.json"
    strings = json.loads(labels.read_text())
    for item in strings["string"]:
        if item["name"] == "app_name":
            item["value"] = "工作台 · 扩展调试"
    labels.write_text(json.dumps(strings, ensure_ascii=False), encoding="utf-8")
    panel = project / "entry/src/main/ets/optional/Navidrome.ets"
    edit(panel, "info.appInfo.appDistributionType === 'app_gallery'", "info.appInfo.debug")
    edit(panel, "label: '从应用市场安装'", "label: '调试按需安装'")
    edit(panel, "title: 'Navidrome'", "title: 'Navidrome · 测试'")
    issue(dest / "tls")
    transport(project, dest / "tls")


def stage_market(project):
    """Allow a lab HAP to prepare its own AppGallery debug cache on older PC images."""
    project = project.resolve()
    if project == ROOT or json.loads((project / "AppScope/app.json5").read_text())["app"]["bundleName"] != IDENTITY:
        raise ValueError("only the isolated lab may stage a debug HSP")
    package = project / "navidrome/build/default/outputs/default/navidrome-default-unsigned.hsp"
    with zipfile.ZipFile(package) as archive:
        info = json.loads(archive.read("module.json"))
        if (info["app"]["bundleName"] != IDENTITY or not info["app"]["debug"] or
                info["module"]["name"] != "navidrome" or info["module"]["type"] != "shared" or
                info["module"]["deliveryWithInstall"]):
            raise ValueError("expected a matching on-demand debug module")
    main = project / "entry/src/main"
    raw = main / "resources/rawfile/market-test.bin"
    if raw.exists() or raw.is_symlink() or package.stat().st_size > 2 ** 21:
        raise ValueError("use a new test build")
    shutil.copyfile(package, raw)
    code = (HERE / "MarketCache.ets").read_text(encoding="utf-8")
    (main / "ets/entryability/MarketCache.ets").write_text(
        code.replace("HSP_DIGEST", hashlib.sha256(raw.read_bytes()).hexdigest()), encoding="utf-8")
    entry = main / "ets/entryability/EntryAbility.ets"
    edit(entry, "import { Lifecycle }", "import { prepareCache } from './MarketCache';\nimport { Lifecycle }")
    edit(entry, "    this.stage = stage;", "    this.stage = stage;\n    prepareCache(this.context);")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--stage-market":
        stage_market(Path(sys.argv[2]))
    elif len(sys.argv) == 2:
        generate(Path(sys.argv[1]))
    else:
        raise SystemExit("Expected one fresh output directory")
