"""Exercise a pinned 0.3.8 or 0.4.2 client and its next packaged helper offline.

Only HTTP I/O is simulated. All installers, checksums, staging, legacy backups,
new helper processes, restarts and subsequent temporary-file cleanup are real.
Run in a separate interpreter and point exclusively at clean test artifacts.
"""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as wt
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from urllib.response import addinfourl

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
import windows_update as current
from extension_host import _job
from normal_launch import visible_windows

CLIENTS = {
    "0.3.8": ("0.3.7", "0.4.0", {
        "app_updater": "8faa99445f105ec1157f192962f916961741272ce48b76ecd5ddf0b5444d5677",
        "windows_update": "16e2a5428a3830de2006dc2334cd3eb90be11670275ecd128bfbf9a15e972e05",
    }),
    "0.4.2": ("0.4.1", "0.4.3", {
        "app_updater": "d688f636a7c98b860fb194b532f28df548d09cf6875d367706c83c6ac7623eca",
        "windows_update": "a6f9263e2f8f56f130809c2efc2799fc1201f05383b54324d7662edbf4f315c4",
    }),
}


def original_module(folder, name, checksums):
    script = folder/"source"/(name+".py")
    assert current.digest(script)==checksums[name]
    spec=importlib.util.spec_from_file_location("old_"+name,script)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def close_restarted_test_app(exe, version="0.4.0"):
    """Match the exact ephemeral image path before posting WM_CLOSE."""
    user=ctypes.windll.user32
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.OpenProcess.argtypes=[wt.DWORD,wt.BOOL,wt.DWORD]
    k.OpenProcess.restype=wt.HANDLE
    k.CloseHandle.argtypes=[wt.HANDLE]
    k.QueryFullProcessImageNameW.argtypes=[wt.HANDLE,wt.DWORD,wt.LPWSTR,ctypes.POINTER(wt.DWORD)]
    k.WaitForSingleObject.argtypes=[wt.HANDLE,wt.DWORD]
    hits=[]

    @ctypes.WINFUNCTYPE(wt.BOOL,wt.HWND,wt.LPARAM)
    def visit(hwnd, _):
        if not user.IsWindowVisible(hwnd):
            return True
        title=ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd,title,len(title))
        if "标签与歌词" not in title.value or f"v{version}" not in title.value:
            return True
        pid=wt.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        handle=k.OpenProcess(0x101000,False,pid)
        if not handle:
            return True
        buf=ctypes.create_unicode_buffer(32768)
        n=wt.DWORD(len(buf))
        if k.QueryFullProcessImageNameW(handle,0,buf,ctypes.byref(n)) and Path(buf.value)==exe:
            hits.append((handle,hwnd))
            return False
        k.CloseHandle(handle)
        return True

    end=time.monotonic()+20
    while time.monotonic()<end and not hits:
        user.EnumWindows(visit,0)
        time.sleep(.1)
    assert len(hits)==1, "Isolated application did not restart"
    handle, hwnd=hits[0]
    try:
        assert user.PostMessageW(hwnd,0x10,0,0)
        assert k.WaitForSingleObject(handle,20000)==0
    finally:
        k.CloseHandle(handle)


@contextmanager
def isolated(work):
    previous=tempfile.tempdir
    try:
        tempfile.tempdir=str(work)
        with patch.dict(os.environ,TEMP=str(work),TMP=str(work),TMPDIR=str(work),
                        MUSIC_WORKBENCH_CRED_DIR=str(work/"empty-profile")):
            yield
    finally:
        tempfile.tempdir=previous


