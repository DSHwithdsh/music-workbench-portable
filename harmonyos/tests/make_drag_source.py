"""Make a separate simulator-only sender, with synthetic music and sidecars and no permissions."""
import argparse
from pathlib import Path
from simulator_project import project
from test_core import png, tone


def make(dest):
    project(dest, "io.github.dshwithdsh.mwbdragtest", "合成音频测试",
            Path(__file__).resolve().parent / "drag_source/Index.ets")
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
