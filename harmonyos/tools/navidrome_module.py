"""Operate only on the optional, same-bundle Navidrome HSP of a development PC."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

from check_hap import BUNDLE, check_module


def check_kit_file(hsp, debug, sums):
    # Same version and mode do not imply identical resource IDs. In an
    # extracted kit use its own inventory, even if the file was renamed.
    # A source checkout can still operate on a freshly built module.
    if not sums.is_file():
        return
    entry = ("debug" if debug else "release") + "/navidrome-default.hsp"
    expected = [line[:64] for line in sums.read_text(encoding="utf-8").splitlines()
                if line[64:] == "  " + entry]
    if len(expected) != 1 or not hsp.is_file():
        raise ValueError("missing kit inventory entry")
    digest = hashlib.sha256()
    with hsp.open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            digest.update(block)
    if digest.hexdigest() != expected[0]:
        raise ValueError("unexpected kit module")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", help="HDC target ID. May be omitted for a single device.")
    verbs = parser.add_subparsers(dest="action", required=True)
    verbs.add_parser("status", help="Check the current module list")
    verbs.add_parser("install", help="Add a matching navidrome-default.hsp").add_argument("hsp", type=Path)
    verbs.add_parser("remove", help="Remove the Navidrome module only. Close the app first.")
    args = parser.parse_args()
    if not __debug__ or not shutil.which("hdc"):
        raise SystemExit("请使用正常模式的 Python 3，并将 SDK 的 hdc 加到 PATH")
    devices = subprocess.check_output(["hdc", "list", "targets"], text=True).strip().splitlines()
    available = {s.strip() for s in devices if s.strip() and not s.startswith("[")}
    if not args.device and len(available) == 1:
        args.device = available.pop()
    elif args.device not in available:
        raise SystemExit("请用 hdc list targets 检查连接，并用 --device 选择一台开发设备")

    def call(*command):
        result = subprocess.run(["hdc", "-t", args.device, *command], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=60)
        if result.returncode or "[Fail]" in result.stdout:
            raise SystemExit("HDC 操作未完成，请检查目标连接")
        return result.stdout.strip()

    def inspect():
        # The dump can include paths and unrelated device metadata. Never print or store it.
        raw = call("shell", "bm", "dump", "-n", BUNDLE)
        try:
            data = json.JSONDecoder().raw_decode(raw[raw.index("{"):])[0]
            modules = {m["moduleName"] for m in data["hapModuleInfos"]}
            if data["name"] != BUNDLE or data["entryModuleName"] != "entry" or "entry" not in modules:
                raise ValueError()
            if data["versionCode"] != 10000 or data["versionName"] != "0.1.0":
                raise SystemExit("主程序版本不同，请使用匹配的开发工具和分包")
            return "navidrome" in modules, data["applicationInfo"]["debug"]
        except (KeyError, ValueError, TypeError):
            raise SystemExit("未找到可核对的主程序，请先安装 Music 工作台") from None

    installed, debug = inspect()
    if args.action == "install" and not installed:
        try:
            check_kit_file(args.hsp, debug, Path(__file__).resolve().parents[1] / "SHA256SUMS")
            check_module(args.hsp, "navidrome", not debug)
        except (AssertionError, OSError, ValueError, KeyError, zipfile.BadZipFile):
            raise SystemExit("分包不匹配，请选择与主程序同一构建的 navidrome-default.hsp") from None
        call("install", "-r", str(args.hsp.resolve()))
    if args.action == "remove" and installed:
        if call("shell", "pidof", BUNDLE):
            raise SystemExit("请先正常退出工作台，保存任务后再移除分包")
        supported = call("shell", "bm", "uninstall", "-h")
        if "--module-name" not in supported:
            raise SystemExit("当前设备未提供单模块卸载，未执行操作")
        # Never fall back to a bundle-level uninstall.
        call("shell", "bm", "uninstall", "-n", BUNDLE, "-m", "navidrome")
    present, _ = inspect()
    if args.action != "status" and present != (args.action == "install"):
        raise SystemExit("模块状态未达到预期，请检查系统支持、版本和签名。主程序仍在")
    print("Music 工作台 0.1.0 · 主程序已安装 · Navidrome 系统分包" + ("已安装" if present else "未安装"))


if __name__ == "__main__":
    main()
