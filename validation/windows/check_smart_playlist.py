"""Offline Windows end-to-end. Real loopback Navidrome, encrypted cache, simulated provider responses."""

import argparse
import io
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from navidrome_server import Server
from verify_navidrome import Client, digest, encode, eventually, guest_account

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / p) for p in ("src", "extensions/navidrome")]


def scenario(server, app, package):
    from mutagen.flac import FLAC
    from nd_engine import Engine

    from extension_host import Store

    ffmpeg = app / "tools/amdl/wsl1/deps-win/ffmpeg.exe"
    songs = ["晚归", "晴空", "雨滴", "晚归 (Live)", "短歌", "晚归", "未收录"]
    for index, title in enumerate(songs):
        file = encode(
            ffmpeg,
            server.music / f"{index}.flac",
            title,
            index + 1,
            f"合成专辑{index}",
            400 + index * 30,
        )
        track = FLAC(file)
        track["genre"] = "Rock" if index == 4 else "Pop"
        track["artist"] = f"合成艺人{index}"
        track.save()
    originals = {path: digest(path) for path in server.music.glob("*.flac")}
    assert len(originals) == len(songs)
    store = Store(app)
    store.install(package.read_bytes())
    store.enable()
    dummy = secrets.token_hex(20)
    with server:
        guest = guest_account(server)
        client = Client(store, app / "MusicWorkbench.exe")
        try:
            key = client.connect(server, "歌曲测试", "", guest=guest)
            other = client.connect(server, "隔离对照", "")

            def call(action, **kwargs):
                return client.call("mix", profile=key, action=action, **kwargs)

            eventually(lambda: call("scan")["total"] == len(songs))
            assert not call("info")["configured"]
            cfg = call(
                "configure",
                provider="deepseek",
                model="deepseek-flash",
                base="https://api.deepseek.com",
                secret=dummy,
                web=True,
                daily=30,
            )
            assert cfg["configured"] and cfg["web"] and "secret" not in cfg
            assert not client.call("mix", profile=other, action="info")["configured"]
            assert call("page", query="摇滚")["matches"] == 1
            local = call("preview", text="+流行 -现场", seeds=[], count=20, per_artist=1)
            assert len(local["songs"]) == 5 and "Live" not in str(local["songs"])
            client.close()

            # Mock only the outbound AI transport. Server requests, vault and storage remain real.
            engine = Engine(store, ffmpeg, threading.Event())
            queries = []

            def ai(req, timeout):
                assert req.headers["Authorization"] == "Bearer " + dummy
                assert all(
                    x not in req.data
                    for x in (
                        guest.encode(),
                        server.password.encode(),
                        server.url.encode(),
                        str(server.music).encode(),
                        dummy.encode(),
                        key.encode(),
                    )
                )
                payload = json.loads(req.data)
                queries.append(req.full_url)
                if req.full_url == "https://api.deepseek.com/v1/tools/search":
                    assert payload["need_content"] is False and '"合成艺人' in payload["query"]
                    results = (
                        []
                        if "未收录" in payload["query"]
                        else [
                            {
                                "url": "https://example.org/recording",
                                "title": "录音资料",
                                "snippet": payload["query"] + " 女声",
                            }
                        ]
                    )
                    return io.BytesIO(json.dumps({"results": results}).encode())
                assert req.full_url == "https://api.deepseek.com/chat/completions"
                assert payload["model"] == "deepseek-flash" and "tools" not in payload
                item = json.loads(payload["messages"][0]["content"].split("输入数据\n")[-1])
                if isinstance(item, str):
                    assert item == "夜间开车想听三首日语女声，不要现场"
                    answer = {
                        "require": ["日语", "女声"],
                        "prefer": ["驾驶", "夜晚"],
                        "exclude": ["现场"],
                        "count": 3,
                        "per_artist": 1,
                    }
                else:
                    recording = item["recording"]
                    assert set(recording) <= {"title", "artist", "album", "year", "duration"}
                    assert "sources" not in item and len(item["evidence"]) == 1
                    # Recording 5 deliberately differs from the requested artist despite the same title.
                    answer = {
                        "match": True,
                        "artist": recording["artist"]
                        if recording["artist"] != "合成艺人5"
                        else "其他艺人",
                        "title": recording["title"],
                        "source_ids": [1],
                        "language": ["日语"],
                        "voice": ["女声"],
                        "scene": ["夜晚", "驾驶"],
                    }
                response = {"choices": [{"message": {"content": json.dumps(answer)}}]}
                return io.BytesIO(json.dumps(response).encode())

            def direct(action, **kwargs):
                return engine.handle("mix", {"action": action, "profile": key, **kwargs})

            try:
                with patch("nd_ai.build_opener") as opener:
                    opener.return_value.open.side_effect = ai
                    rows = direct("scan")["songs"]
                    pending = direct(
                        "prepare", ids=[s["id"] for s in rows if s["title"] != "短歌"], limit=10
                    )
                    assert not queries and pending["requests"] == 12
                    result = direct("enrich", token=pending["token"])
                    assert (result["added"], result["skipped"], result["error"]) == (4, 2, ""), result
                    assert len(queries) == 11
                    out = direct(
                        "preview",
                        seeds=[],
                        text="夜间开车想听三首日语女声，不要现场",
                        use_ai=True,
                        count=12,
                        per_artist=3,
                    )
                    assert len(out["songs"]) == 3
                    assert {s["artist"] for s in out["songs"]} == {"合成艺人0", "合成艺人1", "合成艺人2"}
                    assert len(queries) == 12 and out["config"]["remaining"] == 18
                    assert (
                        not engine.destinations[key]
                        .api.request("getPlaylists")["playlists"]
                        .get("playlist")
                    )
            finally:
                engine.close()
            client.start()
            assert call("info")["remaining"] == 18
            assert call("scan")["cached"] == 4
            assert client.call("mix", profile=other, action="scan")["cached"] == 0
            assert call("page", fail=True)
            assert call("scan")["cached"] == 4
            data = call("preview", seeds=[], text="+日语 +女声 -现场 夜晚 驾驶", count=3, per_artist=1)
            assert data["songs"] == out["songs"] and data["config"]["remaining"] == 18
            ids = [s["id"] for s in data["songs"]][1:]
            assert call("detail", song=ids[0])["ai"]["sources"] == ["https://example.org/recording"]
            name = "回环 · 夜行"
            assert call("save", token=data["token"], name=name, ids=ids) == {"name": name, "count": 2}
            duplicate = call("preview", seeds=[], text="+女声 -现场", count=3, per_artist=1)
            assert "同名" in call("save", token=duplicate["token"], name=name, ids=ids, fail=True)
            listing = client.call("manage", profile=key, action="lists")
            assert len(listing) == 1 and listing[0]["owner"] == "guest"
            saved = client.call("manage", profile=key, action="list", playlist=listing[0]["id"])
            assert [s["id"] for s in saved["songs"]] == ids
            assert all(digest(path) == sha for path, sha in originals.items())
            for priv in (guest, dummy, server.password):
                assert priv not in "".join(client.replies)
                assert all(
                    priv.encode() not in f.read_bytes()
                    for f in store.state.rglob("*")
                    if f.is_file() and f.name != "worker.lock"
                )
            assert not call("forget")["configured"]
            call("clear")
            assert not call("scan")["cached"]
            return {
                "server": server.api("ping").get("serverVersion"),
                "synthetic_songs": len(songs),
                "unmodified_audio": len(originals),
                "mock_ai_calls": len(queries),
                "external_calls": 0,
                "encrypted_cache_reused": 4,
                "identity_or_source_skipped": 2,
                "preview_count": 3,
                "saved_and_verified": 2,
                "duplicate_denied": True,
                "other_profile_isolated": True,
                "key_removed": True,
                "cache_cleared": True,
            }
        finally:
            client.close()


def main():
    parser = argparse.ArgumentParser()
    for key in ("server", "app", "package", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    if os.name != "nt" or not __debug__:
        parser.error("Windows and assertions required.")
    if any(
        (args.app / item).exists() for item in ("settings.json", "Music", "data", "logs", "diagnostics")
    ):
        parser.error("A pristine build is required.")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        folder = Path(temp)
        app = folder / "智能歌单 & [隔离]"
        shutil.copytree(args.app, app)
        os.environ.update(
            TEMP=temp,
            TMP=temp,
            TMPDIR=temp,
            MUSIC_WORKBENCH_ROOT=str(app),
            MUSIC_WORKBENCH_CRED_DIR=str(folder / "isolated"),
        )
        result = scenario(Server(args.server, folder / "loopback"), app, args.package.resolve())
        time.sleep(0.5)
    (out / "mix.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(result)


if __name__ == "__main__":
    main()
