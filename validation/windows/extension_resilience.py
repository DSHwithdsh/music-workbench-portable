"""Terminate only our own disposable frozen worker during actual FLAC staging."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from navidrome_server import Server
from verify_navidrome import Client, encode


def interrupt(client, key, root, target, song):
    client.call("pause",profile=key,value=True)
    preview, added = client.send(key, [song], root)
    assert added["added"] == 1 and not preview["skipped"]
    row, = [r for r in client.call("rows",profile=key) if r["result"]=="waiting"]
    output = target/row["destination"]
    part = output.with_name(".mw-"+row["id"]+"-0.part")
    length = song.stat().st_size
    assert not part.exists() and not output.exists()
    client.call("pause",profile=key,value=False)
    end = time.monotonic()+60
    while time.monotonic()<end:
        try:
            with part.open("rb") as f:
                size = os.fstat(f.fileno()).st_size
        except FileNotFoundError:
            size = 0
        if 0 < size < length:
            client.worker.proc.kill()
            client.worker.proc.wait(5)
            client.close()
            break
        if size >= length or output.exists():
            raise AssertionError("Missed the interruption window")
        time.sleep(.002)
    else:
        raise TimeoutError("No partially written staging file observed")
    assert not output.exists()
    partial = part.stat()
    assert 0 < partial.st_size < length, (partial.st_size,length)
    with song.open("rb") as src, part.open("rb") as staged:
        for block in iter(lambda:staged.read(1024**2), b""):
            assert src.read(len(block)) == block
    return output, part, partial


def scenario(work, app, package, server):
    from extension_host import Store
    from music_core import Settings, file_hash
    from mutagen.flac import FLAC
    store=Store(app)
    store.install(package.read_bytes())
    store.enable()
    local=work/"合成源"
    local.mkdir()
    song=local/"断点测试.flac"
    ffmpeg=Settings().ffmpeg
    subprocess.run([ffmpeg,"-nostdin","-v","error","-f","lavfi","-i",
                    "anoisesrc=sample_rate=96000:amplitude=0.03:duration=180:seed=20261217",
                    "-ac","2","-sample_fmt","s32","-c:a","flac","-compression_level","0",
                    "-metadata","artist=验证艺人","-metadata","title=断点测试",
                    "-metadata","album=临时专辑",song], capture_output=True,check=True,timeout=80)
    original=file_hash(song)
    client=Client(store,app/"MusicWorkbench.exe")
    result={}
    try:
        key=client.connect(server,"异常恢复",server.music)
        output,part,partial=interrupt(client,key,local,server.music,song)
        query=server.api("search3",query="断点测试",songCount=1)
        assert query["status"]=="ok" and not query["searchResult3"].get("song")
        result.update(bytes_total=song.stat().st_size,interrupted_after_bytes=partial.st_size,
                      partial_invisible=True)
        client.start()
        client.wait(key,"done",timeout=75)
        assert file_hash(song)==file_hash(output)==original
        assert partial.st_ino and os.path.samestat(partial,output.stat())
        assert not part.exists() and len(list(server.music.rglob("*.flac")))==1
        result.update(same_file_resumed=True, sha256_identical=True)
        print("A real partial FLAC resumed in place and was indexed",flush=True)

        second=local/"已更换.flac"
        shutil.copyfile(song,second)
        tag=FLAC(second)
        tag["title"]="已更换"
        tag.save()
        before=file_hash(second)
        output,part,partial=interrupt(client,key,local,server.music,second)
        # Another producer claims the final name while our worker is stopped.
        encode(ffmpeg,output,"人工保留",1)
        other=file_hash(output)
        client.start()
        client.wait(key,"conflict")
        assert file_hash(second)==before and file_hash(output)==other
        assert part.stat().st_size==partial.st_size
        assert len(list(server.music.rglob("*.flac")))==2
        result.update(concurrent_file_unchanged=True,source_unchanged=True,
                      retained_unpublished_partial=True)
    finally:
        client.close()
    return result


def main():
    parser=argparse.ArgumentParser()
    for flag in ("app","server","package","output"):
        parser.add_argument("--"+flag,type=Path,required=True)
    args=parser.parse_args()
    if sys.platform!="win32" or not __debug__:
        parser.error("Requires Windows and assertions")
    if any((args.app/p).exists() for p in ("settings.json","Music","data","logs","diagnostics")):
        parser.error("Use a pristine build")
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work=Path(tmp)
        app=work/"工作台"
        shutil.copytree(args.app,app)
        os.environ.update(TEMP=tmp,TMP=tmp,TMPDIR=tmp,MUSIC_WORKBENCH_ROOT=str(app),
                          MUSIC_WORKBENCH_CRED_DIR=str(work/"isolated"))
        with Server(args.server,work/"loopback") as server:
            report=scenario(work,app,args.package.resolve(),server)
    print(report)
    (output/"interrupt.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