def check(work,prior,old,assets):
    origin = current.version(old)
    previous, target, checksums = CLIENTS[origin]
    assert current.version(prior) == previous
    feed=original_module(old,"app_updater",checksums)
    with patch.dict(sys.modules,app_updater=feed):
        client=original_module(old,"windows_update",checksums)
    assert feed.APP_VERSION==origin
    assert client.installed(old)==client.installed(prior)
    root=work/"用户目录 & [升级测试]"
    shutil.copytree(prior,root)
    current.apply(root,old,current.probe)
    (older,)=root.glob(".mw-previous-*")
    legacy=root/".mw-update-backup"
    older.rename(legacy)
    assert current.version(legacy)==previous
    flags=root/".release-notices"
    flags.mkdir()
    (flags/"disabled").touch()
    (flags/"disable-check").touch()
    settings=root/"settings.json"
    settings.write_text('{"auto_open_service_on_startup":false,"remember_service_credentials":false}',encoding="utf-8")
    saved=current.digest(settings)
    url=feed.RELEASES+f"/download/v{target}%2Bwindows/"
    paths={url+p.name:p for p in assets}
    release=dict(tag_name=f"v{target}+windows",draft=False,prerelease=False,
                 assets=[dict(name=p.name,state="uploaded",browser_download_url=u,size=p.stat().st_size,
                              digest="sha256:"+current.digest(p)) for u,p in paths.items()])
    entries=[dict(release,tag_name="v9.0.0+macos"),release]
    with patch.object(feed,"_release_json",return_value=entries):
        update=feed.check_latest_release()
    assert update["status"]=="update_available" and update["release"]==release
    requested=[]
    def transport(request,timeout):
        requested.append(request.full_url)
        return addinfourl(paths[request.full_url].open("rb"),{},request.full_url,200)
    with patch.object(client,"urlopen",side_effect=transport):
        stage=client.prepare(release,root,threading.Event(),lambda *args:None)
    selected=assets[0] if client.installed(root) else assets[1]
    assert requested==[url+selected.name+".sha256",url+selected.name]
    assert stage.is_relative_to(work) and stage.parent.parent==work
    assert not (stage.parent/selected.name).exists()
    assert client.version(stage)==target

    # Model the old client's exit. Only the disposable helper and its child
    # processes are placed in the kill-on-job-close test job.
    with subprocess.Popen([sys.executable,"-B","-c","import sys;sys.stdin.readline()"],
                          stdin=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as parent:
        helper=subprocess.Popen([stage/client.EXE,"--apply-update",str(parent.pid),root],
                                cwd=stage,env=client.child_env())
        try:
            release_job=_job(helper)
        except BaseException:
            parent.stdin.close()
            helper.terminate()
            helper.wait(10)
            raise
        try:
            parent.stdin.close()
            parent.wait(10)
            until=time.monotonic()+80
            while helper.poll() is None and time.monotonic()<until:
                if any("更新失败" in t for t in visible_windows(helper.pid)):
                    raise AssertionError("Isolated helper reported update failure")
                time.sleep(.3)
            assert helper.wait(timeout=2)==0
            until=time.monotonic()+30
            while stage.parent.exists() and time.monotonic()<until:
                time.sleep(.2)
            assert not stage.parent.exists(), "Restarted program did not clean its stage"
            close_restarted_test_app(root/client.EXE,target)
        finally:
            release_job()
    assert current.version(root)==target and current.digest(settings)==saved
    current.inventory(root,True)
    (retained,)=root.glob(".mw-previous-*")
    assert current.version(retained)==origin and not legacy.exists()
    return {"client":origin,"target":target,"feed":"offline fixture","selected":selected.name,
            "real_helper":True,"restarted":True,"deleted_download":True,"deleted_staging":True,
            "settings_unchanged":True,"only_retained_backup":origin}


def main():
    parser=argparse.ArgumentParser()
    for opt in ("setup","zip","extension","prior-portable","old-portable","prior-installer","old-installer","output"):
        parser.add_argument("--"+opt,type=Path,required=True)
    args=parser.parse_args()
    if os.name!="nt" or not __debug__:
        parser.error("Use Windows with assertions enabled")
    dest=args.output.resolve()
    dest.mkdir(parents=True,exist_ok=False)
    artifacts=[args.setup.resolve(),args.zip.resolve(),args.extension.resolve()]
    artifacts += [p.with_name(p.name+".sha256") for p in artifacts]
    results={}
    for variant in ("portable","installer"):
        prior=getattr(args,"prior_"+variant).resolve()
        old=getattr(args,"old_"+variant).resolve()
        for path in (prior,old):
            if any((path/f).exists() for f in ("settings.json","Music","data","logs","diagnostics")):
                parser.error("Use only pristine build outputs")
        with tempfile.TemporaryDirectory(dir=dest) as tmp, isolated(Path(tmp)):
            results[variant]=check(Path(tmp),prior,old,artifacts)
        print(variant,results[variant],flush=True)
    (dest/"handoff.json").write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
