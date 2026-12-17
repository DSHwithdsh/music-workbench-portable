"""Offline Windows 0.4.0 acceptance. Creates its own app copy and two loopback servers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from navidrome_server import Server


REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO/"src"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def eventually(fn, timeout=45):
    until = time.monotonic()+timeout
    while time.monotonic()<until:
        result = fn()
        if result:
            return result
        time.sleep(.25)
    raise AssertionError("Condition timed out")


class Client:
    def __init__(self, store, exe=None):
        self.store, self.exe = store, exe
        self.replies = []
        self.worker = None
        self.start()

    def start(self):
        from extension_host import Worker
        self.worker = Worker(self.store, self.exe)
        self.receive("hello", None)

    def receive(self, op, mid, failure=False):
        while True:
            try:
                msg = self.worker.events.get(timeout=55)
            except queue.Empty:
                raise RuntimeError("Timed out waiting for "+op) from None
            self.replies.append(json.dumps(msg))
            if msg["op"] == "stopped":
                raise RuntimeError(f"Worker exited: {self.worker.proc.wait(4)}")
            if msg["op"] == op and (mid is None or msg["id"] == mid):
                if failure:
                    assert msg["error"]
                    return msg["error"]
                assert not msg["error"], (op, msg["error"])
                return msg["value"]

    def call(self, op, *, fail=False, **kw):
        return self.receive(op, self.worker.send(op, **kw), fail)

    def close(self):
        if self.worker:
            self.worker.close()
            assert self.worker.proc.poll() is not None

    def connect(self, server, label, location, *, guest=None):
        info = self.call("discover", url=server.url, user="guest" if guest else server.user,
                         secret=guest or server.password, kind="password")
        assert info["admin"] == (guest is None)
        result = self.call("add", token=info["token"], label=label, library=info["folders"][0]["id"],
                           root=str(location), layout="artist", template="", lyrics=True, cover=True)
        return result["id"]

    def wait(self, profile, result, count=1, *, timeout=45):
        def check():
            rows = self.call("rows", profile=profile)
            selected = [r for r in rows if r["result"]==result]
            if len(selected) == count:
                return selected
            if result=="done" and any(r["result"]=="error" for r in rows):
                raise AssertionError([(r["result"], r["detail"]) for r in rows[:5]])
        try:
            return eventually(check, timeout)
        except AssertionError:
            print("Queue at failure", [(r["result"],r["detail"]) for r in
                                        self.call("rows",profile=profile)[:6]], flush=True)
            raise

    def send(self, key, files, root):
        info = self.call("preview", profile=key, paths=list(map(str, files)), local=str(root))
        result = self.call("enqueue", profile=key, token=info["token"])
        return info, result


def guest_account(server):
    token = server.web("/auth/login", dict(username=server.user,password=server.password))["token"]
    secret = secrets.token_hex(16)
    server.web("/api/user", dict(userName="guest",name="Synthetic guest",password=secret,
                                  newPassword=secret,isAdmin=False), token)
    return secret


def isolated_api_key(server):
    # Only the fixture creates users/players. The installed extension uses the
    # public OpenSubsonic tokenInfo endpoint and never administers accounts.
    token = server.web("/auth/login", dict(username=server.user,password=server.password))["token"]
    key = "nds_" + "".join(secrets.choice(string.ascii_letters+string.digits) for _ in range(22))
    server.web("/api/player",dict(name="Validation",client="MusicWorkbench",apiKey=key),token)
    return key


def encode(ffmpeg, path, title, number, album="合成专辑", freq=800):
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"sine=duration=3:frequency={freq}",
           "-ac", "2", "-af", "volume=-40dB", "-metadata", f"title={title}", "-metadata", f"album={album}",
           "-metadata", "artist=虚构歌手", "-metadata", "album_artist=合成乐团",
           "-metadata", f"track={number}", "-metadata", "disc=2",
           "-c:a", "flac" if path.suffix==".flac" else "alac", path]
    subprocess.run(cmd, check=True, capture_output=True, timeout=15)
    return path


def make_album(ffmpeg, local):
    from mutagen.flac import FLAC, Picture
    local.mkdir()
    cover = local/"cover.jpg"
    subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=128x128",
                    "-frames:v", "1", cover], check=True, capture_output=True, timeout=15)
    album = []
    # Intentionally separate a plain LRC, timed TTML and language-suffixed
    # files. A returned embedded lyric must not count as a sidecar test.
    lrc = "[00:00.10]fixtureLrc\n[00:01.25]secondLine\n"
    ttml = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="en"><body><div>'
            '<p begin="00:00:00.200" end="00:00:01.000">fixtureTtml</p>'
            '<p begin="00:00:01.200" end="00:00:02.000">secondLine</p>'
            '</div></body></tt>')
    for index in range(1, 11):
        path = encode(ffmpeg, local/f"{index:02d}. 录音.flac", f"合成小节{index:02d}", index, freq=600+index*10)
        if index == 1:
            tag = FLAC(path)
            pic = Picture()
            pic.data = cover.read_bytes()
            pic.type, pic.mime, pic.width, pic.height = 3,"image/jpeg",128,128
            tag.add_picture(pic)
            tag["lyrics"] = "[00:00.20]合成歌词"
            tag["qa_field"] = ["alpha","beta"]
            tag.save()
            for ext in (".lrc", ".zh-Hans.lrc", ".ja.lrc", ".ttml"):
                path.with_suffix(ext).write_text(ttml if ext==".ttml" else "[00:00.05]测试",
                                                 encoding="utf-8")
        if index==2:
            path.with_suffix(".lrc").write_text(lrc,encoding="utf-8")
        elif index==3:
            path.with_suffix(".ttml").write_text(ttml,encoding="utf-8")
        elif index==4:
            for ext in (".ja.lrc",".zh-Hans.lrc"):
                path.with_suffix(ext).write_text(lrc,encoding="utf-8")
        album.append(path)
    return album


def pipeline_test(client, key, local):
    """The network downloader alone is replaced. Real fre:ac, tags, hashes, publication and hooks."""
    import music_core as core
    settings = core.Settings(output=str(local), workers=1)
    pipe = core.Pipeline(settings)
    source = encode(settings.ffmpeg, local/"原件.m4a", "无需序号", 7, "双格式")
    original = digest(source)
    old = pipe.run_process
    def fake(args, **kw):
        if args[0] != str(settings.downloader):
            return old(args, **kw)
        dest = Path(args[args.index("-alac-save-folder")+1])
        shutil.copyfile(source, dest/source.name)
        return 0, ""
    pipe.on_archived = client.store.on_archive(local)
    with patch.object(pipe, "run_process", side_effect=fake), patch("music_core.service_status", return_value={10020:True,20020:True}):
        pipe.download(["https://music.apple.com/us/album/id/123?i=41"], ["flac","aac"])
    report = pipe.finish()
    assert report["downloads"][0]["status"]=="完成", report["downloads"][0]["alerts"]
    assert len(report["results"])==2 and digest(source)==original
    products = {Path(row["output"]).suffix:Path(row["output"]) for row in report["results"]}
    assert products[".flac"].name=="无需序号.flac" and products[".m4a"].is_file()
    assert pipe.pcm_hash(source)==pipe.pcm_hash(products[".flac"])
    return products[".flac"]


def acceptance(app, package, server, work, smb, frozen, named_share=None):
    from extension_host import Store, NAVIDROME_SHA256
    from music_core import Settings
    from mutagen.flac import FLAC
    store = Store(app)
    music = work/"模拟下载 [新] & 歌曲"
    ffmpeg = Settings().ffmpeg
    assert not store.active() and not store.base.exists() and store.on_archive(music) is None
    assert not store.base.exists() and "nd_engine" not in sys.modules
    store.install(package.read_bytes())
    assert not store.active() and store.on_archive(music) is None
    try:
        store.install(package.read_bytes()+b"fake")
        raise AssertionError("Tampered package accepted")
    except ValueError:
        pass
    assert digest(store.package)==NAVIDROME_SHA256
    store.enable()
    a = Server(server, work/"instance-a")
    b = Server(server, work/"instance-b")
    if named_share:
        backing, share = named_share
        if not backing.is_absolute() or backing.is_symlink() or backing.is_junction() or any(backing.iterdir()):
            raise ValueError("The test share must be a new, empty QA directory")
        if not share.startswith("MW040Test") or not share[9:].isalnum():
            raise ValueError("Use a dedicated named localhost test share")
        b.music = backing/b.music.name
        b.music.mkdir()
        b.env["ND_MUSICFOLDER"] = str(b.music)
    b.env["ND_SCANNER_WATCHERWAIT"] = "1s"
    results = dict(host="frozen" if frozen else "source",
                   topology="loopback named SMB" if named_share else "loopback SMB" if smb else "local",
                   pinned_zip=True, separate_install=True)
    with a, b:
        guest = guest_account(b)
        client = Client(store, app/"MusicWorkbench.exe" if frozen else None)
        try:
            print("Connecting local and second library", flush=True)
            target = Path(r"\\localhost")/(b.music.drive[0]+"$")/b.music.relative_to(b.music.anchor) if smb else b.music
            if named_share:
                target=Path("\\\\localhost\\"+share)/b.music.name
                marker=secrets.token_hex(16)
                file=b.music/marker
                file.write_text(marker,encoding="ascii")
                assert (target/marker).read_text(encoding="ascii")==marker
                file.unlink()
            key_a = client.connect(a, "本机管理员", a.music)
            key_b = client.connect(b, "访客目录", target, guest=guest)
            assert not list(a.music.glob("MWCheck*")) and not list(b.music.glob("MWCheck*"))
            assert store.route()=="" and not any(a.music.rglob("*.flac"))
            assert client.call("test",profile=key_a)["admin"]
            assert not client.call("test",profile=key_b)["admin"]
            results["server_version"] = client.call("test",profile=key_b)["version"]
            results["real_probe_admin_guest"] = True
            api_key = isolated_api_key(a)
            info = client.call("discover",url=a.url,user="",secret=api_key,kind="apiKey")
            assert info["admin"] and info["user"]==a.user
            read_only = client.call("add", token=info["token"],label="仅查看",library=info["folders"][0]["id"],
                                    root="", layout="artist",template="",lyrics=False,cover=False)["id"]
            assert client.call("auto",profile=read_only,fail=True)
            assert store.route()==""
            results["api_key_read_only"] = True
            print("Synthetic ten-track album", flush=True)
            items = make_album(ffmpeg, music)
            album = [dict(path=str(f), sha256=digest(f)) for f in items]
            client.call("auto",profile=key_a)
            notify = store.on_archive(music)
            client.call("pause",profile=key_a,value=True)
            client.call("auto",profile=key_b)
            for _ in range(3):
                notify(album)
            assert not list(b.music.rglob("*.flac"))
            client.close()
            assert client.worker.proc.returncode==0
            store.disable()
            assert not store.active() and store.on_archive(music) is None
            assert "停用" in notify(album)
            store.enable()
            client.start()
            assert store.route()==key_b
            client.call("pause",profile=key_a,value=False)
            rows = client.wait(key_a,"done",10,timeout=95)
            assert len(client.call("rows",profile=key_a))==10 and client.call("rows",profile=key_b)==[]
            assert len(list(a.music.rglob("*.flac")))==10 and not list(b.music.rglob("*.flac"))
            assert not list(a.music.rglob("*.part"))
            folder = a.music/"合成乐团/合成专辑"
            for i, src in enumerate(items,1):
                dest = folder/f"合成小节{i:02d}.flac"
                assert digest(src)==digest(dest)
                tag = FLAC(dest)
                assert tag["tracknumber"]==[str(i)] and tag["discnumber"]==["2"]
            for ext in (".lrc",".zh-Hans.lrc",".ja.lrc",".ttml"):
                assert digest(items[0].with_suffix(ext))==digest(folder/("合成小节01"+ext))
            assert digest(music/"cover.jpg")==digest(folder/"cover.jpg")
            results.update(unique_album_tracks=len(rows), receipts=3, switched_target_retained=True,
                           preserved_art_lyrics_track_disc=True, guest_and_admin_profiles=2)
            search = client.call("search",profile=key_a,query="合成小节01")
            assert len(search)==1 and search[0]["title"]=="合成小节01"
            assert client.call("search",profile=read_only,query="合成小节01")==search
            assert not client.call("search",profile=key_b,query="合成小节01")
            assert client.call("play",profile=key_a,song=search[0]["id"],fail=True)
            search = client.call("search",profile=key_a,query="合成小节01")
            client.call("play",profile=key_a,song=search[0]["id"])
            client.call("stop_audio")
            results["search_play_and_stop"] = True
            lyric = a.api("getLyricsBySongId",id=search[0]["id"])
            results["lyrics_returned"] = len(lyric.get("lyricsList",{}).get("structuredLyrics",[]))
            assert results["lyrics_returned"]>=1
            for index,ext,value,at in ((2,".lrc","fixtureLrc",100),(3,".ttml","fixtureTtml",200)):
                name=f"合成小节{index:02d}"
                assert digest(items[index-1].with_suffix(ext))==digest(folder/(name+ext))
                song,=client.call("search",profile=key_a,query=name)
                groups=a.api("getLyricsBySongId",id=song["id"])["lyricsList"]["structuredLyrics"]
                assert any(g["synced"] and any(line.get("value")==value and line.get("start")==at
                                               for line in g["line"]) for g in groups)
                results["server_reads_"+ext[1:]]=True
            for ext in (".ja.lrc",".zh-Hans.lrc"):
                assert digest(items[3].with_suffix(ext))==digest(folder/("合成小节04"+ext))
            song,=client.call("search",profile=key_a,query="合成小节04")
            lyric=a.api("getLyricsBySongId",id=song["id"])
            assert lyric["status"]=="ok"
            results["language_suffix_only_groups"] = len(lyric.get("lyricsList",{}).get("structuredLyrics",[]))
            print("Checking real Windows fre:ac and auto archive", flush=True)
            mixed = pipeline_test(client,key_b,music)
            client.wait(key_b,"done",1)
            assert digest(mixed)==digest(b.music/"合成乐团/双格式/无需序号.flac")
            assert not list(b.music.rglob("*.m4a"))
            results["real_freac_flac_aac_only_flac_sent"] = True
            before = digest(b.music/"合成乐团/双格式/无需序号.flac")
            preview, added = client.send(key_b,[mixed, music/"原件.m4a",items[0]],music)
            assert len(preview["skipped"])==1 and added==dict(added=1,duplicates=1)
            client.wait(key_b,"done",2)
            assert digest(b.music/"合成乐团/合成专辑/合成小节01.flac")==digest(items[0])
            conflict = encode(ffmpeg, music/"同名异曲.flac","无需序号",7,"双格式",freq=624)
            client.send(key_b,[conflict],music)
            row = client.wait(key_b,"conflict")[0]
            assert digest(b.music/"合成乐团/双格式/无需序号.flac")==before and conflict.is_file()
            client.call("skip",profile=key_b,job=row["id"])
            assert not list(b.music.rglob("*.part"))
            results["manual_preview_duplicate_conflict"] = True
            print("Testing offline queue and server restart", flush=True)
            a.stop()
            path = encode(ffmpeg,music/"离线.flac","离线测试",8,"待重试")
            client.send(key_a,[path],music)
            client.wait(key_a,"offline",1)
            assert not list(a.music.rglob("离线测试.flac"))
            client.worker.proc.kill()
            client.worker.proc.wait(6)
            client.close()
            a.start(False)
            client.start()
            client.wait(key_a,"done",11,timeout=55)
            assert digest(path)==digest(a.music/"合成乐团/待重试/离线测试.flac")
            assert not list(b.music.rglob("离线测试.flac"))
            results["offline_recovery_after_termination"] = True
            for secret in (guest, a.password, b.password, api_key):
                assert secret not in "".join(client.replies)
                assert all(secret.encode() not in f.read_bytes() for f in store.state.rglob("*") if f.is_file()
                           and f.name!="worker.lock")
            results["no_plain_credentials_in_storage_or_replies"] = True
            client.close()
            store.disable(uninstall=True)
            assert store.state.exists() and not store.package.exists() and not store.active()
            assert a.api("ping")["status"]==b.api("ping")["status"]=="ok"
            store.install(package.read_bytes())
            store.enable()
            client.start()
            assert store.route()==key_b and len(client.call("rows",profile=key_a))==11
            client.call("remove",profile=read_only)
            client.call("remove",profile=key_b)
            assert store.route()=="" and not store.profile_dir(key_b).exists()
            assert len(client.call("status")["profiles"])==1 and digest(mixed)==before
            assert digest(b.music/"合成乐团/双格式/无需序号.flac")==before
            client.call("remove",profile=key_a)
            results["uninstall_reinstall_remove_keeps_music_and_servers"] = True
        finally:
            client.close()
        # Offline CLI backup/restore only on this newly-created test DB.
        a.stop()
        backups = work/"backup"
        backups.mkdir()
        a.command("backup","create","-d",str(backups))
        (db,) = list(backups.glob("*.db"))
        a.command("backup","restore","-b",str(db),"-i","-f")
        a.start(False)
        assert a.api("ping")["status"]=="ok"
        assert a.api("getSong",id=search[0]["id"])["song"]["title"]=="合成小节01"
        results["offline_cli_backup_restore"] = True
    return results


def main():
    parser = argparse.ArgumentParser()
    for option in ("app","server","package","output"):
        parser.add_argument("--"+option, type=Path, required=True)
    parser.add_argument("--smb",action="store_true", help="Use only this test's own path via localhost admin share")
    parser.add_argument("--named-share",nargs=2,metavar=("EMPTY_QA_FOLDER","TEST_SHARE"))
    parser.add_argument("--source",action="store_true")
    args = parser.parse_args()
    if not __debug__ or os.name!="nt":
        parser.error("Requires Windows Python with assertions enabled")
    base = args.output.resolve()
    base.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        work = Path(tmp)
        app = work/"测试 工作台"
        # A pristine build is required. Do not import pre-existing credentials or user music.
        if any((args.app/path).exists() for path in ("settings.json","Music","data","logs","diagnostics")):
            parser.error("--app must be a pristine, unused build")
        shutil.copytree(args.app, app)
        os.environ.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp, MUSIC_WORKBENCH_ROOT=str(app),
                          MUSIC_WORKBENCH_CRED_DIR=str(work/"isolated"))
        share=(Path(args.named_share[0]),args.named_share[1]) if args.named_share else None
        result = acceptance(app, args.package.resolve(), args.server.resolve(), work, args.smb, not args.source, share)
        time.sleep(.5)
    (base/"acceptance.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(result)


if __name__=="__main__":
    main()
