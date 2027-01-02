"""Offline contracts for the opt-in playlist component. No real server, AI or key."""

import io
import json
import ssl
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[2]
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
    def test_request_json_uses_default_proxy_and_blocks_redirects(self):
        with patch("nd_ai.build_opener") as build:
            build.return_value.open.return_value = io.BytesIO(b'{"base_resp":{"status_code":0}}')
            result = nd_ai.request_json(URL, {}, {})
        self.assertEqual(result["base_resp"]["status_code"], 0)
        build.assert_called_once()
        self.assertEqual(build.call_args.kwargs, {})
        handler, = build.call_args.args
        self.assertIsInstance(handler, nd_ai.NoRedirect)
        self.assertEqual(build.return_value.open.call_args.kwargs["timeout"], 60)

    def test_request_json_redacts_provider_and_network_errors(self):
        minimax = {"base_resp": {"status_code": 1004, "status_msg": FAKE}}
        for detail, hint in (
            (TimeoutError(FAKE), "超时"),
            (URLError(TimeoutError(FAKE)), "超时"),
            (ssl.SSLError(FAKE), "证书"),
            (URLError(ssl.SSLError(FAKE)), "证书"),
            (URLError(FAKE), "系统代理"),
            (OSError(FAKE), "系统代理"),
            (io.BytesIO(b"<html>" + FAKE.encode()), "JSON"),
            (io.BytesIO(json.dumps(minimax).encode()), "错误状态"),
        ):
            with self.subTest(detail=detail), patch("nd_ai.build_opener") as build:
                build.return_value.open.side_effect = [detail]
                with self.assertRaisesRegex(Access, hint) as err:
                    nd_ai.request_json(URL, {"Authorization": FAKE}, {})
                self.assertNotIn(FAKE, str(err.exception))
                self.assertNotIn(URL, str(err.exception))

    def test_curate_batch_sizes_and_timeouts(self):
        catalog = [song(i) for i in range(1, 261)]
        with patch("nd_ai.post", return_value=chat({"picks": []})) as post:
            out = nd_ai.curate(make_cfg(), description="春节", catalog=catalog)
        self.assertEqual(out["batches"], 2)
        self.assertEqual(post.call_count, 2)
        for call, size in zip(post.call_args_list, (250, 10)):
            self.assertEqual(call.kwargs["timeout"], 90)
            sent = json.loads(call.args[1].split("输入数据\n")[-1])
            self.assertEqual(len(sent["tracks"]), size)

    def test_deepseek_theme_search_and_curate(self):
        cfg = make_cfg(web=True)
        catalog = [dict(id=i, title=f"歌{i}", artist="合成乙", year="", genre="") for i in (1, 2)]
        reply = {
            "picks": [{"id": i, "reason": "  节奏欢快  "} for i in (True, "1", 2, 99, 1, 1)],
            "source_ids": [1, 1, -1, "1", True, 99],
            "sources": ["https://invented.example"],
            "summary": "喜庆热闹",
        }
        hits = search()
        hits["results"].append(dict(HIT, url="https://unused.example"))
        charge, progress = Mock(), Mock()
        with patch("nd_ai.CURATE_CHUNK", 1), patch("nd_ai.build_opener") as build:
            build.return_value.open.side_effect = [
                io.BytesIO(json.dumps(r).encode())
                for r in (hits, chat(reply), chat({"picks": [{"id": 1}], "source_ids": [3]}))
            ]
            out = nd_ai.curate(
                cfg, description='"春节":\\喜庆', catalog=catalog, use_web=True,
                before_call=charge, progress=progress,
            )
            calls = build.return_value.open.call_args_list
            self.assertEqual([c.kwargs["timeout"] for c in calls], [60, 90, 90])
            request, *batches = [c.args[0] for c in calls]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, "https://api.deepseek.com/v1/tools/search")
        payload = json.loads(request.data)
        self.assertEqual(payload["count"], 6)
        self.assertEqual(payload["query"].split(), ["春节", "喜庆", "歌单", "推荐歌曲", "氛围"])
        self.assertEqual((charge.call_count, progress.call_count), (3, 3))
        for i, request in enumerate(batches, 1):
            body = json.loads(request.data)
            self.assertEqual(body["max_tokens"], 1200)
            sent = json.loads(body["messages"][0]["content"].split("输入数据\n")[-1])
            self.assertEqual(sent["tracks"], [f"{i}|歌{i}|合成乙||"])
            self.assertEqual(len(sent["web_evidence"]), 2)
            self.assertEqual(sent["web_evidence"][0]["snippet"], HIT["snippet"])
            self.assertNotIn("https://", str(sent))
        self.assertEqual(out, {
            "picks": [{"id": 1, "reason": "节奏欢快"}], "summary": "喜庆热闹",
            "sources": [URL], "batches": 2,
        })

    def test_curate_responses_search_only_first_batch(self):
        cfg = make_cfg(provider="responses", model="fixture", base="", web=True)
        catalog = [dict(id=i, title=str(i), artist="合成", year="", genre="") for i in (1, 2)]
        event = {"type": "web_search_call", "status": "completed"}
        message = {"type": "message", "content": [{
            "type": "output_text", "text": '{"picks":[{"id":1}]}',
            "annotations": [{"type": "url_citation", "url": URL}],
        }]}
        with patch("nd_ai.CURATE_CHUNK", 1), patch(
            "nd_ai.request_json", side_effect=[{"output": [event, message]}, {"output": [message]}]
        ) as http:
            self.assertEqual(nd_ai.curate_batches(cfg, 2, use_web=True), 2)
            out = nd_ai.curate(cfg, description="夜晚", catalog=catalog, use_web=True)
        first, second = [c.args[2] for c in http.call_args_list]
        self.assertEqual(first["tools"], [{"type": "web_search"}])
        self.assertNotIn("tools", second)
        self.assertEqual(out["sources"], [URL])
        self.assertEqual(out["picks"], [{"id": 1, "reason": "符合歌单氛围"}])

    def test_curate_empty_catalog_and_malformed_picks(self):
        cfg = make_cfg(web=True)
        charge = Mock()
        with patch("nd_ai.request_json", return_value=chat({"picks": "1"})) as http:
            result = nd_ai.curate(cfg, description="主题", catalog=[], use_web=True, before_call=charge)
            self.assertEqual(result, {"picks": [], "summary": "", "sources": [], "batches": 0})
            charge.assert_not_called()
            http.assert_not_called()
            catalog = [dict(id=1, title="歌", artist="合成", year="", genre="")]
            with self.assertRaisesRegex(Access, "格式"):
                nd_ai.curate(cfg, description="主题", catalog=catalog)
            self.assertEqual(http.call_count, 1)
            self.assertTrue(http.call_args.args[0].endswith("/chat/completions"))

    def test_curate_semantic_providers_without_search(self):
        catalog = [dict(id=1, title="好运来", artist="合成", year="", genre="")]
        answer = {"picks": [{"id": 1, "reason": "喜庆"}], "sources": [URL]}
        for provider in ("gemini", "minimax_cn", "chat"):
            cfg = make_cfg(provider=provider, base="", model="demo")
            reply = chat(answer)
            if provider == "gemini":
                reply = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}
            with self.subTest(provider=provider), patch("nd_ai.request_json", return_value=reply) as http:
                out = nd_ai.curate(cfg, description="春节", catalog=catalog, use_web=True)
                self.assertEqual(http.call_count, 1)
                body = http.call_args.args[2]
                self.assertNotIn("tools", body)
                self.assertIn("1|好运来|合成||", str(body))
                self.assertEqual(out["picks"], answer["picks"])
                self.assertEqual(out["sources"], [])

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
        # A private TemporaryDirectory can deny access to SQLite under a restricted Windows token.
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as temp:
            self.db_path = Path(temp.name)
        self.addCleanup(self.db_path.unlink, missing_ok=True)
        self.server = Server()
        self.d = nd_engine.Destination.__new__(nd_engine.Destination)
        self.d.key = "a" * 32
        self.d.db = nd_engine._open_db(self.db_path)
        self.addCleanup(self.d.db.close)
        self.d.profile = {
            "user": "guest",
            "library": "1",
            "url": "http://private.invalid",
            "library_name": "private-library",
        }
        self.d.api = self.server
        self.d.store = SimpleNamespace(vault=extension_host.ScopedVault("navidrome"))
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

    def curate(self, **options):
        p = {"text": "春节", "seeds": [], "count": 20, "per_artist": 2}
        return self.call("curate", **dict(p, **options))

    def test_curate_minimax_chunking_and_sanitization(self):
        self.config(provider="minimax", base="", model="MiniMax-M4")
        self.server.songs = [
            song(f"private-{i}", title=f"歌{i}", artist=f"艺人{i}") for i in range(1, 501)
        ]
        self.server.songs[1].update(title="歌１", artist="艺人1")
        self.server.songs[2].update(artist="艺人１")
        self.server.songs[5].update(artist="艺人1")
        self.server.songs.extend([
            song("seed", title="参考曲"), song("hidden", title="C:\\private\\track.flac"),
            song("unsafe", genre="https://private.example"), song("unknown", artist=""),
        ])
        self.call("scan")
        first = chat({
            "summary": "https://invalid.example",
            "picks": [
                {"id": 451}, {"id": 1, "reason": URL}, {"id": 2}, {"id": 3}, {"id": 3}, {"id": 6},
                {"id": 4, "reason": "路径\\私密"}, {"id": 5, "reason": "动感" * 24}, None,
            ],
        })
        second = chat({
            "summary": "欢乐团圆", "picks": [{"id": 7}, {"id": 452}, {"id": 453}, {"id": 454}],
        })
        with patch("nd_ai.request_json", side_effect=[first, second]) as http:
            out = self.curate(seeds=["seed"], count=5, per_artist=2, use_web=True)
        self.assertEqual(http.call_count, 2)
        for call, start in zip(http.call_args_list, (1, 251)):
            endpoint, _, payload = call.args
            self.assertEqual(endpoint, "https://api.minimax.io/v1/chat/completions")
            self.assertNotIn("tools", payload)
            prompt = payload["messages"][0]["content"]
            sent = json.loads(prompt.split("输入数据\n")[-1])
            self.assertEqual(set(sent), {"tracks", "goal", "count", "per_artist"})
            self.assertEqual(len(sent["tracks"]), 250)
            self.assertEqual(sent["tracks"][0], f"{start}|歌{start}|艺人{start}|2026|Pop")
            for private in ("private", "参考曲", "合成音轨", FAKE, "PRIVATE"):
                self.assertNotIn(private, prompt)
        self.assertEqual([s["id"] for s in out["songs"]], [f"private-{i}" for i in (1, 3, 4, 5, 452)])
        self.assertEqual(out["songs"][0]["reason"], "符合歌单氛围")
        self.assertEqual(out["songs"][2]["reason"], "符合歌单氛围")
        self.assertEqual(out["songs"][3]["reason"], "动感" * 16)
        self.assertEqual(out["songs"][0]["source"], "AI 精选")
        self.assertEqual((out["summary"], out["sources"]), ("欢乐团圆", []))
        self.assertEqual(out["config"]["remaining"], 28)
        self.assertEqual(
            nd_mix.get_setting(self.d, "smart"), make_cfg(provider="minimax", base="", model="MiniMax-M4")
        )

    def test_curate_quota_fail_fast(self):
        self.config(web=True, daily=2)
        self.server.songs = [song(str(i), title=str(i)) for i in range(251)]
        self.call("scan")
        self.assertEqual(self.call("info")["curate_chunk"], 250)
        with patch("nd_ai.request_json") as http, self.assertRaisesRegex(Access, "需 3 次，剩余 2 次"):
            self.curate(use_web=True)
        http.assert_not_called()
        self.assertEqual(self.call("info")["remaining"], 2)

    def test_curate_validation_and_cancel_after_search(self):
        self.call("scan")
        with self.assertRaisesRegex(Access, "配置接口"):
            self.curate()
        self.config(web=True)
        for change in (
            {"text": "  "}, {"text": "歌" * 401}, {"seeds": ["x"] * 4}, {"seeds": ["foreign"]},
            {"count": True}, {"count": 101}, {"per_artist": 0}, {"per_artist": 101},
        ):
            with self.subTest(change=change), self.assertRaises(Access):
                self.curate(**change)
        self.server.visible = False
        with self.assertRaisesRegex(Access, "失效"):
            self.curate()
        self.server.visible = True

        def cancel(*args):
            self.engine.cancel.set()
            return search()

        with patch("nd_ai.request_json", side_effect=cancel) as http, self.assertRaises(InterruptedError):
            self.curate(use_web=True)
        self.assertEqual(http.call_count, 1)
        self.assertEqual(self.call("info")["remaining"], 29)
        self.assertIsNone(self.mix.plan)

    def test_curate_detail_and_save_recheck(self):
        self.config()
        self.call("scan")
        self.infer()
        self.config(web=True)
        response = chat({"picks": [{"id": 1, "reason": "轻快喜庆"}, {"id": 3}], "source_ids": [1]})
        with patch("nd_ai.request_json", side_effect=[search(), response]):
            plan = self.curate(use_web=True)
        self.assertEqual(plan["mode"], "curate")
        self.assertEqual(plan["songs"][0]["source"], "AI 联网精选")
        detail = self.call("detail", song="x")
        self.assertEqual(detail["ai"]["tags"]["genre"], ["J-Pop"])
        self.assertEqual(detail["curated"], {
            "reason": "轻快喜庆", "sources": [URL], "model": "deepseek-flash", "provider": "deepseek",
        })
        self.assertIsNone(self.call("detail", song="y")["curated"])
        args = dict(token=plan["token"], name="新春", ids=["x", "z"])
        self.server.songs[2]["size"] += 1
        with self.assertRaisesRegex(Access, "变化"):
            self.call("save", **args)
        self.assertFalse(self.server.lists)
        self.server.songs[2]["size"] -= 1
        self.assertEqual(self.call("save", **args)["count"], 2)
        self.assertEqual(self.server.lists[0]["entry"], [{"id": "x"}, {"id": "z"}])
        self.assertEqual(self.call("scan")["cached"], 1)
        self.assertIsNone(self.call("detail", song="x")["curated"])

    def test_offline_fuzzy_spring_festival(self):
        self.server.songs = [
            song("luck", "", title="好运来"), song("joy", "", title="喜庆之歌"),
            song("skip", "Rock", title="山林"), song("album", "", album="团圆"),
        ]
        self.assertEqual(self.call("scan")["cached"], 0)
        self.assertEqual(self.preview(text="春节", fuzzy=False)["songs"], [])
        songs = self.preview(text="春节", fuzzy=True, per_artist=5)["songs"]
        self.assertEqual({s["id"] for s in songs}, {"luck", "joy", "album"})
        self.assertTrue(all(s["reason"].startswith("氛围联想") for s in songs))
        self.assertTrue(self.preview(text="春节喜庆", fuzzy=True)["songs"])
        self.assertEqual(self.preview(text="春节 +Rock", fuzzy=True)["songs"][0]["id"], "skip")
        self.server.songs.extend([
            song("exact", "春节", title="精确标签"), song("many", "", title="吉祥好运团圆"),
            song("artist", "", title="新曲", artist="dAnCe Party"),
        ])
        self.call("scan")
        self.assertEqual(self.preview(text="春节", fuzzy=True)["songs"][0]["id"], "exact")
        self.assertIn("artist", [s["id"] for s in self.preview(text="开心", fuzzy=True)["songs"]])
        self.assertEqual(self.call("info")["used"], 0)

    def test_default_no_key_local_only_and_option_to_erase(self):
        self.assertFalse(self.call("info")["configured"])
        self.call("scan")
        self.assertEqual(len(self.preview()["songs"]), 3)
        with self.assertRaises(Access):
            self.consent()
        info = self.config()
        self.assertTrue(info["configured"])
        self.assertNotIn("secret", info)
        self.assertNotIn(FAKE.encode(), self.db_path.read_bytes())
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
        self.assertNotIn(FAKE.encode(), self.db_path.read_bytes())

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
        self.assertNotIn(b"J-Pop", self.db_path.read_bytes())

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


class SmartPageTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from tkinter import ttk

        from extension_tools_ui import Tools
        from smart_playlist_ui import SmartPage

        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        tools = Tools.__new__(Tools)
        tools.top, tools.busy = root, False
        tools.px = lambda *args: args[0] if len(args) == 1 else args
        tools.status, tools.request = Mock(), Mock()
        tools.tabs = ttk.Notebook(root)
        page = ttk.Frame(tools.tabs)
        tools.tabs.add(page, text="智能歌单")
        self.ui = SmartPage(tools, page)
        row = nd_mix.brief(nd_mix.catalog_row(song(), "1"))
        self.ui.loaded({
            "config": {"configured": False}, "total": 1013, "cached": 0, "partial": False,
            "groups": ["流行", "摇滚", "古典", "爵士", "民谣", "电子", "其他"], "songs": [row],
        })
        self.cfg = dict(make_cfg(web=True), configured=True, remaining=30, curate_chunk=250)
        del self.cfg["secret"]

    def test_ui_simplified_smart_page(self):
        ui = self.ui
        self.assertEqual(len(ui.tree["columns"]), 4)
        self.assertEqual(ui.tree.heading("tags", "text"), "已有特征")
        self.assertFalse(ui.advanced_frame.winfo_manager())
        ui.advanced_button.invoke()
        self.assertEqual(ui.advanced_frame.winfo_manager(), "pack")
        self.assertIn("▴", ui.advanced_button.cget("text"))
        ui.advanced_button.invoke()
        self.assertFalse(ui.advanced_frame.winfo_manager())
        chips = {b.cget("text"): b for b in ui.chips.winfo_children()}
        self.assertEqual(len(chips), 9)
        for term in ("摇滚", "春节喜庆", "开车动感", "深夜放松"):
            chips[term].invoke()
            self.assertEqual(ui.prompt.get(), term)
        event = SimpleNamespace(y=20, x_root=40, y_root=60)
        self.assertTrue(ui.tree.bind("<Button-3>"))
        with patch.object(ui.tree, "identify_row", return_value="0"), patch.object(ui.menu, "tk_popup") as popup:
            ui.context_menu(event)
            popup.assert_called_once_with(40, 60)
            ui.menu.invoke("设为参考曲")
            self.assertEqual(ui.seeds, ui.visible)
            ui.menu.invoke("试听")
            self.assertEqual(ui.tools.request.call_args.kwargs["action"], "play")
            ui.set_seeds([])
            ui.set_config(self.cfg)
            ui.mode.current(1)
            ui.set_prompt("春节")
            ui.preview()
            request = ui.tools.request.call_args
            self.assertTrue(request.kwargs["fuzzy"])
            self.assertFalse(request.kwargs["use_ai"])
            plan = {
                "config": self.cfg, "count": 20, "per_artist": 2, "songs": [],
                "rules": nd_mix.local_rules("春节"),
            }
            request.args[1](plan)
            self.assertIn("本地未找到匹配「春节」", ui.hint.cget("text"))
            self.assertIn("自动（AI 精选优先）", ui.tools.status.call_args.args[0])
            ui.generated(dict(
                plan, mode="curate", summary="团圆喜庆", sources=[URL], songs=ui.catalog["songs"],
            ))
            self.assertEqual(ui.tree.heading("reason", "text"), "推荐理由")
            self.assertEqual(ui.hint.cget("text"), "团圆喜庆")
            self.assertIn("1", ui.sources_button.cget("text"))
            ui.context_menu(event)
            ui.menu.invoke("移出预览")
            self.assertFalse(ui.visible)
            ui.show_library()
            self.assertFalse(ui.sources_button.winfo_manager())
            self.assertTrue(ui.visible)

    def test_ui_auto_consent_and_local_fallback(self):
        ui = self.ui
        ui.set_prompt("春节")
        with patch("smart_playlist_ui.messagebox.askyesno", return_value=False) as ask:
            ui.preview()
            ask.assert_not_called()
            self.assertTrue(ui.tools.request.call_args.kwargs["fuzzy"])
            ui.tools.request.reset_mock()
            ui.set_config(self.cfg)
            ui.preview()
            ask.assert_called_once()
            for text in ("联网检索", "曲库 1013 首", "预计调用 6 次", "不传音频和路径"):
                self.assertIn(text, ask.call_args.args[1])
            ui.tools.request.assert_not_called()
            ask.return_value = True
            ui.preview()
            args = ui.tools.request.call_args.kwargs
            self.assertEqual((args["action"], args["use_web"], args["can_cancel"]), ("curate", True, True))
            ui.set_config(dict(self.cfg, provider="minimax", model="MiniMax-M4", web=False))
            ui.preview()
            self.assertIn("AI 曲库语义精选", ask.call_args.args[1])
            self.assertIn("预计调用 5 次", ask.call_args.args[1])
            self.assertFalse(ui.tools.request.call_args.kwargs["use_web"])
            ui.mode.current(2)
            ui.preview()
            self.assertTrue(ui.tools.request.call_args.kwargs["use_ai"])
            ui.mode.current(0)
            ui.set_prompt("")
            ui.set_seeds(ui.visible)
            ask.reset_mock()
            ui.preview()
            ask.assert_not_called()
            self.assertEqual(ui.tools.request.call_args.kwargs["seeds"], ["x"])
            self.assertTrue(ui.tools.request.call_args.kwargs["fuzzy"])

    def test_ui_detail_and_summary_links_require_confirmation(self):
        import tkinter as tk
        from tkinter import ttk

        ui = self.ui
        ui.plan = {"summary": "喜庆", "sources": [URL, "http://invalid.example"]}
        data = dict(
            ui.visible[0], native=["Pop"], ai=None,
            curated=dict(ui.plan, reason="适合团圆", model="fixture"),
        )

        def children(widget):
            for child in widget.winfo_children():
                yield child
                yield from children(child)

        with patch("smart_playlist_ui.messagebox.askyesno", return_value=False) as ask, patch(
            "smart_playlist_ui.webbrowser.open"
        ) as visit:
            for detail in (True, False):
                body = ttk.Frame(ui.top)
                with patch.object(ui, "dialog", return_value=(ui.top, body, Mock())):
                    if detail:
                        ui.detail(data)
                        view = next(w for w in children(body) if isinstance(w, tk.Text))
                        self.assertIn("适合团圆", view.get("1.0", "end"))
                    else:
                        ui.show_sources()
                links = [
                    w for w in children(body)
                    if isinstance(w, ttk.Button) and "来源" in w.cget("text")
                ]
                self.assertEqual(len(links), 1)
                self.assertIn("example.org", links[0].cget("text"))
                ask.return_value = False
                links[0].invoke()
                visit.assert_not_called()
                ask.return_value = True
                links[0].invoke()
                visit.assert_called_once_with(URL)
                visit.reset_mock()
                body.destroy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
