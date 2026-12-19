"""Extract only pure rules from the two pinned release commits; no platform tool or service starts."""
import ast
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
RELEASES = {
    "macos-0.4.1": ("964782ae665806cb0dba174110fcabdf634b3483", "macos-v0.3/src"),
    "windows-0.4.1": ("95dc59f41551221fd5b7d5ae0a5c0f763698c027", "src"),
}


def extract(rev, folder, filename, methods):
    target = f"{rev}:{folder}/{filename}.py"
    raw = subprocess.check_output(["git", "show", target], cwd=ROOT).decode("utf-8-sig")
    stage = []
    for node in ast.parse(raw).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ("DEVICE", "FORBIDDEN", "FALLBACK"):
                stage.append(node)
        if isinstance(node, ast.FunctionDef) and node.name in methods:
            stage.append(node)
    namespace = dict(re=re, ET=ET)
    exec(compile(ast.Module(stage, type_ignores=[]), target, "exec"), namespace)
    return [namespace[m] for m in methods]


def samples(platform, revision, source):
    _, transcode = extract(revision, source, "music_organizer", ["_safe_name", "transcode_name"])
    _, format_part = extract(revision, source, "music_organizer", ["_safe_name", "_format_part"])
    from string import Formatter
    for title, artist, album, track in [
        ("风与海", "工作台实验室", "海岸线", "2"), ("A:B", "Artist / Duo", "CON", "110"),
        ("音 乐", "NUL", "A&B #1", ""), ("曲名？", "组合", "未知", "abc"),
        ("[live] 雨..", "B:C", "Spring 🎧", "08")
    ]:
        values = dict(title=title, album_artist=artist, album=album, track=track)
        parts = ("{album_artist}", "{album}", "{track:02d} - {title}")
        dest = "/".join(format_part(list(Formatter().parse(part)), values) for part in parts) + ".flac"
        yield "archive", [title, artist, album, track, dest]
    quality, = extract(revision, source, "music_library", ["quality_badge"])
    lyrics, = extract(revision, source, "music_matching", ["apple_ttml"])
    names = [["", file] for file in ("01 - 中文.wav", "1. Title.flac", "1984.wav", "01_海.flac",
                                         "100%.flac", "03 - 01.wav", "11..wav", "001 试音.wav")]
    names += [[title, "01 - 文件.flac"] for title in (
        "01", "001 编号", "A:B", " A.B. ", "CON", "LPT1.bin", "prn", "空 格 #2", "NUL.", "a" * 175,
        "COM³", "A/<B>", "C?D*", ".hidden", "CONOUT$", " ...", "abc|def", "第二首🎵")]
    if platform.startswith("macos"):
        names += [[title, "标题.wav"] for title in ("曲" * 88, "🎧" * 70, "A" + "曲" * 99)]
    for title, filename in names:
        yield "names", [title, filename, transcode(title, Path(filename), ".wav")[:-4]]
    for fmt in ("ALAC", "FLAC", "WAV", "WavPack", "AAC", "MP3", "Opus"):
        for hz in (44100, 48000, 96000):
            for bits in (0, 16, 24):
                yield "quality", [fmt, hz, bits, quality(fmt, hz, bits)]
    for start in ("0", "00:03.25", "1:23.456", "12.50s", "01:02:03.52", "bad", "59.999s", "0.125"):
        out = lyrics('<tt><body><p begin="' + start + '">X</p></body></tt>')
        yield "lyrics", [start, out.get("syncedLyrics", "").removesuffix("X")]


if __name__ == "__main__":
    result = {}
    for name, values in RELEASES.items():
        result[name] = {}
        for category, sample in samples(name, *values):
            result[name].setdefault(category, []).append(sample)
    print(json.dumps(result, ensure_ascii=False))
