"""Make a separate simulator-only sender, with synthetic music and sidecars and no permissions."""
import argparse
import json
from pathlib import Path
import shutil
from test_core import png, tone


def make(dest):
    root = Path(__file__).resolve().parents[1]
    dest.mkdir(exist_ok=False, parents=True)
    for path in ("hvigorfile.ts", "hvigor/hvigor-config.json5", "entry/hvigorfile.ts",
                 "AppScope/resources/base/media/app_icon.svg", "entry/src/main/resources/base/element/string.json",
                 "entry/src/main/resources/base/element/color.json", "entry/src/main/resources/base/profile/main_pages.json"):
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / path, dest / path)
    def write(path, data):
        file = dest / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    def read(path):
        return json.loads((root / path).read_text())
    identity = read("AppScope/app.json5")
    identity["app"]["bundleName"] = "io.github.dshwithdsh.mwbdragtest"
    write("AppScope/app.json5", identity)
    write("AppScope/resources/base/element/string.json", {"string": [{"name": "app_name", "value": "合成音频测试"}]})
    write("oh-package.json5", read("oh-package.json5"))
    write("entry/oh-package.json5", {"name": "entry", "version": "0.1.0", "dependencies": {}})
    profile = read("build-profile.json5")
    profile["app"].pop("signingConfigs", None)
    for product in profile["app"]["products"]:
        product.pop("signingConfig", None)
    write("build-profile.json5", profile)
    write("entry/build-profile.json5", {"apiType": "stageMode", "targets": [{"name": "default"}]})
    module = read("entry/src/main/module.json5")["module"]
    module.pop("requestPermissions", None)
    module["abilities"][0].update(minWindowWidth=350, minWindowHeight=300)
    write("entry/src/main/module.json5", {"module": module})
    for name in ("pages/Index.ets", "entryability/EntryAbility.ets"):
        target = dest / "entry/src/main/ets" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / "tests/drag_source" / target.name, target)
    audio = dest / "entry/src/main/resources/rawfile/synthetic.wav"
    audio.parent.mkdir(parents=True)
    tone(audio, 3)
    root = audio.parent
    tone(root / "second.wav", 5, rate=48000, frequency=660)
    (root / "cover.png").write_bytes(png())
    (root / "song.lrc").write_text(
        "[ti:清晨的光]\n[ar:测试乐团]\n[al:合成专辑]\n[00:00.00]跨应用测试\n[00:01.00]第二句\n", encoding="utf-8")
    for name, line in [("song", "同名 TTML 歌词"), ("second", "另一首歌的歌词")]:
        (root / f"{name}.ttml").write_text(
            '<tt xmlns="http://www.w3.org/ns/ttml"><body><div><p begin="00:00:01.20" end="00:00:02.40">'
            + line + '</p></div></body></tt>', encoding="utf-8")
    sheet = ('TITLE "拖入分轨"\nFILE "拖放样本 #1.wav" WAVE\n  TRACK 01 AUDIO\n'
             '    TITLE "第一部分"\n    INDEX 01 00:00:00\n  TRACK 02 AUDIO\n'
             '    TITLE "第二部分"\n    INDEX 01 00:01:38\n')
    (root / "show.cue").write_text(sheet, encoding="utf-8")
    (root / "invalid.cue").write_text(sheet.replace("拖放样本 #1.wav", "../拖放样本 #1.wav"), encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("destination", type=Path)
    make(cli.parse_args().destination)
