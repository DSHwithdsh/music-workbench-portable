"""Full, packaged first installation on a fresh GitHub Windows VM only."""
import argparse
import os
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/p) for p in ("src","extensions/navidrome")]
from navidrome_server import Server
from verify_navidrome import Client, encode, digest


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--app",type=Path,required=True)
    parser.add_argument("--package",type=Path,required=True)
    args=parser.parse_args()
    if not __debug__ or not all(os.environ.get(k)==v for k,v in {
        "RUNNER_ENVIRONMENT":"github-hosted","RUNNER_OS":"Windows",
        "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_REPOSITORY":"DSHwithdsh/music-workbench-portable",
        "GITHUB_REF":"refs/heads/dev/windows-0.4.2","GITHUB_ACTIONS":"true","MW_DISPOSABLE_SERVICE":"yes"
    }.items()):
        raise SystemExit("Only authorized on the hosted Windows QA VM")
    from extension_host import Store
    import nd_service as svc
    import nd_release as rel
    base=Path(os.environ["RUNNER_TEMP"]).resolve()
    app=args.app.resolve(strict=True)
    assert app.is_relative_to(base)
    store=Store(app)
    with tempfile.TemporaryDirectory(dir=base) as name:
        root=Path(name)
        music=root/"音乐 & Albums"
        music.mkdir()
        port=23837
        assert svc.probe(port,str(music))["mode"]=="new"
        install=rel.fetch(rel.release(rel.BASE),root,lambda:False,lambda _:None)
        store.install(args.package.read_bytes())
        store.enable()
        worker=Client(store,app/"MusicWorkbench.exe")
        def run(action,**kw):
            return worker.call("deploy",action=action,port=port,**kw)
        try:
            assert run("probe",music=str(music))["mode"]=="new"
            print("PASS frozen preflight and official MSI verification",flush=True)
            result=run("install",music=str(music),package=str(install))
            assert result["owned"] and result["running"] and not result["lan"] and result["version"]==rel.BASE
            assert svc.listeners(port)==[["127.0.0.1",str(port)]]
            print("PASS frozen helper registered local-only service with packaged UAC dispatch",flush=True)
            server=Server(svc.layout()[0]/"Navidrome.exe",root/"server")
            server.url=result["url"]
            server.web("/auth/createAdmin",{"username":server.user,"password":server.password,"name":"QA","email":"qa@example.invalid"})
            key=worker.connect(server,"本机服务器",music)
            song=encode(app/"tools/amdl/wsl1/deps-win/ffmpeg.exe",root/"临时歌曲.flac","临时歌曲",5)
            worker.send(key,[song],root)
            worker.wait(key,"done")
            original=digest(song)
            dest,=music.rglob("*.flac")
            assert digest(dest)==original
            assert run("backup")["running"] and list(svc.layout()[2].glob("snapshot-*/*.db"))
            worker.close()
            assert svc.service_status()[0]==4
            worker.start()
            assert run("probe")["owned"]
            assert not run("stop")["running"]
            assert run("start")["running"]
            assert worker.call("test",profile=key)["admin"]
            print("PASS frozen server backup, worker exit, reopening, controls and DPAPI reconnection",flush=True)
            assert not run("remove")["owned"]
            assert svc.probe(port)["mode"]=="blocked"
            assert digest(dest)==original and (svc.layout()[1]/"navidrome.db").is_file()
            print("PASS uninstall kept synthetic music, database and old-backup guard",flush=True)
        finally:
            worker.close()
            if svc.probe(port)["owned"]:
                svc.apply("remove",port)


if __name__=="__main__":
    main()
