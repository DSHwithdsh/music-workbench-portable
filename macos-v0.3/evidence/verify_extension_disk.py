"""Test a missing and substituted removable library on a disposable Apple Silicon Mac."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import plistlib
import secrets
import subprocess
import sys
import tempfile
import time

from verify_navidrome import Client, Server, digest, encode, eventually


def disk(*options):
    return subprocess.run(["hdiutil", *map(str, options)], capture_output=True, check=True, timeout=40).stdout


@contextmanager
def mounted(image, mount):
    assert not mount.exists()
    info = plistlib.loads(disk("attach", "-nobrowse", "-plist", image))
    assert mount.is_mount() and any(row.get("mount-point")==str(mount) for row in info["system-entities"])
    try:
        yield
    finally:
        for attempt in range(6):
            try:
                disk("detach", mount)
                break
            except subprocess.CalledProcessError:
                if attempt==5:
                    raise
                time.sleep(1)


@contextmanager
def running(client, server):
    server.start(create=False)
    try:
        client.start()
        yield
    finally:
        client.close()
        server.stop()


def exercise(work, binary, package):
    os.environ["MUSIC_WORKBENCH_ROOT"] = str(work/"本机数据")
    from extension_host import Store
    from music_core import Settings
    store = Store()
    store.install(package.read_bytes())
    store.enable()
    name = "MWN"+secrets.token_hex(3).upper()
    mount = Path("/Volumes")/name
    original, other = work/"original.dmg", work/"other.dmg"
    for image in (original, other):
        disk("create", "-size", "96m", "-fs", "ExFAT", "-volname", name, image)
    server = Server(binary, work/"external")
    server.music = mount/"曲库 外置"
    server.env["ND_MUSICFOLDER"] = str(server.music)
    local = work/"local"
    local.mkdir()
    first = encode(Settings().ffmpeg, local/"本地.flac", "外置一", 1)
    first.with_suffix(".lrc").write_text("[00:01.00]测试", encoding="utf-8")
    second = encode(Settings().ffmpeg, local/"归档.flac", "外置二", 2, freq=910)
    dest = server.music/"合成乐团/合成专辑"
    with mounted(original, mount):
        server.music.mkdir()
        with server:
            client = Client(store)
            try:
                key = client.connect(server, "外置", server.music)
                assert client.call("auto", profile=key)==key
                client.send(key, [first], local)
                client.wait(key, "done")
                assert digest(dest/"外置一.flac")==digest(first)
                assert digest(dest/"外置一.lrc")==digest(first.with_suffix(".lrc"))
            finally:
                client.close()
    assert not mount.exists()
    # An archive on the local drive may finish while its target is unplugged.
    store.on_archive(local)([dict(path=str(second), sha256=digest(second))])
    client.start()
    try:
        client.wait(key, "offline")
        assert not mount.exists()
    finally:
        client.close()
    with mounted(other, mount):
        server.music.mkdir()
        with running(client, server):
            assert client.call("test", profile=key, fail=True)
            client.call("retry", profile=key)
            eventually(lambda: client.call("status")["profiles"][0]["blocked"], timeout=20)
            assert not list(server.music.rglob("*.flac")) and not list(server.music.rglob("*.part"))
    with mounted(original, mount):
        with running(client, server):
            client.call("test", profile=key)
            client.call("retry", profile=key)
            client.wait(key, "done", count=2)
            assert digest(dest/"外置一.flac")==digest(first) and digest(dest/"外置二.flac")==digest(second)
            assert not list(server.music.rglob("*.part"))
            client.call("remove", profile=key)
    return dict(volume="mounted exFAT image", flac_lrc=True, detached_queue=True,
                same_name_wrong_volume_blocked=True, original_volume_recovered=True)


def main():
    parser = argparse.ArgumentParser()
    for arg in ("package", "server", "output"):
        parser.add_argument("--"+arg, required=True, type=Path)
    args = parser.parse_args()
    if not __debug__ or sys.platform!="darwin" or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted":
        parser.error("Only for a disposable GitHub-hosted Mac")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as folder:
        report = exercise(Path(folder).resolve(), args.server, args.package.resolve(strict=True))
    args.output.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(report)


if __name__=="__main__":
    main()
