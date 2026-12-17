"""Opt-in, disposable, local-only demo. Kept out of all application packages."""
import argparse
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from navidrome_server import Server
from normal_launch import wait_window
from verify_navidrome import Client, digest, eventually, make_album


def prompt(message, flags):
    return ctypes.windll.user32.MessageBoxW(None,message,"Windows 0.4.0 · Navidrome 隔离演示",flags)


def demonstrate(args):
    if sys.platform!="win32" or not __debug__:
        raise RuntimeError("Use Windows with assertions enabled")
    if any((args.app/f).exists() for f in ("Music","logs","settings.json","data","diagnostics")):
        raise RuntimeError("Use a fresh test build")
    if not args.verify and prompt(
            "将创建临时工作台，并仅在本机启动一个 Navidrome 测试实例。\n"
            "本次演示会在临时副本中安装并启用配套组件，使用随机测试账号。\n\n"
            "打开后点「扩展中心」查看 3 首合成歌曲入库，或去「我的音乐库」右键发送其余曲目。"
            "在「曲库搜索」输入“合成小节”可试听。\n\n"
            "关闭演示工作台会停止测试实例并清理整个临时目录。请勿放入私人文件、登录真实账号或启动下载服务。"
            "\n\n是否开始演示？",0x31)!=1:
        return
    args.work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="demo-",dir=args.work.resolve()) as tmp:
        work=Path(tmp)
        app=work/"工作台"
        shutil.copytree(args.app,app)
        os.environ.update(TEMP=tmp,TMP=tmp,TMPDIR=tmp,MUSIC_WORKBENCH_ROOT=str(app),
                          MUSIC_WORKBENCH_CRED_DIR=str(work/"isolated"))
        from extension_host import Store, _job
        from music_core import Settings, atomic_json
        if digest(args.server)!="144ccf386f4f705f1737282bd373ab53bd0be7643cd83fd876d0b63b050c10d1":
            raise ValueError("This demo uses the Windows x64 0.65.0 test server")
        flags=app/".release-notices"
        flags.mkdir()
        (flags/"disabled").touch()
        (flags/"disable-check").touch()
        local=work/"合成专辑"
        atomic_json(app/"settings.json",dict(output=str(local),auto_open_service_on_startup=False,
                                            remember_service_credentials=False))
        songs=make_album(Settings().ffmpeg,local)
        store=Store(app)
        store.install(args.package.read_bytes())
        store.enable()
        exe=app/"MusicWorkbench.exe"
        with ExitStack() as tasks:
            server=Server(args.server,work/"示例服务器")
            server.start()
            tasks.callback(server.stop)
            tasks.callback(_job(server.proc))
            client=Client(store,exe)
            try:
                key=client.connect(server,"仅本机 · 演示曲库",server.music)
                client.call("auto",profile=key)
                publish=store.on_archive(local)
                client.call("auto",profile="")
            finally:
                client.close()
            publish([dict(path=str(song),sha256=digest(song)) for song in songs[:3]])
            assert not store.route()
            proc=subprocess.Popen([exe],cwd=app)
            try:
                tasks.callback(_job(proc))
                hwnd=wait_window(proc,"标签与歌词")
                set_title=ctypes.windll.user32.SetWindowTextW
                set_title.argtypes=[wintypes.HWND,wintypes.LPCWSTR]
                assert set_title(hwnd,"【隔离演示】Music 工作台 v0.4.0   ·   打开「扩展中心」查看入库   ·   退出清理演示数据")
                if args.verify:
                    def indexed():
                        if proc.poll() is not None:
                            raise RuntimeError("Demo application quit before delivery")
                        songs=server.api("search3",query="合成小节",songCount=10)["searchResult3"].get("song",[])
                        return len(songs)==3
                    eventually(indexed)
                    assert {digest(s) for s in songs[:3]}=={digest(f) for f in server.music.rglob("*.flac")}
                    assert len(list(local.glob("*.flac")))==10
                    assert ctypes.windll.user32.PostMessageW(hwnd,0x10,0,0)
                assert proc.wait(timeout=20 if args.verify else None)==0
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(10)
        time.sleep(.3)
    if args.verify:
        assert not work.exists() and server.proc is None
        print("Demo passed: desktop delivery of 3/10 synthetic songs, server and temporary copy closed.")


def main():
    parser=argparse.ArgumentParser()
    for flag in ("app","server","package","work"):
        parser.add_argument("--"+flag,type=Path,required=True)
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    try:
        demonstrate(args)
    except Exception:
        if args.verify:
            raise
        prompt("演示未完成，请检查本机测试文件是否齐全，或稍候重新打开。日用工作台不受影响。",0x10)
        raise SystemExit(1) from None


if __name__=="__main__":
    main()
