"""Synthetic Mac fault tests. Run independently of installed/optional packages."""
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock
import uuid
import zipfile

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO/"src"), str(REPO/"extensions/navidrome"), str(REPO)]

import app_updater
import extension_host as host
import music_core as core
import nd_api
import nd_engine
import nd_files as files
from build_extension import build


def uid():
    return uuid.uuid4().hex


class FakeResponse(io.BytesIO):
    def __init__(self, data, url="https://github.com/"):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class System(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch("mac_vault._key", return_value=os.urandom(32)))
        self.store = host.Store(self.root)
        self.package = build(self.root/"zip")
        self.data = self.package.read_bytes()

    def test_idle_and_no_disabled_worker(self):
        self.assertIsNone(self.store.on_archive("unused"))
        self.assertFalse(self.store.base.exists())
        self.store.install(self.data)
        with patch("subprocess.Popen") as start:
            with self.assertRaises(ValueError):
                host.Worker(self.store)
            start.assert_not_called()
        self.assertIsNone(self.store.on_archive("unused"))
        self.assertNotIn("nd_worker",sys.modules)

    def test_revised_package_same_version_requires_reenable_and_keeps_queue(self):
        self.store.install(self.data)
        self.store.enable()
        queue = self.store.state / "queue.fixture"
        queue.write_bytes(b"paused")
        # The previous 1.2.0 ZIP has the same name and manifest but a different pin.
        old = self.data + b"prior"
        self.store.package.write_bytes(old)
        self.store.enabled.write_text(json.dumps({"digest": hashlib.sha256(old).hexdigest()}))
        self.assertFalse(self.store.active())
        with self.assertRaises(ValueError):
            self.store.enable()
        self.store.install(self.data)
        self.assertFalse(self.store.active())
        self.assertFalse(self.store.enabled.exists())
        self.store.enable()
        self.assertTrue(self.store.active())
        self.assertEqual(queue.read_bytes(), b"paused")

    def test_package_tamper_bomb_and_rollback(self):
        self.store.install(self.data)
        evil = io.BytesIO()
        with zipfile.ZipFile(evil,"w",compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("../malicious.py", b"a"*(8*1024**2))
        for bad in (self.data[:-1],evil.getvalue(),self.data+b"!",b"fake"):
            with patch("zipfile.ZipFile",side_effect=AssertionError("parse before checking digest")):
                with self.assertRaises(ValueError):
                    self.store.install(bad)
            self.assertEqual(self.store.package.read_bytes(), self.data)
        with patch("os.replace",side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                self.store.install(self.data)
        self.assertEqual(self.store.package.read_bytes(), self.data)
        self.store.package.write_bytes(self.data[:-1])
        with self.assertRaises(ValueError):
            self.store.enable()
        self.assertFalse(self.store.active())

    def test_official_feed_validation(self):
        self.assertEqual(host.TAG, f"v{app_updater.APP_VERSION}+macos")
        tag = f"v{app_updater.APP_VERSION}%2Bmacos"
        api = f"https://api.github.com/repos/{app_updater.REPOSITORY}/releases/tags/{tag}"
        prefix = f"{app_updater.RELEASES}/download/{tag}/"
        side = self.package.with_name(host.NAME+".sha256").read_bytes()
        bodies = {prefix+host.NAME:self.data, prefix+host.NAME+".sha256":side}
        requested = []
        def release():
            files = bodies.copy()
            for suffix in ("arm64.dmg",):
                name = f"MusicWorkbench-{app_updater.APP_VERSION}-{suffix}"
                files[prefix+name] = b"installer or portable"
                files[prefix+name+".sha256"] = b"installer or portable checksum"
            return dict(draft=False, prerelease=False, tag_name=host.TAG,
                        assets=[dict(name=url.split("/")[-1], browser_download_url=url,
                                     digest="sha256:"+hashlib.sha256(data).hexdigest(),
                                     size=len(data),state="uploaded") for url,data in files.items()])
        def fetch(request,timeout=15):
            url = getattr(request,"full_url",request)
            requested.append(url)
            return FakeResponse(json.dumps(feed).encode() if url==api else bodies[url.replace("+","%2B")], url)
        with patch("extension_host.urlopen",side_effect=fetch), patch("mac_update.fetch",side_effect=fetch):
            feed=release()
            self.assertEqual(host.download_package(),self.data)
            self.assertEqual(requested,[api,prefix+host.NAME+".sha256",prefix+host.NAME])
            for item in feed["assets"]:
                item["browser_download_url"] = item["browser_download_url"].replace("%2B","+")
            self.assertEqual(host.download_package(),self.data)
            for field,value in (("draft",True),("prerelease",True),("tag_name","ext-navidrome-v1.0.0"),
                                ("tag_name",host.TAG.replace("+macos","+windows"))):
                feed=release()
                feed[field]=value
                with self.assertRaises(ValueError):
                    host.download_package()
            for field,value in (("digest","sha256:"+"0"*64),("state","new"),
                                ("size",host.MAX_PACKAGE+1),("browser_download_url","https://example.invalid/x"),
                                ("browser_download_url",prefix.replace("macos","windows")+host.NAME)):
                feed=release()
                feed["assets"][0][field]=value
                with self.assertRaises(ValueError):
                    host.download_package()
            for idx in (0,1,2,3):
                feed=release()
                feed["assets"].pop(idx)
                with self.assertRaises(ValueError):
                    host.download_package()
            feed=release()
            feed["assets"].append(feed["assets"][0])
            with self.assertRaises(ValueError):
                host.download_package()
            bodies[prefix+host.NAME+".sha256"]=b"0"*64+b"  "+host.NAME.encode()
            feed=release()
            with self.assertRaises(ValueError):
                host.download_package()

    def test_install_checks_final_path_before_reporting_success(self):
        read = host.read_limit
        def final_read(path):
            return b"changed after write" if path == self.store.package else read(path)
        with patch.object(host,"read_limit",side_effect=final_read):
            with self.assertRaises(ValueError):
                self.store.install(self.data)
        self.assertFalse(self.store.active())
        self.assertFalse(self.store.enabled.exists())

    def test_profile_and_purpose_bound_vault(self):
        a, b = uid(), uid()
        opaque=self.store.vault.seal(a,"connection",{"secret":"synthetic"})
        self.assertNotIn("synthetic",opaque)
        self.assertEqual(self.store.vault.open(a,"connection",opaque),{"secret":"synthetic"})
        for key, purpose in ((a,"job/1"),(b,"connection")):
            with self.assertRaises(ValueError):
                self.store.vault.open(key,purpose,opaque)
        with self.assertRaises(ValueError):
            host.ScopedVault("another").open(a,"connection",opaque)

    def test_non_success_and_failure_isolation(self):
        with patch("music_core.ROOT", self.root):
            pipe=core.Pipeline(core.Settings())
        row=dict(path="test.flac",sha256="0"*64)
        pipe.on_archived=Mock(side_effect=OSError("private-token-must-not-escape"))
        for status in ("失败","已取消","已跳过","下载中"):
            pipe.notify_archived(dict(status=status,verified=[row]))
        pipe.notify_archived(dict(status="完成"))
        pipe.on_archived.assert_not_called()
        pipe.notify_archived(dict(status="完成",verified=[row]))
        self.assertEqual(pipe.on_archived.call_count,1)
        self.assertNotIn("private-token",pipe.log_path.read_text(encoding="utf-8"))
        self.assertFalse(pipe.results)


class Protocol(unittest.TestCase):
    def test_invalid_endpoints_rejected(self):
        for value in ("file:///tmp/a","https://user:pass@host","http://host/?secret=1",
                      "http://host/../admin","https://host#foo","http://host/%2e%2e/a",
                      "http://host\\other","http://host:0","http://host:98765"):
            with self.assertRaises(ValueError,msg=value):
                nd_api.endpoint(value)
        with self.assertRaises(nd_api.Access):
            nd_api.NoRedirect().redirect_request(None,None,302,None,{},"https://example.invalid")

    def test_protocol_errors_and_redaction(self):
        for code in (40,41,44,50,70):
            api=nd_api.Api("https://example.invalid/nd","test-user","never-log-this")
            raw=json.dumps({"subsonic-response":{"status":"failed","error":{"code":code,
                          "message":"secret-data"}}}).encode()
            with patch.object(api.http,"open",return_value=FakeResponse(raw)) as req:
                with self.assertRaises(nd_api.Access) as problem:
                    api.request("ping")
                self.assertNotIn("secret",str(problem.exception))
                self.assertNotIn("never-log",str(req.call_args))
                self.assertEqual(req.call_args.args[0],"https://example.invalid/nd/rest/ping")
                self.assertIn(b"&s=",req.call_args.kwargs["data"])
                self.assertIn(b"&t=",req.call_args.kwargs["data"])
        self.assertNotIn("secret",nd_engine.clean_error(Exception("secret")))
        self.assertNotIn("private",nd_engine.clean_error(FileNotFoundError("private.flac")))

    def test_key_auth_uses_token_info(self):
        api=nd_api.Api("https://example.invalid/nd","","fake-test","apiKey")
        calls=[]
        responses=dict(ping=dict(type="navidrome",openSubsonic=True),
                       getMusicFolders=dict(musicFolders=dict(musicFolder=[dict(id=2,name="B")])),
                       getOpenSubsonicExtensions=dict(openSubsonicExtensions=[]),
                       tokenInfo=dict(tokenInfo=dict(username="sample")),getUser=dict(user=dict(adminRole=False)))
        def reply(url,data,timeout):
            calls.append(url)
            self.assertIn(b"&apiKey=fake-test",data)
            self.assertNotIn(b"&u=",data)
            self.assertNotIn("fake-test",url)
            doc=dict(status="ok",**responses[url.rsplit("/",1)[1]])
            return FakeResponse(json.dumps({"subsonic-response":doc}).encode())
        with patch.object(api.http,"open",side_effect=reply):
            self.assertEqual(api.inspect()["user"],"sample")
            self.assertEqual(len(calls),5)

    def test_compound_title_missing_in_server_search_keeps_exact_verification(self):
        api = nd_api.Api("http://localhost", "user", "fake")
        profile = dict(library="42")
        meta = dict(title="Café 乐队", artist="歌手", album="专辑", size=123, duration=3, samplingRate=44100)
        song = dict(meta, title="Cafe\u0301 乐队", id="A", suffix="flac", musicFolderId="42")
        def verify(*rows):
            def response(method, **fields):
                self.assertEqual((method, fields["musicFolderId"]), ("search3", "42"))
                self.assertIn(fields["query"], (meta["title"],"Café"))
                return {"searchResult3":{"song":[] if fields["query"] == meta["title"] else list(rows)}}
            with patch.object(api, "ensure_folder"), patch.object(api, "request", side_effect=response) as ask:
                result = api.confirm(profile, meta, "专辑/Café 乐队.flac")
                self.assertEqual(ask.call_count, 2)
                return result[0]
        self.assertEqual(verify(song, dict(song,id="B",title="Café 乐队 现场")), "A")
        self.assertIsNone(verify(dict(song, musicFolderId="41")))
        self.assertIsNone(verify(dict(song, artist="其他")))
        self.assertIsNone(verify(song,dict(song,id="B")))
        self.assertIsNone(verify(song, *[dict(song, title="Café", id=str(i)) for i in range(99)]))
        with patch.object(api, "request", return_value={"searchResult3":{"song":[song]}}) as ask:
            self.assertEqual(api.search("42", meta["title"]), [song])
            ask.assert_called_once()

    def test_ambiguous_and_cross_library_results_are_not_success(self):
        meta=dict(artist="Artist",album="Test",title="Only",size=1234,duration=10,
                  samplingRate=44100,channelCount=2,bitDepth=16,track=4,discNumber=3)
        s=dict(meta,id="abc",suffix="flac",path="Test/03-04. Only.flac")
        def match(*rows):
            return nd_api.matching_song(rows,meta,"42","Test/Only.flac")[0]
        self.assertEqual(match(s),"abc")
        for field,other in (("artist","other"),("suffix","m4a"),("musicFolderId",43),
                            ("libraryId","1"),("missing",True),("size",1235),("samplingRate",48000),
                            ("track",8),("discNumber",1),("duration",13)):
            self.assertIsNone(match(dict(s,**{field:other})))
        self.assertIsNone(match(s,dict(s,id="abc2",path="Test/Only.flac")))
        self.assertIsNone(match(dict(s,channelCount=None,samplingRate=None,bitDepth=None)))

    def test_no_elevation_or_admin_scan_retry(self):
        api=nd_api.Api("http://localhost","user","fake")
        p=dict(library="2",admin=False,version="0.65.0")
        with patch.object(api,"request",side_effect=nd_api.Refused()) as req:
            self.assertIn("等待",api.scan(p,["Album"]))
            req.assert_not_called()
            self.assertIn("等待",api.scan(dict(p,admin=True),["Album"]))
            req.assert_called_once_with("startScan",target=["2:Album"])

    def test_old_or_unknown_version_never_scans_all_libraries(self):
        api=nd_api.Api("http://localhost","user","fake")
        p=dict(library="2",admin=True)
        with patch.object(api,"request") as req:
            for version in ("0.58.9","v0.57.0","?",None,"dev"):
                self.assertIn("等待",api.scan(dict(p,version=version), ["Album"]))
            req.assert_not_called()
            for version in ("0.59.0", "v0.65.0 (test)", "1.0.1"):
                self.assertIn("已请求",api.scan(dict(p, version=version), ["Album"]))
                req.assert_called_once_with("startScan",target=["2:Album"])
                req.reset_mock()


class Files(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.local = self.base/"厂牌 (日) & 演示"
        self.music = self.base/"target"
        self.local.mkdir()
        self.music.mkdir()
        self.stop = threading.Event()
        self.p=dict(id=uid(), verified=uid(), root=str(self.music), layout="artist", template="",
                    cover=True,lyrics=True)
        files.marker(self.p).write_text(self.p["verified"],encoding="ascii")
        self.source=self.local/"01. 原始.flac"
        self.source.write_bytes(os.urandom(2300000))
        self.sha=core.file_hash(self.source)
        self.meta=dict(size=self.source.stat().st_size,title="名称")
        self.item=dict(source=str(self.source),local=str(self.local),sha=self.sha,
                       relative="唱片/名称.flac",meta=self.meta,sides=[],inside=False)
        self.job=uid()
        self.target=self.music/self.item["relative"]
        self.enterContext(patch("nd_files.verify_audio"))

    def send(self):
        return files.deliver(self.p,self.item,self.job,self.stop,Path("never-used"))

    def test_unsafe_and_unrepresentable_paths_rejected(self):
        for part in ("..","../escape",".hidden","a/b/../z","a:b.txt","x\\prn.txt",
                     "C:music","\\\\server\\share\\data","file.", "f ","a?" , "歌"*256):
            with self.assertRaises(ValueError,msg=part):
                files.under(self.music,part,True)
        for template in ("..\\{title}","C:/{track}","NUL/{title}", "ftp:{title}",
                         "file/{title.__class__}", "x"*240):
            with self.assertRaises(ValueError,msg=template):
                files.validate_template(dict(self.p,template=template,layout="custom"))
        self.assertEqual(files.validate_template(dict(self.p,template="{disc:02d}/{title}",layout="custom")),
                         "01/示例曲目.flac")
        self.assertEqual(files.validate_template(dict(self.p,layout="album")),"专辑/示例曲目.flac")
        self.assertEqual(files.validate_template(dict(self.p,layout="relative")),"示例曲目.flac")
        self.assertFalse((self.base/"escape").exists())

    def test_unc_device_names_and_unsafe_share_rejected_before_io(self):
        with patch.object(Path, "lstat",side_effect=AssertionError("unexpected share access")):
            for path in (r"\\?\C:\music",r"\\.\pipe\music",r"\\test\..\music",
                         r"\\host\folder:stream\file",r"\\host\share\..\music",r"\\host\share\NUL"):
                with self.assertRaises(ValueError,msg=path):
                    files.canonical(path)

    def test_only_existing_finder_mounts_allowed(self):
        with patch("nd_files.canonical",return_value=Path("/Volumes/SMB/Music")), \
             patch.object(Path,"is_dir",return_value=True), patch.object(Path,"is_mount",return_value=False):
            with self.assertRaisesRegex(ValueError,"挂载"):
                files.selected_root("/Volumes/SMB/Music")
        with self.assertRaises(FileNotFoundError):
            files.selected_root(self.music / "missing")
        self.assertFalse((self.music / "missing").exists())
        self.assertEqual(files.selected_root(self.music), self.music)

    def test_physical_alias_uses_existing_file_and_rejects_wrong_content(self):
        rel = self.source.relative_to(self.local)
        files.marker(dict(self.p,root=str(self.local))).write_bytes(files.marker(self.p).read_bytes())
        with self.assertRaises(files.Conflict):
            self.send()
        self.assertFalse(self.target.exists())
        (self.music/rel).write_bytes(self.source.read_bytes())
        self.assertIn("未重复", self.send())
        self.assertEqual(self.item["relative"],rel.as_posix())
        self.assertTrue(self.item["inside"])
        self.assertFalse(self.target.exists())

    def test_busy_staging_file_is_retried_before_publish(self):
        original=files._stream
        count=0
        def lock(*args):
            nonlocal count
            count+=1
            if count<=2:
                raise OSError(errno.EBUSY, "locked")
            original(*args)
        with patch("nd_files._stream", side_effect=lock):
            self.send()
        self.assertEqual(count,3)
        self.assertEqual(core.file_hash(self.target), self.sha)

    def test_replaced_volume_and_symlink_do_not_escape(self):
        token=files.marker(self.p)
        token.write_text(uid())
        with self.assertRaises(nd_api.Access):
            self.send()
        token.write_text(self.p["verified"])
        self.target.parent.symlink_to(self.local, target_is_directory=True)
        try:
            with self.assertRaises(ValueError):
                self.send()
            self.assertFalse((self.local/self.target.name).exists())
        finally:
            self.target.parent.unlink()

    def test_forged_part_hard_link_is_not_written(self):
        self.target.parent.mkdir()
        part=self.target.with_name(f".mw-{self.job}-0.part")
        other=self.base/"unrelated.bin"
        other.write_bytes(self.source.read_bytes()[:256])
        os.link(other,part)
        with self.assertRaises(files.Conflict):
            self.send()
        self.assertEqual(other.stat().st_size,256)

    def test_unicode_equivalent_name_never_overwritten(self):
        # APFS usually maps the two spellings to one inode. SMB may instead
        # treat them as distinct. Both must preserve the original FLAC.
        original = self.music / "Cafe\u0301"
        original.mkdir()
        existing = original / "test.flac"
        existing.write_bytes(b"original")
        alias = self.music / "Café"
        if alias.exists():
            self.assertTrue(original.samefile(alias))
        else:
            with self.assertRaises(files.Conflict):
                files.under(self.music, "Café/test.flac", True)
        self.item.update(relative="Café/test.flac")
        with self.assertRaises(files.Conflict):
            self.send()
        self.assertEqual(existing.read_bytes(), b"original")
        self.assertEqual(len(list(self.music.rglob("*.flac"))), 1)

    def test_same_destination_unchanged_and_source_changed(self):
        self.target.parent.mkdir()
        self.target.write_bytes(b"other")
        with self.assertRaises(files.Conflict):
            self.send()
        self.assertEqual(self.target.read_bytes(),b"other")
        self.target.unlink()
        self.source.write_bytes(b"edited")
        with self.assertRaises(files.Conflict):
            self.send()
        self.assertFalse(self.target.exists())

    def test_resume_checked_prefix_and_do_not_append_to_bad_part(self):
        self.target.parent.mkdir()
        part=self.target.with_name(f".mw-{self.job}-0.part")
        part.write_bytes(b"wrong-prefix!")
        with self.assertRaises(files.Conflict):
            self.send()
        self.assertEqual(part.read_bytes(),b"wrong-prefix!")
        part.write_bytes(self.source.read_bytes()[:12345])
        self.send()
        self.assertEqual(core.file_hash(self.target),self.sha)
        self.assertIn("未重复",self.send())
        self.assertFalse(part.exists())

    def test_no_half_audio_on_disk_full_then_recovery(self):
        with patch("os.fsync",side_effect=OSError(errno.ENOSPC,"disk full")):
            with self.assertRaises(OSError):
                self.send()
        self.assertFalse(self.target.exists())
        self.assertEqual(len(list(self.music.rglob("*.part"))),1)
        self.send()
        self.assertEqual(core.file_hash(self.target),self.sha)

    def test_cancel_after_first_block_then_resume(self):
        calls=0
        def abort(stop):
            nonlocal calls
            calls+=1
            if calls==3:
                raise InterruptedError()
        with patch.object(files,"check_stop",side_effect=abort):
            with self.assertRaises(InterruptedError):
                self.send()
        self.assertFalse(self.target.exists())
        part=next(self.music.rglob("*.part"))
        self.assertEqual(part.stat().st_size,files.BLOCK)
        self.send()
        self.assertEqual(core.file_hash(self.target),self.sha)

    def test_busy_then_release_and_late_conflict(self):
        err=OSError(errno.EBUSY, "locked")
        real=files.rename_new
        def race(part,dest):
            dest.write_bytes(b"late")
            real(part,dest)
        with patch("nd_files.rename_new",side_effect=[err,err,FileExistsError()]) as call:
            with self.assertRaises(files.Conflict):
                self.send()
            self.assertEqual(call.call_count,3)
        with patch("nd_files.rename_new",side_effect=race):
            with self.assertRaises(files.Conflict):
                self.send()
        self.assertEqual(self.target.read_bytes(),b"late")

    def test_companions_first_do_not_replace_extras(self):
        self.target.parent.mkdir()
        for name in ("cover.jpg", "01. 原始.zh-CN.lrc", "01. 原始.ttml", "01. 原始.doc", "._01. 原始.lrc"):
            (self.local/name).write_bytes(b"new")
        for name in ("folder.jpg","名称.ttml"):
            (self.target.parent/name).write_bytes(b"old")
        for src,dest in files.companions(self.source,Path(self.item["relative"]),self.p):
            self.item["sides"].append(dict(source=str(src),relative=dest.as_posix(),sha=core.file_hash(src),
                                           cover=src.name=="cover.jpg"))
        with patch("nd_files.rename_new",wraps=files.rename_new) as moved:
            self.send()
        self.assertEqual([call.args[1].name for call in moved.call_args_list],["名称.zh-CN.lrc","名称.flac"])
        self.assertEqual((self.target.parent/"folder.jpg").read_bytes(),b"old")
        self.assertEqual((self.target.parent/"名称.ttml").read_bytes(),b"old")
        self.assertEqual((self.target.parent/"名称.zh-CN.lrc").read_bytes(),b"new")

    def test_inside_existing_library(self):
        self.item.update(source=str(self.target),inside=True)
        self.target.parent.mkdir()
        self.target.write_bytes(self.source.read_bytes())
        self.assertIn("未重复",self.send())
        self.target.unlink()
        with self.assertRaises(files.Conflict):
            self.send()
        self.assertFalse(self.target.exists())


class QueueLifecycle(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base/"server"
        self.root.mkdir()
        self.stop = threading.Event()
        self.enterContext(patch("mac_vault._key", return_value=os.urandom(32)))
        self.store = host.Store(self.base)
        self.store.install(build(self.base/"zip").read_bytes())
        self.store.enable()
        self.p = dict(id=uid(),root=str(self.root),label="offline",layout="artist",template="",
                      admin=True,library="1",library_name="Synthetic",kind="password",user="qa",
                      url="http://localhost:1",verified=uid(),lyrics=True,cover=True)
        self.key=self.p["id"]
        files.marker(self.p).write_text(self.p["verified"],encoding="ascii")
        nd_engine.write_connection(self.store,self.p,"synthetic")
        self.store.set_route(self.key)
        self.d=nd_engine.Destination(self.store,self.key,self.stop,Path("unused"))
        self.addCleanup(self.d.db.close)
        self.d.api=Mock()
        self.d.api.scan.return_value="waiting"
        self.d.api.confirm.return_value=(None,"pending")

    def ready(self, n):
        local=self.base/f"file{n}.flac"
        local.write_bytes(os.urandom(150))
        item=dict(source=str(local),sha=core.file_hash(local),meta=dict(size=150,title=str(n)),
                  relative=f"Album/{n}.flac",sides=[],inside=False,local=str(self.base))
        with self.d.db:
            self.d.insert(item)
        return item

    def test_completed_flac_accepts_new_sidecars_without_recopy(self):
        engine = nd_engine.Engine(self.store, Path("unused"), self.stop)
        self.addCleanup(engine.close)
        self.d.profile["layout"] = "relative"
        self.d.api.confirm.return_value = ("song", "")
        source = self.base / "曲目.flac"
        source.write_bytes(b"synthetic audio")
        target = self.root / source.name
        tags = dict(title="曲目", artist="", album_artist="")
        self.enterContext(patch("nd_files.metadata", return_value=(tags, dict(size=source.stat().st_size))))
        self.enterContext(patch("nd_files.verify_audio"))

        def enqueue():
            preview = engine.prepare(self.d, [str(source)], str(self.base))
            self.assertFalse(preview["skipped"])
            return engine.enqueue(self.d, preview["token"])["added"]

        def complete(count):
            self.assertTrue(self.d.step())
            self.d.scan_after = 0
            self.assertTrue(self.d.step())
            self.d.retry("")
            self.assertTrue(self.d.step())
            self.assertEqual(self.d.summary()["counts"], {"done": count})

        self.assertEqual(enqueue(), 1)
        complete(1)
        self.assertEqual(enqueue(), 0)
        with patch("nd_files._stream", wraps=files._stream) as stream:
            for count, name in enumerate(("曲目.lrc", "曲目.txt", "cover.jpg", "曲目.png"), 2):
                with self.subTest(name=name):
                    stream.reset_mock()
                    (self.base / name).write_bytes(b"new")
                    self.assertEqual(enqueue(), 1)
                    complete(count)
                    self.assertEqual((self.root / name).read_bytes(), b"new")
                    self.assertEqual([c.args[0] for c in stream.call_args_list], [self.base / name])
                    self.assertEqual(enqueue(), 0)
            source.with_suffix(".lrc").write_bytes(b"changed")
            self.assertEqual(enqueue(), 1)
            complete(6)
            self.assertEqual(target.with_suffix(".lrc").read_bytes(), b"new")
            self.assertEqual(target.read_bytes(), source.read_bytes())

            # Automatic archive notifications do not have a sidecar plan until _copy.
            emit = self.store.on_archive(self.base)
            record = dict(path=str(source), sha256=core.file_hash(source))
            source.with_suffix(".ttml").write_bytes(b"timed")
            emit([record])
            self.d.consume()
            complete(7)
            self.assertEqual(target.with_suffix(".ttml").read_bytes(), b"timed")
            emit([record])
            self.d.consume()
            stream.reset_mock()
            self.assertTrue(self.d.step())
            stream.assert_not_called()
            self.assertEqual(self.d.summary()["counts"], {"done": 7})

    def test_only_one_album_scan_and_pending_never_recopies(self):
        batch=[self.ready(n) for n in range(10)]
        with patch("nd_files.verify_audio"),patch("nd_engine.deliver",wraps=files.deliver) as send:
            for _ in batch:
                self.assertTrue(self.d.step())
            self.d.scan_after=0
            self.assertTrue(self.d.step())
            self.d.api.scan.assert_called_once_with(self.d.profile,{"Album"})
            self.d.retry("")
            for _ in batch:
                self.assertTrue(self.d.step())
            self.assertEqual(self.d.summary()["counts"],{"pending":10})
            self.d.retry("")
            self.d.api.confirm.return_value=("song","")
            for _ in batch:
                self.assertTrue(self.d.step())
            self.assertEqual(send.call_count,10)
            self.assertEqual(self.d.summary()["counts"],{"done":10})
            self.d.api.scan.assert_called_once()

    def test_missing_verify_target_is_never_reuploaded(self):
        item=self.ready(1)
        with patch("nd_files.verify_audio"):
            self.d.step()
        (self.root/item["relative"]).unlink()
        self.d.scan_after=0
        self.d.step()
        self.d.retry("")
        with patch("nd_engine.deliver",side_effect=AssertionError("repeated delivery")) as send:
            self.d.step()
            self.d.retry("")
            self.d.step()
            self.assertEqual(self.d.rows()[0]["result"],"conflict")
            send.assert_not_called()

    def test_auth_error_blocks_all_automatic_retries_and_survives_reopen(self):
        self.ready(1)
        self.ready(2)
        self.d.api.ensure_folder.side_effect=nd_api.Access("认证失败")
        self.d.step()
        self.assertTrue(self.d.blocked)
        for _ in range(10):
            self.assertFalse(self.d.step())
        self.d.api.ensure_folder.assert_called_once()
        self.d.db.close()
        again=nd_engine.Destination(self.store,self.key,self.stop,Path("unused"))
        self.addCleanup(again.db.close)
        self.assertTrue(again.blocked)
        self.assertFalse(again.step())
        self.assertEqual(again.summary()["counts"],{"waiting":2})
        self.assertFalse(list(self.root.rglob("*.flac")))

    def test_replay_after_commit_and_route_tampering(self):
        self.d.pause(True)
        emit=self.store.on_archive(self.base)
        self.assertIn("没有 FLAC",emit([dict(path="song.m4a",sha256="f"*64)]))
        emit([dict(path="song.flac",sha256="e"*64)])
        event=next(self.d.box.glob("*.json"))
        original=event.read_bytes()
        self.d.consume()
        for _ in range(2):
            event.write_bytes(original)
            self.d.consume()
        self.assertFalse(self.d.step())
        self.assertEqual(self.d.summary()["counts"],{"waiting":1})
        self.assertEqual(self.d.db.execute("SELECT count(*) FROM events").fetchone()[0],1)
        self.store.auto.write_text(json.dumps(dict(profile=self.key)))
        self.assertIsNone(self.store.on_archive(self.base))
        self.assertEqual(self.store.route(),"")

    def test_skip_is_preserved_except_on_explicit_single_retry(self):
        self.ready(1)
        job=self.d.rows()[0]["id"]
        self.d.skip(job)
        self.assertEqual(self.d.retry(""),0)
        self.assertFalse(self.d.step())
        self.assertEqual(self.d.retry(job),1)
        self.assertEqual(self.d.rows()[0]["result"],"waiting")

    def test_permission_denial_does_not_leak_path_or_retry(self):
        self.ready(1)
        with patch("nd_engine.deliver",side_effect=PermissionError(errno.EACCES,"private")) as deliver:
            self.d.step()
            self.assertFalse(self.d.step())
            self.assertNotIn("private",str(self.d.rows()))
            self.assertEqual(self.d.rows()[0]["result"], "error")
            deliver.assert_called_once()
            self.assertEqual(self.d.retry(""),1)

    def test_restart_removes_only_extension_preview_after_abrupt_exit(self):
        old = self.d.home/("preview-"+uid()+".wav")
        unrelated = self.d.home/"preview-original.wav"
        old.write_bytes(b"generated")
        unrelated.write_bytes(b"keep")
        engine=nd_engine.Engine(self.store,Path("unused"),self.stop)
        self.addCleanup(engine.close)
        self.assertFalse(old.exists())
        self.assertEqual(unrelated.read_bytes(), b"keep")

    def test_bad_envelope_does_not_route_or_destroy_music(self):
        self.ready(1)
        self.ready(2)
        first,second=self.d.db.execute("SELECT payload FROM jobs ORDER BY rowid").fetchall()
        self.assertNotEqual(first[0],second[0])
        with self.d.db:
            self.d.db.execute("UPDATE jobs SET payload=? WHERE rowid=1",(second[0],))
        self.d.step()
        self.assertFalse(list(self.root.rglob("*.flac")))
        self.d.api.ensure_folder.assert_not_called()

    def test_route_switched_after_preview_cannot_steal_jobs(self):
        engine=nd_engine.Engine(self.store,Path("unused"),self.stop)
        self.addCleanup(engine.close)
        token=uid()
        engine.preview=(token,uid(),float("inf"),[self.ready(1)])
        with self.assertRaises(nd_api.Access):
            engine.enqueue(self.d, token)
        self.assertIsNone(engine.preview)

    def test_probe_repeats_only_the_accepted_target_when_initial_scan_misses_it(self):
        for accepted in (True, False):
            with self.subTest(accepted=accepted):
                profile = dict(self.p, id=uid(), verified="")
                api = Mock()
                api.scan.return_value = nd_api.SCAN_REQUESTED if accepted else "普通账号，等待服务器自动扫描"
                seen = []
                def lookup(*args):
                    seen.append(api.scan.call_count)
                    return ("hit" if api.scan.call_count == 2 else None, "")
                api.confirm.side_effect = lookup
                now = [0]
                def tick(seconds):
                    now[0] += seconds
                    return False
                def encode(args, **kwargs):
                    Path(args[-1]).write_bytes(b"sample")
                with patch("nd_files.subprocess.run", side_effect=encode), patch("nd_files.metadata",return_value=({},{})), \
                     patch.object(files, "time") as clock, patch.object(self.stop, "wait", side_effect=tick):
                    clock.monotonic.side_effect = lambda: now[0]
                    if accepted:
                        token = files.probe(profile, api, sys.executable, self.stop, timeout=14)
                        self.assertEqual(files.marker(profile).read_text(), token)
                        self.assertEqual(seen[-1], 2)
                    else:
                        with self.assertRaises(nd_api.Access):
                            files.probe(profile, api, sys.executable, self.stop, timeout=14)
                        self.assertFalse(files.marker(profile).exists())
                        self.assertEqual(set(seen), {1})
                # The last call always reports removal of the temporary sample.
                self.assertEqual(api.scan.call_count, 3 if accepted else 2)
                scopes = [args.args[1] for args in api.scan.call_args_list]
                self.assertTrue(all(scope == scopes[0] for scope in scopes))
                self.assertEqual(len(scopes[0]),1)
                self.assertTrue(scopes[0][0].startswith("MWCheck"))
                self.assertFalse(list(self.root.glob("MWCheck*")))

    def test_probe_wrong_library_cleans_only_created_song(self):
        # Stub only encoding/metadata. Real temporary publication and cleanup.
        keep=self.root/"existing.flac"
        keep.write_bytes(b"existing")
        p=dict(self.p,id=uid(),verified="")
        def create(args,**kw):
            Path(args[-1]).write_bytes(b"sample")
        with patch("nd_files.subprocess.run",side_effect=create), patch("nd_files.metadata",return_value=({},{})):
            with self.assertRaises(nd_api.Access):
                files.probe(p,self.d.api,Path(sys.executable),self.stop,timeout=0)
        self.assertFalse(list(self.root.glob("MWCheck*")))
        self.assertFalse(files.marker(p).exists())
        self.assertEqual(keep.read_bytes(),b"existing")


if __name__=="__main__":
    unittest.main(verbosity=2)
