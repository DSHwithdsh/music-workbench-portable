"""Offline contracts for the opt-in playlist component. No real server, AI or key."""

import io
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("src", "extensions/navidrome")]
import nd_ai
import nd_engine
import nd_mix
import nd_worker
from nd_api import Access

import extension_host

FAKE = "test-only-key-not-a-token"
TRACK = {"title": "合成甲", "artist": "虚构艺人", "album": "合成音轨"}
ANSWER = {
    "match": True,
    "title": TRACK["title"],
    "artist": TRACK["artist"],
    "genre": ["J-Pop"],
    "mood": ["舒缓"],
    "voice": ["女声"],
    "language": ["日语"],
    "scene": ["夜晚", "驾驶"],
}
URL = "https://example.org/track"
HIT = {"url": URL, "title": "虚构艺人 合成甲", "snippet": "合成甲是日系流行女声歌曲。"}


def chat(result):
    return {"choices": [{"message": {"content": json.dumps(result, ensure_ascii=False)}}]}


def search():
    return {"results": [HIT, HIT, dict(HIT, url="file:///bad"), dict(HIT, url="http://invalid")]}


def make_cfg(**overrides):
    cfg = {
        "provider": "deepseek",
        "base": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "secret": FAKE,
        "web": False,
        "daily": 30,
    }
    return nd_ai.settings(**dict(cfg, **overrides))


def song(sid="x", genre="Pop", **delta):
    return dict(
        dict(
            TRACK,
            id=sid,
            genre=genre,
            musicFolderId="1",
            size=101,
            duration=180,
            year=2026,
            path="D:/do-not-send",
            playCount=654,
            coverArt="PRIVATE",
            userRating=4,
        ),
        **delta,
    )


class Server:
    def __init__(self):
        self.songs = [
            song(),
            song("y", title="雨天"),
            song("z", title="山林", artist="合成乙"),
            song("l", title="现场 (Live)"),
            song("k", "Rock", title="摇滚"),
            song("t", "", title="无风格"),
        ]
        self.lists = []
        self.visible = True
        self.repeat = False
        self.corrupt = False
        self.requests = []

    def ensure_folder(self, profile):
        if not self.visible:
            raise Access("曲库已失效")

    def request(self, method, **kw):
        self.requests.append((method, kw))
        if method == "search3":
            assert kw["musicFolderId"] == "1"
            offset = 0 if self.repeat else kw["songOffset"]
            return {"searchResult3": {"song": self.songs[offset : offset + min(200, kw["songCount"])]}}
        if method == "getPlaylists":
            return {"playlists": {"playlist": self.lists}}
        if method == "createPlaylist":
            assert set(kw) == {"name", "songId"}
            created = {
                "id": str(len(self.lists)),
                "name": kw["name"],
                "owner": "guest",
                "entry": [{"id": key} for key in kw["songId"]],
            }
            self.lists.append(created)
            return {"playlist": created}
        if method == "getPlaylist":
            return {"playlist": {} if self.corrupt else self.lists[int(kw["id"])]}
        raise AssertionError("Unexpected server method: " + method)


class CancelDuringQueue(unittest.TestCase):
    def test_stop_before_worker_dispatch_prevents_outbound_call_and_next_action_is_usable(self):
        queued, finish = threading.Event(), threading.Event()
        inbox = [
            {"op": "mix", "id": "first", "args": {}},
            {"op": "cancel_action"},
            {"op": "mix", "id": "second", "args": {}},
        ]

        class Pipe:
            def readline(self, _):
                if inbox:
                    return json.dumps(inbox.pop(0)).encode()
                queued.set()
                finish.wait(5)
                return b""

        class Engine:
            def __init__(self, store, ffmpeg, stop):
                self.stop = stop
                self.mix = nd_mix.Mix(self)

            def status(self):
                return {}

            def close(self):
                finish.set()

            def handle(self, op, args):
                self.mix.check()
                return "sent"

            def step(self):
                self.stop.set()
                return False

        output = io.BytesIO()
        store = SimpleNamespace(active=lambda: queued.wait(3))
        with patch("nd_worker.Engine", Engine):
            nd_worker.run(Pipe(), output, {"id": "id"}, store, None, 8192)
        _, first, second = map(json.loads, output.getvalue().splitlines())
        self.assertIn("已取消", first["error"])
        self.assertEqual(second["value"], "sent")


