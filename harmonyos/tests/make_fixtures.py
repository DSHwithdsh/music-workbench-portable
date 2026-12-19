"""Generate an isolated folder for the PC emulator or a user-authorized test device."""
import argparse
import math
from pathlib import Path
import subprocess
import tempfile
import wave
from test_core import png, tagged_flac


CUE = """REM DATE 2026
REM GENRE "Instrumental"
PERFORMER "工作台实验室"
TITLE "海岸线"
FILE "潮汐.flac" WAVE
  TRACK 01 AUDIO
    TITLE "前奏"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "波浪"
    INDEX 00 00:07:00
    INDEX 01 00:08:13
  TRACK 03 AUDIO
    TITLE "尾声"
    INDEX 01 00:18:74
"""


def chord(path, rate, seconds, width, base):
    data = bytearray()
    scale = 0.035 * (1 << (width * 8 - 1))
    for frame in range(rate * 2):
        t = frame / rate
        env = math.sin(math.pi * t / 2) ** 2
        for ch in (0, 1):
            sample = sum(math.sin(t * math.pi * 2 * (base * factor + ch)) for factor in (1, 1.25, 1.5))
            data.extend(int(scale * env * sample).to_bytes(width, "little", signed=True))
    with wave.open(str(path), "wb") as f:
        f.setparams((2, width, rate, 0, "NONE", "not compressed"))
        for _ in range(seconds // 2):
            f.writeframesraw(data)


def make(binary, out, ffmpeg):
    out.mkdir(parents=True, exist_ok=False)
    first = out / "01 - 晨光 #1 & 100%.wav"
    chord(first, 44100, 30, 2, 220)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        temp = Path(tmp)
        for n, name, seconds, rate, width, base in [
            (2, "潮汐", 24, 48000, 2, 196),
            (3, "蓝色时刻", 16, 96000, 3, 174),
        ]:
            src = temp / "input.wav"
            chord(src, rate, seconds, width, base)
            subprocess.run([binary, "flac", src, out, name], check=True, capture_output=True)
            tagged_flac(out / (name + ".flac"), title=name, album="海岸线", track=n, multi=n == 2)
        if ffmpeg:
            for codec, title in [("alac", "远山"), ("aac", "夜行")]:
                subprocess.run([ffmpeg, "-v", "error", "-i", first, "-t", "12", "-c:a", codec,
                                "-metadata", "album=城市声场", "-metadata", "artist=合成音源",
                                "-metadata", "title=" + title, out / (title + ".m4a")], check=True)
    (out / "封面试听.png").write_bytes(png())
    (out / "海岸线.cue").write_text(CUE, encoding="utf-8")
    (out / "示例歌词.lrc").write_text("[00:00.00]第一段合成音\n[00:04.25]第二段合成音\n", encoding="utf-8")
    (out / "示例歌词.ttml").write_text(
        '<tt xmlns="http://www.w3.org/ns/ttml"><body><div><p begin="00:00:01.20" end="00:00:03.40">'
        '和弦一</p><p begin="4.50s" end="6s">和弦二</p></div></body></tt>', encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()
    make(args.binary.resolve(), args.out, args.ffmpeg)
