"""Launch the real Windows program with a queued event and check startup/shutdown."""
import argparse
import ctypes
import json
import msvcrt
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time

from navidrome_server import Server
from normal_launch import wait_window
from verify_navidrome import Client, digest, encode, eventually


def worker_running(store):
    path=store.state/"worker.lock"
    if not path.exists():
        return False
    with path.open("r+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK,1)
        except OSError:
            return True
        msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
        return False


def run(work, app, package, server):
    from extension_host import Store
    from music_core import Settings
    flags=app/".release-notices"
    flags.mkdir()
    (flags/"disabled").touch()
    (flags/"disable-check").touch()
    (app/"settings.json").write_text('{"auto_open_service_on_startup":false,"remember_service_credentials":false}',
                                    encoding="utf-8")
    exe=app/"MusicWorkbench.exe"
    store=Store(app)
    store.install(package.read_bytes())
    store.enable()
    client=Client(store,exe)
    try:
        key=client.connect(server,"重启测试",server.music)
        client.call("auto",profile=key)
    finally:
        client.close()
    assert not worker_running(store)
    local=work/"下载成品"
    local.mkdir()
    song=encode(Settings().ffmpeg,local/"原始文件.flac","重启可见",1)
    fingerprint=digest(song)
    store.on_archive(local)([dict(path=str(song),sha256=fingerprint)])
    home=store.profile_dir(key)
    event, = (home/"inbox").glob("*.json")
    target=server.music/"合成乐团/合成专辑/重启可见.flac"

    def confirmed():
        with sqlite3.connect((home/"queue.sqlite").as_uri()+"?mode=ro",uri=True) as db:
            results=db.execute("SELECT result FROM jobs").fetchall()
        db.close()
        return results==[("done",)]

    report={}
    for mode in ("disabled","enabled","abrupt"):
        if mode=="disabled":
            store.disable()
        elif mode=="enabled":
            store.enable()
        process=subprocess.Popen([exe],cwd=app)
        try:
            hwnd=wait_window(process,"标签与歌词")
            if mode=="disabled":
                for _ in range(20):
                    assert not worker_running(store) and event.is_file() and not target.exists()
                    time.sleep(.1)
            else:
                eventually(lambda:worker_running(store),10)
                eventually(confirmed)
                assert not event.exists()
                assert digest(target)==digest(song)==fingerprint
                assert len(list(server.music.rglob("*.flac")))==1
            if mode=="abrupt":
                process.kill()
            else:
                assert ctypes.windll.user32.PostMessageW(hwnd,0x10,0,0)
            code=process.wait(20)
            assert (code==0)==(mode!="abrupt")
            eventually(lambda:not worker_running(store),5)
            assert server.api("ping")["status"]=="ok"
            report[mode]=True
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(5)
    assert store.route()==key and confirmed()
    return report


def main():
    parser=argparse.ArgumentParser()
    for flag in ("app","server","package","output"):
        parser.add_argument("--"+flag,type=Path,required=True)
    args=parser.parse_args()
    if os.name!="nt" or not __debug__:
        parser.error("Use Windows and enable assertions")
    if any((args.app/p).exists() for p in ("settings.json","Music","data","logs","diagnostics")):
        parser.error("Use only a pristine build")
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work=Path(tmp)
        app=work/"临时工作台"
        shutil.copytree(args.app,app)
        os.environ.update(TEMP=tmp,TMP=tmp,TMPDIR=tmp,MUSIC_WORKBENCH_ROOT=str(app),
                          MUSIC_WORKBENCH_CRED_DIR=str(work/"isolated"))
        with Server(args.server,work/"loopback") as server:
            report=run(work,app,args.package.resolve(),server)
    print(report)
    (output/"lifetime.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
