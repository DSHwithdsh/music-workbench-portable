"""Exercise the pinned clients' final-file receipts on synthesized audio only.

No client is imported or launched. The two production statements that hash the
outputs and build the report snapshot are evaluated in isolation. Directory
names are then substituted to model relocation to a different operating system.
"""
import argparse
import ast
import dataclasses
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
import subprocess
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import wave

from reference_rules import ROOT, RELEASES, extract


@dataclasses.dataclass
class Output:
    output: str
    status: str = "完成"


def receipt_functions(revision, folder):
    target = f"{revision}:{folder}/music_core.py"
    source = subprocess.check_output(["git", "show", target], cwd=ROOT).decode("utf-8-sig")
    pipeline, = [n for n in ast.parse(source).body if isinstance(n, ast.ClassDef) and n.name == "Pipeline"]
    methods = {n.name: n for n in pipeline.body if isinstance(n, ast.FunctionDef)}
    receipt, = [n for n in ast.walk(methods["download"]) if isinstance(n, ast.Assign)
                and ast.unparse(n.targets[0]) == "record['verified']"]
    body = compile(ast.Module([methods["report_snapshot"]], type_ignores=[]), target, "exec")
    hash_file, parse, item = extract(revision, folder, "music_core", ["file_hash", "parse_links", "download_item"])
    hash_file.__globals__.update(hashlib=hashlib, Path=Path, parse_qs=parse_qs, urlsplit=urlsplit)
    scope = dict(dataclasses=dataclasses, redact=lambda value: value)
    exec(body, scope)
    return (compile(ast.Module([receipt], type_ignores=[]), target, "exec"), hash_file,
            parse, item, scope["report_snapshot"])


def make(root):
    root.mkdir(parents=True, exist_ok=False)
    music = root / "music" / "合成 #1 & 100%"
    music.mkdir(parents=True)
    samples = []
    for index, title in enumerate(["晨光", "潮汐", "留在本机"], 1):
        out = music / (title + ".wav")
        with wave.open(str(out), "wb") as f:
            f.setparams((2, 2, 44100, 0, "NONE", ""))
            f.writeframes((bytes([index, 0, index, 0]) * 100 + bytes([0, 0, 0, 0]) * 100) * 24)
        samples.append(out)
    for platform, release in RELEASES.items():
        old = (PureWindowsPath(r"D:\音乐 Out") if platform.startswith("windows")
               else PurePosixPath("/Volumes/旧盘/音乐 Out"))
        receipt, file_hash, parse, item, snapshot = receipt_functions(*release)
        state = SimpleNamespace(downloads=[], results=[], id="synthetic",
                                stop=SimpleNamespace(is_set=lambda: False))
        for idx, path in enumerate(samples[:2], 1):
            link = f"https://music.apple.com/cn/album/example/420?i=90{idx}&l=zh"
            url, = parse(link)
            assert item(url)["adamId"] == str(900 + idx)
            record = dict(url=url, status="完成", folder="ignored-staging", audio_files=1, alerts=[])
            result = Output(str(path))
            exec(receipt, dict(record=record, results=[result], file_hash=file_hash))
            assert record["verified"][0]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
            result.output = str(old / music.name / path.name)
            record["verified"][0]["path"] = result.output
            state.results.append(result)
            state.downloads.append(record)
        state.downloads.append(dict(url=url, status="已跳过", audio_files=1, folder="ignored-staging"))
        with (root / (platform + ".json")).open("x", encoding="utf-8") as out:
            json.dump(snapshot(state), out, ensure_ascii=False, indent=2)
        print(f"{platform} verified receipts: 2 final files, 1 skip without receipt, 1 unlisted file")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path, help="a new empty test location")
    make(parser.parse_args().out)
