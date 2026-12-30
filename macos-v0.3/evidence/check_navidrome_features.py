"""Synthetic, loopback-only optional component regression tests."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("src", "extensions/navidrome", "evidence")]
import extension_host as host
from nd_engine import Engine, write_connection
from nd_api import Api
import nd_files
from navidrome_server import Server


def synth(ffmpeg, target, title="MWTest", freq=777):
    target.parent.mkdir(exist_ok=True, parents=True)
    subprocess.run(
        [
            str(ffmpeg),
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration=2",
            "-metadata",
            "title=" + title,
            "-metadata",
            "artist=MusicWorkbench",
            "-metadata",
            "album=MWAlbum",
            "-c:a",
            "flac",
            target,
        ],
        timeout=15,
        capture_output=True,
        check=True,
    )


def check_sync(e, key, tmp, server, song, ffmpeg, remote=None):
    from nd_api import Access
    from nd_files import Conflict
    from mutagen.flac import FLAC, Picture
    from nd_sync import pcm

    local = tmp / "本地 & 源"
    local.mkdir()

    def sync(action, **kw):
        return e.handle("sync", dict(profile=key, action=action, **kw))

    def apply(pre, mode, kind=""):
        indices = [r["index"] for r in pre["rows"] if r["kind"] == kind]
        return sync("apply", token=pre["token"], mode=mode, indices=indices)

    def plan():
        return sync("preview", full=True)

    if not remote:
        try:
            sync("bind", local=str(song.parent))
        except Access:
            pass
        else:
            raise AssertionError("Nested roots")
    source = local / "歌手" / "示例.flac"
    synth(ffmpeg, source, "Demo")
    for i in range(13):
        source.with_name(f"示例.{i}.lrc").write_text("lyrics " + str(i), "utf8")
    cfg = sync("bind", local=str(local), remote=remote)
    assert cfg["bound"]
    try:
        e.handle("remove", {"profile": key})
    except Access:
        pass
    else:
        raise AssertionError("Active binding discarded")
    initial = plan()
    dest = server.music / source.relative_to(local)
    assert not dest.exists() and initial["safe"] >= 15
    apply(initial, "safe")
    assert source.read_bytes() == dest.read_bytes()
    assert (local / song.relative_to(server.music)).read_bytes() == song.read_bytes()
    assert plan()["total"] == 0
    print("PASS preview, bidirectional verified copies and companions")
    # FLAC STREAMINFO may omit MD5. PCM and sample parameters still must
    # match exactly. A missing digest must never make a different recording OK.
    with source.open("r+b") as handle:
        assert handle.read(4) == b"fLaC" and (handle.read(1)[0] & 127) == 0
        handle.seek(26)
        handle.write(bytes(16))
    old = pcm(dest, ffmpeg)
    assert pcm(source, ffmpeg)[4] == 0
    src = FLAC(source)
    src["genre"] = ["Example", "Test"]
    src["lyrics-zh"] = ["多语言示例"]
    src.save()
    x = FLAC(dest)
    x["COMMENT"] = ["保留"]
    x["OTHER-PRIVATE"] = ["extra", "fields"]
    for i in (3, 4):
        picture = Picture()
        picture.mime = "image/png"
        picture.type = i
        picture.data = bytes([i]) * 128
        x.add_picture(picture)
    x.save()
    before = dest.read_bytes()
    both = plan()
    assert any(r["kind"] == "conflict" for r in both["rows"])
    apply(both, "fill_server", "conflict")
    x = FLAC(dest)
    assert x["lyrics-zh"] == ["多语言示例"] and x["OTHER-PRIVATE"] == ["extra", "fields"]
    assert len(x.pictures) == 2 and x["genre"] == ["Example", "Test"] and x["comment"] == ["保留"]
    assert pcm(dest, ffmpeg) == old
    recovered = sync("trash")["rows"][0]["id"]
    try:
        sync("unbind")
    except Access:
        pass
    else:
        raise AssertionError("Lost recovery records")
    try:
        sync("restore", receipt=recovered)
    except Conflict:
        pass
    else:
        raise AssertionError("Restore overwrite")
    sync("restore", receipt=recovered, alternate=True)
    assert next(dest.parent.glob("*恢复*.flac")).read_bytes() == before
    print("PASS non-destructive merge, PCM, unknown tags, language, multiple covers and alternate restore")
    stale = plan()
    x = FLAC(dest)
    x["artist"] = ["Event"]
    x.save()
    try:
        apply(stale, "push", "conflict")
    except Conflict:
        pass
    else:
        raise AssertionError("stale preview")
    assert FLAC(dest)["artist"] == ["Event"]
    lyric = source.with_name("示例.1.lrc")
    copy = dest.with_name(lyric.name)
    renamed = lyric.with_name("示例.renamed.lrc")
    lyric.rename(renamed)
    apply(plan(), "rename", "rename_local")
    assert not copy.exists()
    assert (dest.parent / renamed.name).read_bytes() == renamed.read_bytes()
    old_bytes = renamed.read_bytes()
    renamed.unlink()
    apply(plan(), "trash", "missing_local")
    assert not (dest.parent / renamed.name).exists()
    sync("restore", receipt=sync("trash")["rows"][0]["id"])
    assert (dest.parent / renamed.name).read_bytes() == old_bytes
    renamed.write_bytes(old_bytes)
    print("PASS stale-plan refusal, unique rename, recycle and SHA-verified restore")
    addition = source.with_name("新文件.lrc")
    addition.write_bytes(b"new")
    safe_before_drop = plan()
    # The alternate copy restored above is also a new file, on the server.
    additions = {(r["kind"], r["path"]) for r in safe_before_drop["rows"] if r["kind"].startswith("new_")}
    assert not safe_before_drop["blocked"]
    assert ("new_local", addition.relative_to(local).as_posix()) in additions
    assert ("new_server", next(dest.parent.glob("*恢复*.flac")).relative_to(server.music).as_posix()) in additions
    hold = tmp / "offline"
    hold.mkdir()
    for f in local.rglob("*.lrc"):
        if f != addition:
            f.rename(hold / f.name)
    try:
        apply(safe_before_drop, "safe")
    except Access as exc:
        assert "消失" in str(exc)
    else:
        raise AssertionError("unsafe changes after comparison were missed")
    assert not (dest.parent / addition.name).exists() and not list(local.rglob("*恢复*.flac"))
    print("PASS mass disappearance after preview paused a previously safe addition")
    paused = plan()
    assert paused["blocked"]
    try:
        apply(paused, "safe")
    except Access:
        pass
    else:
        raise AssertionError("missing volume not blocked")
    for f in hold.iterdir():
        f.rename(source.parent / f.name)
    token = local / (".mw-sync-" + key + ".id")
    token.rename(hold / token.name)
    try:
        plan()
    except (OSError, Access):
        pass
    else:
        raise AssertionError("Missing marker")
    (hold / token.name).rename(token)
    assert not sync("unbind")["bound"]
    print("PASS mass disappearance breaker and disconnected root rejection")


def test_suite(server, tmp, ffmpeg, ssh=False):
    api = Api(server.url, server.user, server.password)
    info = api.inspect()
    assert info["admin"]
    lib = info["folders"][0]
    key = uuid.uuid4().hex
    store = host.Store(tmp)
    store.prepare(True)
    store.profile_dir(key, True)
    ffmpeg = ffmpeg.resolve(strict=True)
    stop = threading.Event()
    p = dict(
        id=key,
        label="Loopback",
        url=api.url,
        user=info["user"],
        kind="password",
        library=lib["id"],
        library_name=lib["name"],
        root=str(server.music),
        version=info["version"],
        layout="relative",
        template="",
        lyrics=True,
        cover=True,
        stream=True,
        admin=True,
        verified="",
    )
    if ssh:
        p["root"] = ""
    else:
        p["verified"] = nd_files.probe(p, api, ffmpeg, stop)
    write_connection(store, p, server.password)
    e = Engine(store, ffmpeg, stop)

    def m(action, **kw):
        return e.handle("manage", dict(profile=key, action=action, **kw))

    try:
        song = server.music / "Sample" / "合成测试.flac"
        synth(ffmpeg, song)
        api.scan(p, ["Sample"])
        for _ in range(40):
            found = m("find", query="MWTest")["songs"]
            if found:
                break
            if _ == 12:
                api.scan(p, ["Sample"])
            time.sleep(0.5)
        assert len(found) == 1, "scan"
        sid = found[0]["id"]
        assert len(api.request("stream", audio=True, id=sid)) > 2000
        m("star", song=sid)
        assert m("stars")["songs"][0]["id"] == sid
        m("rate", song=sid, rating=4)
        assert m("find", query="MWTest")["songs"][0]["rating"] == 4
        print("PASS verified library, scoped search, stream, favorite and rating")
        listing = m("create", name="我的测试歌单")
        playlist = next(x["id"] for x in listing if x["name"] == "我的测试歌单" and x["writable"])
        m("append", playlist=playlist, song=sid)
        view = m("list", playlist=playlist)
        assert view["songs"][0]["id"] == sid
        m("rename", playlist=playlist, revision=view["revision"], name="改名")
        try:
            m("delete", playlist=playlist, revision=view["revision"])
        except nd_files.Access:
            pass
        else:
            raise AssertionError("Stale revision accepted")
        assert m("stats")["songs"] >= 1
        m("scan")
        assert m("status")["version"]
        print("PASS owner playlist, revision, paged statistics and scan")
        view = m("list", playlist=playlist)
        m("drop", playlist=playlist, revision=view["revision"], song=sid, index=0)
        view = m("list", playlist=playlist)
        assert not view["songs"]
        assert not m("delete", playlist=playlist, revision=view["revision"])
        m("find", query="MWTest")
        m("unstar", song=sid)
        assert not m("stars")["songs"]
        print("PASS remove from playlist, delete empty playlist, remove favorite")
        if ssh:
            from navidrome_sftp_fixture import ssh_fixture

            with ssh_fixture(tmp, server.music) as remote:
                check_sync(e, key, tmp, server, song, ffmpeg, remote)
        else:
            check_sync(e, key, tmp, server, song, ffmpeg)
    finally:
        e.close()


if __name__ == "__main__":
    assert __debug__ and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted" and sys.platform == "darwin"
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path)
    parser.add_argument("ffmpeg", type=Path)
    parser.add_argument("--ssh", action="store_true")
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as base:
        tmp = Path(base).resolve()
        instance = Server(opts.exe, tmp / "loopback")
        instance.env["ND_ENABLESTARRATING"] = "true"
        with instance:
            test_suite(instance, tmp, opts.ffmpeg, opts.ssh)
