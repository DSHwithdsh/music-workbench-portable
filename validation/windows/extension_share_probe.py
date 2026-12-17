"""Compare the two worker runtimes against the same isolated Windows loopback share.

This diagnostic neither provisions a share nor maps or authenticates a drive. It
only operates under a private temporary folder on the selected QA volume. Exit 2
means the frozen worker could not access the share, even if denial handling passed.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from navidrome_server import Server
from verify_navidrome import Client, digest, encode


def run(app, server, work, package):
    from extension_host import Store
    from music_core import Settings
    target = Path(r"\\localhost")/(work.drive[0]+"$")/server.music.relative_to(work.anchor)
    store=Store(app)
    store.install(package.read_bytes())
    store.enable()
    probe=server.music/"确认目录.txt"
    probe.write_bytes(os.urandom(32))
    assert (target/probe.name).read_bytes()==probe.read_bytes()
    probe.unlink()
    report=dict(root="isolated loopback SMB", host_marker_match=True)
    for name, exe in (("frozen",app/"MusicWorkbench.exe"), ("source",None)):
        print("Testing",name,flush=True)
        client=Client(store,exe)
        try:
            prior={p.relative_to(server.music) for p in server.music.rglob("*")}
            try:
                key=client.connect(server,"SMB "+name,target)
            except AssertionError as exc:
                msg=exc.args[0]
                if not isinstance(msg,tuple) or msg[0]!="add" or "65" not in msg[1]:
                    raise
                assert not client.call("status")["profiles"] and not store.route()
                assert all(x not in msg[1] for x in (server.password,str(work),str(target),server.user))
                assert prior=={p.relative_to(server.music) for p in server.music.rglob("*")}
                report[name]=dict(accepted=False, winerror=65, no_new_files_or_binding=True)
                continue
            local=work/("album-"+name)
            local.mkdir()
            song=encode(Settings().ffmpeg,local/"原始录音.flac","共享目录"+name,1)
            client.send(key,[song],local)
            client.wait(key,"done")
            final=server.music/"合成乐团"/"合成专辑"/("共享目录"+name+".flac")
            assert digest(final)==digest(song)
            # The same item can be selected under a different local alias. Confirm
            # that a track outside the user's default layout is not duplicated.
            alias=server.music/("另一个目录"+name)
            alias.mkdir()
            existing=encode(Settings().ffmpeg,alias/"本来就在库里.flac","另一条路径"+name,2)
            before={f.relative_to(server.music):digest(f) for f in server.music.rglob("*.flac")}
            client.send(key,[existing],server.music)
            rows=client.wait(key,"done",2)
            assert any(r["destination"]==existing.relative_to(server.music).as_posix() for r in rows)
            assert before=={f.relative_to(server.music):digest(f) for f in server.music.rglob("*.flac")}
            report[name]=dict(accepted=True, delivered_and_confirmed=True, local_alias_no_recopy=True)
            client.call("remove", profile=key)
        finally:
            client.close()
    return report


def main():
    parser=argparse.ArgumentParser()
    for flag in ("app","server","package","output"):
        parser.add_argument("--"+flag,type=Path,required=True)
    args=parser.parse_args()
    if sys.platform!="win32" or not __debug__:
        parser.error("Requires Windows and assertions")
    output=args.output.resolve()
    if len(output.drive)!=2 or not output.drive[0].isalpha():
        parser.error("Use a local Windows QA directory")
    if any((args.app/p).exists() for p in ("settings.json","Music","data","logs","diagnostics")):
        parser.error("Use a pristine build")
    output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work=Path(tmp)
        app=work/"测试 工作台"
        shutil.copytree(args.app,app)
        os.environ.update(TEMP=tmp,TMP=tmp,TMPDIR=tmp,MUSIC_WORKBENCH_ROOT=str(app),
                          MUSIC_WORKBENCH_CRED_DIR=str(work/"isolated"))
        with Server(args.server,work/"loopback") as server:
            result=run(app,server,work,args.package.resolve())
    (output/"share.json").write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(result)
    if not all(result[name]["accepted"] for name in ("frozen","source")):
        raise SystemExit(2)


if __name__=="__main__":
    main()