class Providers(unittest.TestCase):
    def test_fixed_service_and_credentials(self):
        for change in (
            {"base": "https://evil.example/v1"},
            {"base": "http://api.deepseek.com"},
            {"provider": "minimax", "base": "https://example.com"},
            {"provider": "chat", "base": "https://me:key@test.invalid"},
            {"provider": "chat", "base": "https://example.com/?token=x"},
            {"provider": "chat", "base": "https://example.com/../"},
            {"provider": "gemini", "base": "", "web": True},
            {"model": "not-a-valid-model"},
            {"secret": "key\nabc"},
            {"daily": True},
            {"daily": 501},
            {"web": 1},
        ):
            with self.subTest(change=change), self.assertRaises(Access):
                make_cfg(**change)
        self.assertEqual(make_cfg(model="deepseek-v4-pro")["model"], "deepseek-v4-pro")
        self.assertEqual(
            make_cfg(provider="chat", base="https://provider.example/v1/")["base"],
            "https://provider.example/v1",
        )

    def test_no_redirect_raw_http_errors_or_unbounded_body(self):
        with self.assertRaises(Access):
            nd_ai.NoRedirect().redirect_request(None, None, 302, "", {}, "https://bad.example")
        for detail in (
            HTTPError("https://example.org", 401, FAKE, {}, io.BytesIO(FAKE.encode())),
            OSError(FAKE),
            io.BytesIO(b"f" * (nd_ai.MAX_REPLY + 1)),
            io.BytesIO(json.dumps({"error": FAKE}).encode()),
        ):
            with patch("nd_ai.build_opener") as opener, self.assertRaises(Access) as err:
                opener.return_value.open.side_effect = [detail]
                nd_ai.analyze(make_cfg(), track=TRACK)
            self.assertNotIn(FAKE, str(err.exception))
            self.assertEqual(opener.return_value.open.call_count, 1)

    def test_deepseek_no_search_unless_opted_in(self):
        for model in ("deepseek-flash", "deepseek-v4-pro"):
            with patch("nd_ai.build_opener") as build:
                build.return_value.open.return_value = io.BytesIO(json.dumps(chat(ANSWER)).encode())
                out = nd_ai.analyze(make_cfg(model=model), track=TRACK)
                self.assertEqual(out["sources"], [])
                req = build.return_value.open.call_args.args[0]
                self.assertEqual(req.full_url, "https://api.deepseek.com/chat/completions")
                self.assertEqual(req.headers["Authorization"], "Bearer " + FAKE)
                payload = json.loads(req.data)
                self.assertNotIn("tools", payload)
                self.assertEqual(payload["model"], model)
                self.assertEqual(payload["response_format"]["type"], "json_object")
                self.assertNotIn(FAKE, repr(payload))
                self.assertEqual(build.return_value.open.call_count, 1)

    def test_deepseek_search_and_json_evidence(self):
        with patch(
            "nd_ai.request_json",
            side_effect=[
                search(),
                chat(dict(ANSWER, source_ids=[1, 1, 99], sources=["https://invented.example"])),
            ],
        ) as http:
            out = nd_ai.analyze(make_cfg(web=True), track=TRACK)
            self.assertEqual(out["sources"], [URL])
            search_args, model_args = [c.args for c in http.call_args_list]
            self.assertEqual(search_args[0], "https://api.deepseek.com/v1/tools/search")
            self.assertEqual(search_args[1]["Authorization"], "Bearer " + FAKE)
            self.assertFalse(search_args[2]["need_content"])
            self.assertIn("合成甲", search_args[2]["query"])
            self.assertNotIn("合成音轨", search_args[2]["query"])
            self.assertIn("合成音轨", str(model_args[2]))
            self.assertNotIn("https://", str(model_args[2]))
            self.assertNotIn("tools", model_args[2])

    def test_deepseek_never_invents_or_guesses_missing_sources(self):
        for ids in ([], ["1"], [False], [99], [-1], None):
            with patch("nd_ai.request_json", side_effect=[search(), chat(dict(ANSWER, source_ids=ids))]):
                self.assertIsNone(nd_ai.analyze(make_cfg(web=True), track=TRACK))
        with patch("nd_ai.request_json", return_value={"results": []}) as http:
            self.assertIsNone(nd_ai.analyze(make_cfg(web=True), track=TRACK))
            self.assertEqual(http.call_count, 1)

    def test_never_use_wrong_recording_or_spoofed_fields(self):
        for delta in (
            {"artist": "翻唱者"},
            {"title": "合成甲 (Live)"},
            {"match": False},
            {"match": 1},
        ):
            with patch("nd_ai.request_json", return_value=chat(dict(ANSWER, **delta))):
                self.assertIsNone(nd_ai.analyze(make_cfg(), track=TRACK))
        bad = {
            "match": True,
            "title": TRACK["title"],
            "artist": TRACK["artist"],
            "genre": ["https://bad", "a\nb", "c" * 100],
            "id": "fake",
        }
        with patch("nd_ai.request_json", return_value=chat(bad)):
            self.assertIsNone(nd_ai.analyze(make_cfg(), track=TRACK))

    def test_deepseek_intent_avoids_search_and_rejects_invalid_rules(self):
        wanted = {
            "prefer": ["夜晚"],
            "require": ["日语"],
            "exclude": ["现场"],
            "count": 30,
            "per_artist": 2,
        }
        with patch("nd_ai.request_json", return_value=chat(dict(wanted, songId=["fake"]))) as http:
            self.assertEqual(nd_ai.analyze(make_cfg(web=True), description="夜间日语，不要现场"), wanted)
            self.assertEqual(http.call_count, 1)
            self.assertTrue(http.call_args.args[0].endswith("/chat/completions"))
        for bad in ({}, dict(wanted, exclude="Live"), dict(wanted, require=["x" * 100]), {"prefer": []}):
            with self.assertRaises(Access), patch("nd_ai.request_json", return_value=chat(bad)):
                nd_ai.analyze(make_cfg(), description="test")

    def test_responses_needs_search_and_real_annotation(self):
        cfg = make_cfg(provider="responses", base="", model="fixture", web=True)
        message = {
            "type": "message",
            "content": [
                {
                    "type": "output_text",
                    "text": json.dumps(ANSWER),
                    "annotations": [{"type": "url_citation", "url": URL}],
                }
            ],
        }
        event = {"type": "web_search_call", "status": "completed", "action": {"type": "search"}}
        with patch("nd_ai.request_json", return_value={"output": [event, message]}) as http:
            self.assertEqual(nd_ai.analyze(cfg, track=TRACK)["sources"], [URL])
            self.assertEqual(http.call_args.args[2]["tools"], [{"type": "web_search"}])
        with patch("nd_ai.request_json", return_value={"output": [message]}), self.assertRaises(Access):
            nd_ai.analyze(cfg, track=TRACK)
        message["content"][0]["annotations"] = []
        with patch("nd_ai.request_json", return_value={"output": [event, message]}):
            self.assertIsNone(nd_ai.analyze(cfg, track=TRACK))

    def test_minimax_compatible_chat_and_gemini(self):
        for provider in ("minimax", "minimax_cn", "chat", "gemini"):
            result = chat(ANSWER)
            if provider == "gemini":
                result = {
                    "candidates": [
                        {
                            "content": {
                                "parts": [{"thought": True, "text": "{}"}, {"text": json.dumps(ANSWER)}]
                            }
                        }
                    ]
                }
            else:
                result["choices"][0]["message"].update(
                    reasoning_content="{}", content="<think>{}</think>\n" + json.dumps(ANSWER)
                )
            with patch("nd_ai.request_json", return_value=result) as http:
                cfg = make_cfg(
                    provider=provider, base="", model="MiniMax-M4" if provider == "minimax" else "demo"
                )
                self.assertEqual(nd_ai.analyze(cfg, track=TRACK)["tags"]["genre"], ["J-Pop"])
                url, headers, body = http.call_args.args
                self.assertNotIn(FAKE, url + str(body))
                self.assertIn(FAKE, str(headers))
                if provider == "minimax_cn":
                    self.assertEqual(url, "https://api.minimax.cn/v1/chat/completions")
                if provider == "minimax":
                    self.assertEqual(url, "https://api.minimax.io/v1/chat/completions")


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.server = Server()
        self.d = nd_engine.Destination.__new__(nd_engine.Destination)
        self.d.key = "a" * 32
        self.d.db = nd_engine._open_db(self.root / "queue.sqlite")
        self.addCleanup(self.d.db.close)
        self.d.profile = {
            "user": "guest",
            "library": "1",
            "url": "http://private.invalid",
            "library_name": "private-library",
        }
        self.d.api = self.server
        # A new key per case, no credentials or user Keychain item.
        import os
        self.enterContext(patch("mac_vault._key", return_value=os.urandom(32)))
        self.d.store = SimpleNamespace(vault=extension_host.ScopedVault("navidrome", self.root))
        self.engine = SimpleNamespace(
            stop=threading.Event(), cancel=threading.Event(), progress=lambda d: None
        )
        self.mix = nd_mix.Mix(self.engine)
        self.block = patch(
            "nd_ai.build_opener", side_effect=AssertionError("unexpected external request")
        )
        self.block.start()
        self.addCleanup(self.block.stop)

    def call(self, action, **args):
        return self.mix.handle(self.d, action, **args)

    def config(self, **kwargs):
        return self.call("configure", **make_cfg(**kwargs))

    def consent(self, ids=None):
        return self.call("prepare", ids=["x"] if ids is None else ids, limit=30)

    def infer(self):
        token = self.consent()["token"]
        with patch("nd_ai.request_json", return_value=chat(ANSWER)):
            return self.call("enrich", token=token)

    def preview(self, **options):
        p = {"text": "流行 -现场", "seeds": [], "count": 20, "per_artist": 2}
        return self.call("preview", **dict(p, **options))

    def test_default_no_key_local_only_and_option_to_erase(self):
        self.assertFalse(self.call("info")["configured"])
        self.call("scan")
        self.assertEqual(len(self.preview()["songs"]), 3)
        with self.assertRaises(Access):
            self.consent()
        info = self.config()
        self.assertTrue(info["configured"])
        self.assertNotIn("secret", info)
        self.assertNotIn(FAKE.encode(), (self.root / "queue.sqlite").read_bytes())
        self.assertNotIn("secret", self.consent()["config"])
        self.call("forget")
        self.assertFalse(self.call("info")["configured"])
        self.assertTrue(self.preview()["songs"])

    def test_fixed_example_never_uses_library_or_saves_key(self):
        with patch(
            "nd_ai.request_json",
            return_value=chat({"require": [], "prefer": ["摇滚"], "exclude": ["现场"]}),
        ) as http:
            info = self.call("test", **make_cfg(web=True))
        self.assertEqual(http.call_count, 1)
        self.assertEqual(self.server.requests, [])
        self.assertNotIn(TRACK["title"], str(http.call_args))
        self.assertIn("选一些摇滚歌曲", str(http.call_args))
        self.assertFalse(info["configured"])
        self.assertEqual(info["remaining"], 29)
        self.assertEqual(info["used"], 1)
        self.assertNotIn(FAKE.encode(), (self.root / "queue.sqlite").read_bytes())

    def test_cannot_reuse_secret_for_another_endpoint(self):
        cfg = make_cfg(provider="chat", base="https://test.invalid/v1")
        self.call("configure", **cfg)
        self.call("configure", **dict(cfg, secret="", model="other"))
        for args in (
            dict(cfg, secret="", base="https://other.invalid/v1"),
            dict(cfg, secret="", provider="responses"),
        ):
            with self.assertRaises(Access):
                self.call("configure", **args)
        self.assertEqual(self.call("info")["base"], cfg["base"])

    def test_music_scope_pagination_and_bounds(self):
        self.server.songs = [song(str(i), title=str(i)) for i in range(517)]
        self.server.songs.extend(
            [
                song("foreign", musicFolderId="2"),
                song("dir", isDir=True),
                song("missing", isMissing=True),
                {},
                None,
            ]
        )
        catalog = self.call("scan")
        self.assertEqual(catalog["total"], 517)
        self.assertEqual(len(catalog["songs"]), 80)
        self.assertEqual(len(self.call("page", offset=480)["songs"]), 37)
        with self.assertRaises(Access):
            self.call("detail", song="foreign")
        with self.assertRaises(Access):
            self.call("page", offset=-1)
        self.server.repeat = True
        self.assertTrue(self.call("scan")["partial"])

    def test_per_track_minimal_public_fields_and_cache(self):
        self.config()
        self.call("scan")
        approval = self.consent(["x", "x"])
        self.assertEqual(len(approval["tracks"]), 1)
        with patch("nd_ai.request_json", return_value=chat(ANSWER)) as http:
            result = self.call("enrich", token=approval["token"])
            self.assertEqual(result["added"], 1)
            text = http.call_args.args[2]["messages"][0]["content"]
            sent = json.loads(text.split("输入数据\n")[-1])
            self.assertEqual(sent, dict(TRACK, year="2026", duration="180"))
            self.assertNotIn("云端", repr(sent))
            self.assertNotIn(FAKE, text)
        with self.assertRaises(Access):
            self.call("enrich", token=approval["token"])
        self.mix = nd_mix.Mix(self.engine)
        self.assertEqual(self.call("scan")["cached"], 1)
        self.assertEqual(self.call("detail", song="x")["source"], "模型推断")
        self.assertEqual(self.call("page", query="日本語")["matches"], 1)
        with self.assertRaises(Access):
            self.consent()
        self.assertEqual(self.call("info")["remaining"], 29)
        self.server.songs[0]["size"] += 1
        self.assertEqual(self.call("scan")["cached"], 0)
        self.assertTrue(self.consent()["tracks"])
        self.assertNotIn(b"J-Pop", (self.root / "queue.sqlite").read_bytes())

    def test_cache_expiry_and_clear(self):
        self.config()
        self.call("scan")
        self.infer()
        self.assertEqual(self.call("scan")["cached"], 1)
        with self.d.db:
            self.d.db.execute("UPDATE mw_traits SET saved=0")
        self.assertEqual(self.call("scan")["cached"], 0)
        self.infer()
        self.call("clear")
        self.assertEqual(self.call("scan")["cached"], 0)
        self.assertEqual(self.call("info")["remaining"], 28)

    def test_no_upload_paths_or_unidentified_artist(self):
        self.config()
        self.server.songs = [
            song("a", artist=""),
            song("b", title="C:\\private\\track.flac"),
            song("c", album="https://secret.invalid/foo"),
            song("d", album="/Users/private"),
            song("e", artist="user@example.org"),
        ]
        self.call("scan")
        with self.assertRaises(Access):
            self.consent(["a", "b", "c", "d", "e"])

    def test_daily_limit_two_requests_and_user_can_cancel_mid_search(self):
        self.config(web=True, daily=3)
        self.call("scan")
        plan = self.consent(["x", "y"])
        self.assertEqual((len(plan["tracks"]), plan["requests"]), (1, 2))

        def stop_after_search(*args):
            self.engine.cancel.set()
            return search()

        with (
            patch("nd_ai.request_json", side_effect=stop_after_search) as http,
            self.assertRaises(InterruptedError),
        ):
            self.call("enrich", token=plan["token"])
        self.assertEqual(http.call_count, 1)
        self.engine.cancel.clear()
        self.assertEqual(self.call("info")["remaining"], 2)
        with patch("nd_ai.request_json", side_effect=[search(), chat(dict(ANSWER, source_ids=[1]))]):
            self.call("enrich", token=self.consent()["token"])
        self.assertEqual(self.call("info")["remaining"], 0)
        self.assertEqual(self.call("detail", song="x")["ai"]["sources"], [URL])
        with self.assertRaises(Access):
            self.consent(["y"])
        self.assertTrue(self.preview(text="日语")["songs"])

    def test_error_keeps_completed_rows_and_prevents_silent_retries(self):
        self.config()
        self.call("scan")
        token = self.consent(["x", "y", "z"])["token"]
        with patch("nd_ai.request_json", side_effect=[chat(ANSWER), Access("HTTP 429")]) as http:
            result = self.call("enrich", token=token)
        self.assertEqual(http.call_count, 2)
        self.assertEqual((result["added"], result["error"]), (1, "HTTP 429"))
        self.assertEqual(self.call("scan")["cached"], 1)
        self.assertEqual(self.consent(["x", "y"])["tracks"][0]["title"], "雨天")

    def test_no_old_permission_after_revocation_or_new_settings(self):
        self.config()
        self.call("scan")
        pending = self.consent()["token"]
        self.config(web=True)
        with self.assertRaises(Access):
            self.call("enrich", token=pending)
        pending = self.consent()["token"]
        self.server.visible = False
        with self.assertRaises(Access):
            self.call("enrich", token=pending)
        with self.assertRaises(Access):
            self.preview()
        self.assertEqual(self.call("info")["remaining"], 30)
        self.d.key = "b" * 32
        with self.assertRaises(Access):
            self.call("page")

    def test_description_only_no_library_inventory(self):
        self.config()
        self.call("scan")
        self.infer()
        self.config(web=True)
        rules = {
            "prefer": ["驾驶"],
            "require": ["Japanese", "女声"],
            "exclude": ["现场"],
            "count": 30,
            "per_artist": 1,
            "songId": ["x", "z", "evil"],
        }
        with patch("nd_ai.request_json", return_value=chat(rules)) as http:
            result = self.preview(text="开车听的日语女声，不要现场", use_ai=True)
        self.assertEqual((result["count"], result["per_artist"]), (30, 1))
        self.assertEqual([x["id"] for x in result["songs"]], ["x"])
        self.assertIn("驾驶", result["songs"][0]["reason"])
        self.assertEqual(http.call_count, 1)
        for private in (
            TRACK["artist"],
            "private-library",
            "云端",
            "guest",
            "http://private.invalid",
            "雨天",
        ):
            self.assertNotIn(private, str(http.call_args.args[2]))
        self.assertEqual(self.call("info")["remaining"], 28)

    def test_dedup_per_artist_seed_and_live_filters(self):
        self.server.songs.extend([song("xcopy"), song("zcopy", title="山林", artist="合成乙")])
        self.call("scan")
        selected = self.preview(per_artist=1)["songs"]
        self.assertEqual(len(selected), 2)
        self.assertEqual(len({r["artist"] for r in selected}), 2)
        selected = self.preview(per_artist=10)["songs"]
        self.assertEqual(len(selected), 3)
        self.assertFalse(any("Live" in s["title"] for s in selected))
        similar = self.preview(seeds=["x"], text="-现场")["songs"]
        self.assertNotIn("x", [s["id"] for s in similar])
        self.assertNotIn("xcopy", [s["id"] for s in similar])
        self.assertEqual([s["id"] for s in self.preview(text="+摇滚 流行")["songs"]], ["k"])
        self.assertNotIn("k", [s["id"] for s in similar])
        with self.assertRaises(Access):
            self.preview(seeds=["t"], text="")
        with self.assertRaises(Access):
            self.preview(count=0)
        self.assertEqual(self.server.lists, [])

    def test_preview_subset_save_once_and_duplicate_protection(self):
        self.call("scan")
        plan = self.preview()
        ids = [s["id"] for s in plan["songs"]]
        for changed in ([], ids[::-1], ["evil"], ids + [ids[0]]):
            with self.assertRaises(Access):
                self.call("save", token=plan["token"], ids=changed, name="临时")
        result = self.call("save", token=plan["token"], ids=ids[1:], name="清晨 Mix")
        self.assertEqual(result["count"], 2)
        self.assertEqual([x["id"] for x in self.server.lists[0]["entry"]], ids[1:])
        with self.assertRaises(Access):
            self.call("save", token=plan["token"], ids=ids, name="旧确认")
        with self.assertRaises(Access):
            self.call("save", token=self.preview()["token"], ids=ids, name="清晨  ＭＩＸ")
        self.assertEqual(len(self.server.lists), 1)

    def test_genre_change_invalidates_required_rock_preview(self):
        self.call("scan")
        plan = self.preview(text="+Rock")
        self.assertEqual([s["id"] for s in plan["songs"]], ["k"])
        next(s for s in self.server.songs if s["id"] == "k")["genre"] = "Jazz"
        with self.assertRaisesRegex(Access, "变化"):
            self.call("save", token=plan["token"], ids=["k"], name="摇滚")
        self.assertEqual(self.server.lists, [])

    def test_recheck_changed_songs_and_uncertain_save(self):
        self.call("scan")
        plan = self.preview()
        ids = [s["id"] for s in plan["songs"]]
        self.server.songs[0]["size"] += 1
        with self.assertRaises(Access):
            self.call("save", token=plan["token"], name="测试", ids=ids)
        self.assertEqual(self.server.lists, [])
        self.call("scan")
        plan = self.preview()
        self.server.corrupt = True
        for _ in range(2):
            with self.assertRaises(Access):
                self.call("save", token=plan["token"], name="测试", ids=ids)
        self.assertEqual(len(self.server.lists), 1)

    def test_plan_and_consent_expire(self):
        self.config()
        self.call("scan")
        token = self.consent()["token"]
        plan = self.preview()
        with patch("nd_mix.time.monotonic", return_value=time.monotonic() + 1801):
            with self.assertRaises(Access):
                self.call("save", token=plan["token"], ids=["x"], name="不创建")
            with self.assertRaises(Access):
                self.call("enrich", token=token)
        self.assertEqual(self.server.lists, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
