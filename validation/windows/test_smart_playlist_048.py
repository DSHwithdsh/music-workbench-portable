"""Offline smart playlist contracts for the Windows 0.4.8 backend."""

import hashlib
import io
import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

if __package__:
    from . import test_smart_playlist as fixtures
else:
    import test_smart_playlist as fixtures

import nd_ai
import nd_mix
from nd_api import Access


def config(provider="minimax", web=True, daily=30):
    model = "deepseek-flash" if provider == "deepseek" else "fixture"
    return nd_ai.settings(provider, "", model, fixtures.FAKE, web, daily)


def sent(prompt):
    return json.loads(prompt.split("输入数据\n")[-1])


SEARCH = {"type": "server_tool_use", "name": "web_search"}


class Providers(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("nd_ai.build_opener", side_effect=AssertionError("unexpected network request")))

    def test_minimax_presets_and_routes(self):
        self.assertEqual(nd_ai.DEFAULTS, {
            "deepseek": "https://api.deepseek.com",
            "minimax": "https://api.minimax.io/v1",
            "minimax_cn": "https://api.minimax.cn/v1",
            "responses": "https://api.openai.com/v1",
            "gemini": "https://generativelanguage.googleapis.com/v1beta",
            "chat": "https://api.openai.com/v1",
        })
        for provider in ("minimax", "minimax_cn"):
            cfg = dict(config(provider), model="MiniMax-Text-01")
            self.assertTrue(cfg["web"])
            self.assertEqual(set(cfg), {"provider", "base", "model", "secret", "web", "daily"})
            with patch("nd_ai.request_json") as http:
                nd_ai.post(cfg, "test", True, max_tokens=10000, timeout=90)
                nd_ai.post(cfg, "test", False)
            web, chat = http.call_args_list
            self.assertEqual(web.args[0], nd_ai.DEFAULTS[provider] + "/responses")
            self.assertEqual(web.args[1]["Authorization"], "Bearer " + fixtures.FAKE)
            self.assertEqual(web.args[2], {
                "model": "MiniMax-Text-01", "input": "test", "tools": [{"type": "web_search"}],
                "tool_choice": "auto", "max_output_tokens": 10000, "stream": False,
            })
            self.assertEqual(web.kwargs["timeout"], 90)
            self.assertEqual(chat.args[0], nd_ai.DEFAULTS[provider] + "/chat/completions")
            self.assertEqual(chat.args[2], {
                "model": "MiniMax-Text-01", "messages": [{"role": "user", "content": "test"}],
            })
        for provider in ("chat", "gemini"):
            with self.assertRaisesRegex(Access, "MiniMax、DeepSeek"):
                config(provider)

    def test_minimax_m4_reasoning_and_output_budget(self):
        for provider in ("minimax", "minimax_cn"):
            for model in ("MiniMax-M4", "MiniMax-M4-Highspeed", "minimax-m4"):
                cfg = dict(config(provider), model=model)
                with self.subTest(provider=provider, model=model), patch("nd_ai.request_json") as http:
                    nd_ai.post(cfg, "test", False)
                    nd_ai.post(cfg, "test", True)
                    chat, web = http.call_args_list
                    self.assertEqual(chat.args[0], cfg["base"] + "/chat/completions")
                    self.assertEqual(chat.args[2]["reasoning_effort"], "low")
                    self.assertNotIn("max_tokens", chat.args[2])
                    self.assertNotIn("reasoning", chat.args[2])
                    self.assertEqual(web.args[0], cfg["base"] + "/responses")
                    self.assertEqual(web.args[2]["reasoning"], {"effort": "low"})
                    self.assertEqual(web.args[2]["max_output_tokens"], 8192)
                    self.assertNotIn("reasoning_effort", web.args[2])

    def test_m4_model_name_on_other_providers(self):
        for provider, search in (("chat", False), ("responses", True)):
            cfg = dict(config(provider, web=search), model="MiniMax-M4")
            with patch("nd_ai.request_json") as http:
                nd_ai.post(cfg, "test", search)
            self.assertNotIn("reasoning_effort", http.call_args.args[2])
            self.assertNotIn("reasoning", http.call_args.args[2])

    def test_error_hints_never_include_provider_details(self):
        for code, hint in ((400, "请检查模型和联网搜索工具支持"), (403, "权限不足或未开通对应工具/套餐权限")):
            error = HTTPError(fixtures.URL, code, fixtures.FAKE, {}, io.BytesIO(b"C:/private"))
            with patch("nd_ai.build_opener") as build, self.assertRaises(Access) as caught:
                build.return_value.open.side_effect = error
                nd_ai.post(config(), "test", True)
            self.assertEqual(str(caught.exception), f"AI 服务请求失败（HTTP {code}），{hint}")
        with patch("nd_ai.Request", side_effect=ValueError(fixtures.URL)), self.assertRaises(Access) as caught:
            nd_ai.post(config(), "test", True)
        self.assertNotIn(fixtures.URL, str(caught.exception))

    def test_citations_precedence_deduplication_and_limit(self):
        urls = [f"https://example.org/{i}" for i in range(5)]
        output = [
            None,
            {"type": "server_tool_result", "content": [{"nested": {"url": urls[3]}}]},
            {"type": "web_search_tool_result", "result": {"url": urls[4]}},
            {"type": "web_search_call", "action": {"sources": [
                {"url": urls[1]}, urls[2], "http://example.org", {"url": urls[0]},
            ]}},
            {"type": "message", "content": [{
                "type": "text", "text": '<think>\n{}\n</think>{"ok":true} [1]',
                "annotations": [{"type": "url_citation", "url": u} for u in ("file:///bad", urls[0])],
            }]},
        ]
        cfg = config("responses")
        data = {"output": output, "output_text": "{}"}
        self.assertEqual(nd_ai._unpack_with_meta(cfg, data, True), ({"ok": True}, urls[:4], True))
        self.assertEqual(nd_ai.unpack(cfg, data, True), ({"ok": True}, urls[:4]))
        data = {"output": [SEARCH, output[2]], "output_text": "{}"}
        self.assertEqual(nd_ai._unpack_with_meta(config(), data, True), ({}, urls[4:], True))
        nested = {"url": urls[0]}
        for _ in range(10):
            nested = [nested]
        refs = []
        nd_ai._extract_urls_from_obj(nested, refs)
        self.assertEqual(refs, [])

    def test_strict_search_and_output_text_fallback(self):
        for output in ([], [dict(SEARCH, status="failed")], [dict(SEARCH, name="other")],
                       [{"type": "web_search_call", "action": {"type": "open_page"}}]):
            data = {"output": output, "output_text": "{}"}
            with self.assertRaisesRegex(Access, "没有执行联网搜索"):
                nd_ai.unpack(config("responses"), data, True)
            self.assertEqual(nd_ai._unpack_with_meta(config(), data, True), ({}, [], False))
        self.assertEqual(nd_ai.unpack(config("minimax_cn"), {"output_text": "{}"}, True), ({}, []))
        with self.assertRaisesRegex(Access, "未完成"):
            nd_ai.unpack(config(), {"status": "incomplete"}, True)
        for bad in ({}, {"output": None, "output_text": "{}"}):
            with self.assertRaises(ValueError):
                nd_ai.unpack(config(), bad, True)

    def test_bpm_only_and_web_evidence(self):
        obj = dict(fixtures.TRACK, match=True, bpm="123.8 bpm")
        for provider in ("minimax", "minimax_cn"):
            reply = {"output_text": json.dumps(obj)}
            with patch("nd_ai.post", return_value=reply) as post:
                traits = nd_ai.analyze(config(provider), track=fixtures.TRACK)
                self.assertTrue(post.call_args.args[2])
                self.assertEqual(traits["bpm"], 124)
                self.assertNotIn("web_used", traits)
                reply["output"] = [SEARCH]
                self.assertTrue(nd_ai.analyze(config(provider), track=fixtures.TRACK)["web_used"])
                self.assertIsNone(nd_ai.analyze(config("responses"), track=fixtures.TRACK))
        with patch("nd_ai.post", return_value=fixtures.chat(fixtures.ANSWER)) as post:
            result = nd_ai.analyze(config("deepseek"), track=fixtures.TRACK, use_web=False)
            self.assertFalse(post.call_args.args[2])
            self.assertNotIn("bpm", result)
            self.assertNotIn("web_used", result)

    def test_batch_sizing_and_quotas(self):
        for provider in ("minimax", "minimax_cn", "responses", "deepseek"):
            cfg = config(provider)
            self.assertEqual(nd_ai.enrich_batches(cfg, 0, use_web=True), 0)
            self.assertEqual(nd_ai.enrich_batch_size(cfg), 25)
            self.assertEqual(nd_ai.enrich_batches(cfg, 26), 2)
            self.assertEqual(nd_ai.enrich_batch_size(config(provider, False), use_web=True), 25)
            self.assertEqual(nd_ai.enrich_batch_size(cfg, use_web=True), 1 if provider == "deepseek" else 10)
            self.assertEqual(nd_ai.enrich_batches(cfg, 11, use_web=True), 22 if provider == "deepseek" else 2)

    def test_batch_public_fields_strict_ids_and_tags(self):
        tracks = [dict(fixtures.song(i), genre="/private", album="", bpm=110) for i in range(1, 11)]
        items = [
            {"id": 1, "match": True, "genre": ["A", "A", "B", "C", "D", "E", fixtures.URL]},
            {"id": 2, "match": True, "bpm": "120 BPM"},
            {"id": 3, "match": 1, "bpm": 120},
            {"id": 4, "match": True, "bpm": 301},
            None,
        ] + [{"id": i, "match": True, "bpm": 150} for i in (True, 1.0, "1", 0, 11)]
        reply = {"output": [SEARCH], "output_text": json.dumps({"items": items})}
        charge = Mock()
        with patch("nd_ai.post", return_value=reply) as post:
            out = nd_ai.analyze_batch(config(), tracks=tracks, use_web=True, before_call=charge)
        charge.assert_called_once_with()
        _, prompt, tool = post.call_args.args
        self.assertTrue(tool)
        self.assertIn("web_search", prompt)
        self.assertEqual(post.call_args.kwargs, {"max_tokens": 1800, "timeout": 90})
        self.assertEqual(sent(prompt)[0], {
            "id": 1, "title": fixtures.TRACK["title"], "artist": fixtures.TRACK["artist"],
            "year": 2026, "duration": 180, "bpm": 110,
        })
        self.assertEqual(set(out), {1, 2})
        self.assertEqual(out[1]["tags"]["genre"], list("ABCD"))
        self.assertNotIn("bpm", out[1])
        self.assertEqual(out[2]["bpm"], 120)
        self.assertTrue(out[2]["web_used"])

    def test_empty_and_invalid_batch(self):
        with patch("nd_ai.post", return_value=fixtures.chat({"items": "bad"})) as post:
            self.assertEqual(nd_ai.analyze_batch(config(), tracks=[]), {})
            post.assert_not_called()
            with self.assertRaisesRegex(Access, "回复格式不匹配"):
                nd_ai.analyze_batch(config(), tracks=[fixtures.song(1)])

    def test_hotspots_minimax_chat_and_keyword_filtering(self):
        cfg = dict(config(), model="MiniMax-M4")
        summary = {"total": 8, "top_tags": [{"tag": "二次元", "count": 4}]}
        keywords = [
            None, 45, "", "歌", "长" * 13, "a\x00b", "https://x", r"C:\music", "/tmp", "a@b.org",
            "  J-Pop ", "j-pop", "  深夜 \t 电音\n", "燃系二次元", "游戏原声", "钢琴", "夜晚",
            "古典", "摇滚", "轻松", "爵士",
        ]
        charge = Mock()
        with patch("nd_ai.request_json", return_value=fixtures.chat({"keywords": keywords})) as http:
            result = nd_ai.hotspots(cfg, summary=summary, before_call=charge)
        charge.assert_called_once_with()
        http.assert_called_once()
        endpoint, _, payload = http.call_args.args
        self.assertEqual(endpoint, cfg["base"] + "/chat/completions")
        self.assertEqual(http.call_args.kwargs["timeout"], 60)
        self.assertNotIn("tools", payload)
        self.assertNotIn("max_tokens", payload)
        self.assertEqual(payload["reasoning_effort"], "low")
        self.assertEqual(sent(payload["messages"][0]["content"]), summary)
        self.assertEqual(result, ["J-Pop", "深夜 电音", "燃系二次元", "游戏原声", "钢琴", "夜晚", "古典", "摇滚", "轻松"])

    def test_hotspots_empty_and_malformed_replies(self):
        for reply, message in (
            (fixtures.chat({"keywords": []}), "未生成有效热词，请重试或更换模型"),
            (fixtures.chat({"keywords": ["/tmp", 1]}), "未生成有效热词，请重试或更换模型"),
            (fixtures.chat({"keywords": "流行"}), "AI 回复格式不匹配，请检查接口或更换模型"),
            ({"choices": [{"message": {"content": '{"keywords":[' + fixtures.FAKE}}]},
             "AI 回复格式不匹配，请检查接口或更换模型"),
        ):
            with self.subTest(reply=reply), patch("nd_ai.post", return_value=reply):
                with self.assertRaises(Access) as caught:
                    nd_ai.hotspots(config(), summary={})
                self.assertEqual(str(caught.exception), message)


class Curate(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("nd_ai.CURATE_CHUNK", 1))
        self.post = self.enterContext(patch("nd_ai.post"))
        self.picks = [{"id": 1, "reason": "轻快"}, {"id": 2, "reason": "动感"}]
        self.first = {
            "output": [{"type": "web_search_call", "action": {"sources": [fixtures.URL]}}],
            "output_text": json.dumps({"picks": self.picks[:1], "summary": "晨跑"}),
        }
        self.second = fixtures.chat({"picks": self.picks[1:]})
        self.malformed = {"choices": [{"message": {"content": '{"picks":['}}]}

    def curate(self, size, **options):
        catalog = [fixtures.song(i) for i in range(1, size + 1)]
        return nd_ai.curate(config(), description="跑步", catalog=catalog, use_web=True, **options)

    def test_success_has_exactly_four_keys(self):
        self.post.side_effect = [self.first, self.second]
        self.assertEqual(self.curate(2), {
            "picks": self.picks, "summary": "晨跑", "sources": [fixtures.URL], "batches": 2,
        })

    def test_later_failure_preserves_picks_and_stops(self):
        for failure, warning in (
            (Access("AI 服务响应超时"), "第 3/4 批中断（AI 服务响应超时），已保留前 2 批选歌结果。"),
            (self.malformed, "第 3/4 批回复格式异常，已保留前 2 批选歌结果。"),
        ):
            with self.subTest(warning=warning):
                self.post.reset_mock()
                self.post.side_effect = [self.first, self.second, failure]
                self.assertEqual(self.curate(4), {
                    "picks": self.picks, "summary": "晨跑", "sources": [fixtures.URL],
                    "batches": 4, "warning": warning,
                })
                self.assertEqual(self.post.call_count, 3)

    def test_failure_without_valid_picks_raises(self):
        for replies, message in (
            ([Access("AI 服务响应超时")], "AI 服务响应超时"),
            ([{"output_text": '{"picks":['}], "AI 回复格式不匹配"),
            ([{"output_text": '{"picks":[]}'}, self.malformed], "AI 回复格式不匹配"),
        ):
            with self.subTest(replies=replies), self.assertRaisesRegex(Access, message):
                self.post.side_effect = replies
                self.curate(2)

    def test_quota_and_cancellation_remain_fatal_after_picks(self):
        self.post.side_effect = [self.first]
        with self.assertRaisesRegex(Access, "额度不足"):
            self.curate(2, before_call=Mock(side_effect=[None, Access("额度不足")]))
        self.assertEqual(self.post.call_count, 1)
        self.post.side_effect = [self.first, InterruptedError()]
        with self.assertRaises(InterruptedError):
            self.curate(2)


class Tempo(unittest.TestCase):
    def test_soundtrack_and_anime_aliases(self):
        for label in ("Soundtrack", "OST", "原声", "配乐", "电影原声", "游戏原声"):
            self.assertEqual(nd_mix.canonical(label), "原声音乐")
        for label in ("anime", "ACG", "动漫", "动画"):
            self.assertEqual(nd_mix.canonical(label), "二次元")

    def test_clean_bpm(self):
        for value, expected in ((30, 30), (300, 300), (125.7, 126), (" 99.2 BpM ", 99), ("100", 100)):
            self.assertEqual(nd_ai.clean_bpm(value), expected)
            self.assertIs(type(nd_ai.clean_bpm(value)), int)
        for value in (None, [], {}, False, True, 29, 301, float("inf"), float("nan"),
                      "1e2", "123.", "-120", "120 bpm extra", "9" * 5000):
            self.assertIsNone(nd_ai.clean_bpm(value))

    def test_legacy_signature_and_native_priority(self):
        row = nd_mix.catalog_row(fixtures.song(), "1")
        old_identity = dict(fixtures.TRACK, year="2026", duration="180")
        legacy = ["x", old_identity, "101", "", ["pop"]]
        row["ai"] = {"tags": {}, "sources": [], "bpm": 80}
        self.assertEqual(nd_mix.identity(row), old_identity)
        self.assertEqual(nd_mix.signature(row), hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest())
        self.assertEqual(nd_mix.bpm_of(row), 80)
        self.assertIn("慢节奏", nd_mix.tag_map(row))
        native = nd_mix.catalog_row(fixtures.song(bpm="125 BPM"), "1")
        native["ai"] = row["ai"]
        self.assertNotEqual(native["signature"], row["signature"])
        self.assertEqual(nd_mix.bpm_of(native), 125)
        self.assertEqual(nd_mix.tag_map(native)["125 bpm"], "125 BPM")
        self.assertIn("快节奏", nd_mix.tag_map(native))
        self.assertNotIn("慢节奏", nd_mix.tag_map(native))
        for bpm, alias in ((89, "slow"), (90, "midtempo"), (119, "中等节奏"), (120, "高BPM")):
            self.assertEqual(nd_mix.tempo_bucket(bpm), nd_mix.canonical(alias))

    def test_tempo_syntax_and_remaining_terms(self):
        base = {"require": ["爵士"], "prefer": ["夜晚"], "exclude": ["现场"]}
        self.assertEqual(nd_mix.local_rules("春节"), {"require": [], "prefer": ["春节"], "exclude": []})
        self.assertEqual(nd_mix.local_rules("90bpm+跑步")["bpm_min"], 90)
        self.assertEqual(nd_mix.local_rules("90bpm +Rock")["require"], ["Rock"])
        for text, low, high in (
            ("130-90 BPM", 90, 130), ("Bpm：90 ～ 130", 90, 130), ("90到130bpm", 90, 130),
            ("bpm 130至90", 90, 130), ("90~130bpm", 90, 130), ("bpm>=90", 90, None),
            ("大于90 BPM", 90, None), ("90bpm以上", 90, None), ("90bpm+", 90, None),
            ("90bpm 起", 90, None), ("bpm 低于 90", None, 90), ("<90BPM", None, 90),
            ("90BPM 以下", None, 90), ("90bpm以内", None, 90), ("120 bpm", 110, 130),
            ("30bpm", 30, 40), ("300bpm", 290, 300), (">90bpm <=130bpm", 90, 130),
            ("20-125bpm", None, None), ("BPM:100-301", None, None),
        ):
            expected = dict(base)
            if low is not None:
                expected["bpm_min"] = low
            if high is not None:
                expected["bpm_max"] = high
            with self.subTest(text=text):
                self.assertEqual(nd_mix.local_rules(f"+爵士 {text} 夜晚 -现场"), expected)

    def test_rank_tempo_only_and_combined(self):
        rows = {
            sid: nd_mix.catalog_row(fixtures.song(sid, genre, title=sid, bpm=bpm), "1")
            for sid, genre, bpm in (("a", "Pop", 110), ("b", "Rock", None), ("c", "Pop", 89),
                                    ("d", "Rock", None), ("e", "Pop", 131))
        }
        rows["b"]["ai"] = {"tags": {}, "sources": [], "bpm": 130}

        def rank(text, fuzzy=False):
            return nd_mix.rank(rows, nd_mix.local_rules(text), set(), 10, 10, fuzzy=fuzzy)

        self.assertEqual([s["reason"] for s in rank("120bpm")], ["110 BPM", "130 BPM"])
        songs = rank("摇滚 110-130bpm")
        self.assertEqual([s["id"] for s in songs], ["b", "a"])
        self.assertEqual(songs[0]["reason"], "Rock · 130 BPM")
        self.assertEqual([s["id"] for s in rank("+Pop 120bpm")], ["a"])
        self.assertEqual([s["id"] for s in rank("120bpm -Pop")], ["b"])
        fuzzy = rank("跑步 BPM:110-130", True)
        self.assertEqual([s["id"] for s in fuzzy], ["b", "a"])
        self.assertIn("氛围联想", fuzzy[0]["reason"])
        self.assertEqual([s["id"] for s in rank("助眠", True)], ["c"])
        for query, bucket in (("跑步", "快节奏"), ("开车", "快节奏"), ("失恋", "慢节奏"), ("夜晚", "慢节奏")):
            self.assertIn(bucket, nd_mix.expand_fuzzy_terms([query])[0])


class HotspotWorkflow(unittest.TestCase):
    setUp = fixtures.Workflow.setUp
    call = fixtures.Workflow.call

    def test_summary_only_sends_safe_aggregates(self):
        self.call("configure", **config())
        self.server.songs = [
            fixtures.song("1", "Soundtrack", genres=["OST", "120 BPM"], bpm=120, year=1999),
            fixtures.song("2", "原声音乐", genres=["anime"], year=1991),
            fixtures.song("3", "a@b.org", artist=fixtures.URL, bpm=100, year=2003),
            fixtures.song("4", fixtures.URL, artist=r"C:\private", year=""),
            fixtures.song("5", "/private", artist="a@b.org", year=None),
            fixtures.song("6", "sk-test-only", artist="relative/path", year="bad"),
            fixtures.song("7", fixtures.FAKE, artist="key " + fixtures.FAKE, year=""),
        ]
        self.call("scan")
        self.mix.rows["2"]["ai"] = {
            "tags": {"genre": ["ACG", "配乐", r"D:\private"], "mood": ["治愈"]},
            "sources": [fixtures.URL], "bpm": 81,
        }
        self.engine.progress = Mock()
        with patch("nd_ai.post", return_value=fixtures.chat({"keywords": ["治愈原声"]})) as post:
            self.call("hotspots")
        self.engine.progress.assert_called_once_with({"stage": "smart", "detail": "正在汇总曲库高频特征并生成动态热词…"})
        post.assert_called_once()
        _, prompt, search = post.call_args.args
        self.assertFalse(search)
        self.assertEqual(post.call_args.kwargs, {"max_tokens": 1024, "timeout": 60})
        self.assertNotIn(fixtures.FAKE, prompt)
        summary = sent(prompt)
        self.assertCountEqual(summary.pop("top_tags"), [
            {"tag": "原声音乐", "count": 2}, {"tag": "二次元", "count": 1},
            {"tag": "治愈", "count": 1}, {"tag": "快节奏", "count": 1},
            {"tag": "慢节奏", "count": 1}, {"tag": "中速", "count": 1},
        ])
        self.assertEqual(summary, {
            "total": 7, "cached": 1, "top_artists": [{"artist": fixtures.TRACK["artist"], "count": 2}],
            "tempo": {"快节奏": 1, "慢节奏": 1, "中速": 1}, "avg_bpm": 100,
            "decades": {"1990s": 2, "2000s": 1},
        })

    def test_summary_limits_and_first_label(self):
        self.server.songs = [
            fixtures.song(str(i), f"风格{i}", artist=f"艺人{i}", year=1900 + 10 * (i % 10))
            for i in range(35)
        ]
        self.server.songs.extend([fixtures.song("a", "Ambient"), fixtures.song("b", "AMBIENT")])
        self.call("scan")
        summary = self.mix._library_summary()
        self.assertEqual(summary["top_tags"][0], {"tag": "Ambient", "count": 2})
        self.assertEqual(len(summary["top_tags"]), 30)
        self.assertEqual(len(summary["top_artists"]), 15)
        self.assertEqual(len(summary["decades"]), 6)
        self.assertNotIn("tempo", summary)
        self.assertNotIn("avg_bpm", summary)

    def test_quota_encrypted_cache_and_clear(self):
        cfg = config(daily=1)
        self.call("configure", **cfg)
        self.assertEqual(self.call("scan")["hotspots"], [])
        keywords = ["深夜轻电音", "治愈纯音乐"]
        with patch("nd_ai.post", return_value=fixtures.chat({"keywords": keywords})) as post:
            result = self.call("hotspots")
            with self.assertRaisesRegex(Access, "已达上限"):
                self.call("hotspots")
            post.assert_called_once()
        self.assertEqual(result["hotspots"], keywords)
        self.assertEqual(result["config"]["remaining"], 0)
        self.assertEqual(result["config"]["used"], 1)
        self.assertNotIn("secret", result["config"])
        envelope, = self.d.db.execute("SELECT envelope FROM mw_settings WHERE name='smart_hotspots'").fetchone()
        self.assertNotIn(keywords[0], envelope)
        with self.assertRaises(OSError):
            self.d.store.vault.open("b" * 32, "settings-smart_hotspots", envelope)
        saved = nd_mix.get_setting(self.d, "smart_hotspots")
        self.assertIsInstance(saved.pop("saved"), float)
        self.assertEqual(saved, {"keywords": keywords, "model": cfg["model"], "total": len(self.server.songs)})
        self.mix.reset()
        self.assertEqual(self.mix.hotspots_cache, [])
        self.assertEqual(self.call("scan")["hotspots"], keywords)
        self.call("page")["hotspots"].clear()
        self.assertEqual(self.call("page", query="no matches")["hotspots"], keywords)
        self.call("clear")
        self.assertEqual(self.mix.hotspots_cache, [])
        self.assertEqual(nd_mix.get_setting(self.d, "smart_hotspots"), {})
        self.assertEqual(self.call("scan")["hotspots"], [])

    def test_cache_sanitization_and_expiry(self):
        now = 1_800_000_000
        cutoff = now - nd_mix.CACHE_SECONDS
        keywords = ["  OST ", "ost", None, "a@b.org", "短", "长" * 13, "a\x00b", "/path", "https://x"]
        themes = [f"主题{i}" for i in range(10)]
        keywords += themes
        with patch("nd_mix.time.time", return_value=now):
            nd_mix.put_setting(self.d, "smart_hotspots", {"saved": cutoff, "keywords": keywords})
            self.assertEqual(self.call("scan")["hotspots"], ["OST"] + themes[:8])
            for stamp, values in ((cutoff - 1, keywords), ("invalid", keywords), (now, "非列表")):
                nd_mix.put_setting(self.d, "smart_hotspots", {"saved": stamp, "keywords": values})
                self.assertEqual(self.call("scan")["hotspots"], [])

    def test_hotspots_requires_configuration_and_songs(self):
        self.call("scan")
        with self.assertRaisesRegex(Access, "请先在 AI 设置中配置接口"):
            self.call("hotspots")
        self.call("configure", **config())
        self.server.songs = []
        self.call("scan")
        with self.assertRaisesRegex(Access, "当前曲库没有可用于整理热词的歌曲"):
            self.call("hotspots")
        self.assertEqual(self.call("info")["used"], 0)


class BatchWorkflow(unittest.TestCase):
    # Reuse the isolated destination, encrypted vault and fail-closed network fixture.
    setUp = fixtures.Workflow.setUp
    call = fixtures.Workflow.call

    def library(self, count, **options):
        self.call("configure", **config(**options))
        self.server.songs = [
            fixtures.song(str(i), title=f"歌{i}", artist=f"艺人{i}") for i in range(1, count + 1)
        ]
        self.call("scan")

    def prepare(self, web=None):
        return self.call("prepare", batch=True, scope="library", limit=2000, use_web=web)

    def test_manifest_and_info(self):
        manifest = fixtures.ROOT / "extensions/navidrome/manifest.json"
        self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["version"], "1.2.2")
        info = self.call("info")
        self.assertEqual(info["web_providers"], ["responses", "deepseek", "minimax", "minimax_cn"])
        self.assertEqual((info["enrich_batch"], info["enrich_web_batch"]), (25, 10))
        self.assertEqual(set(info["tag_labels"]), {"bpm", *nd_ai.TAGS})
        self.assertEqual(info["tag_labels"]["bpm"], "BPM / 节奏")

    def test_large_preview_and_quota(self):
        self.library(1001, daily=50)
        for web, count, size, requests in ((False, 1001, 25, 41), (True, 500, 10, 50)):
            plan = self.prepare(web)
            self.assertEqual(len(plan["tracks"]), 80)
            self.assertEqual((plan["total_tracks"], plan["batch_size"], plan["requests"]), (count, size, requests))
            self.assertEqual((plan["batch"], plan["use_web"]), (True, web))
            self.assertEqual(len(self.mix.approval[2]), count)
            self.assertEqual(self.mix.approval[3:], (True, web))
            self.assertNotIn("secret", plan["config"])
        self.assertEqual(self.call("info")["remaining"], 50)

    def test_scopes_and_legacy_approval(self):
        self.library(100, web=False)
        legacy = self.call("prepare", ids=["1"])
        self.assertEqual(set(legacy), {"token", "tracks", "requests", "config"})
        self.assertEqual(len(self.mix.approval), 3)
        plan = self.call("prepare", batch=True, ids=["2", "2", "1"], use_web=True)
        self.assertFalse(plan["use_web"])
        self.assertEqual([t["title"] for t in plan["tracks"]], ["歌2", "歌1"])
        ids = list(self.mix.rows)
        self.assertEqual(self.call("prepare", batch=True, ids=ids, limit=100)["total_tracks"], 100)
        for opts in ({"scope": "wrong"}, {"ids": ["expired"]}, {"ids": ids + ["1"]},
                     {"scope": "library", "limit": 2001}, {"scope": "ids"}):
            with self.assertRaises(Access):
                self.call("prepare", batch=True, **opts)
        with self.assertRaises(Access):
            self.call("prepare", ids=ids)

    def test_cancel_commits_completed_chunk_and_resumes(self):
        self.library(27)
        token = self.prepare(False)["token"]

        def finish_first(*args, **kwargs):
            self.engine.cancel.set()
            return fixtures.chat({"items": [{"id": i, "match": True, "bpm": 99} for i in range(1, 26)]})

        with patch("nd_ai.post", side_effect=finish_first) as post, self.assertRaises(InterruptedError):
            self.call("enrich", token=token)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["max_tokens"], 4096)
        self.engine.cancel.clear()
        self.assertEqual(self.call("scan")["cached"], 25)
        plan = self.prepare(False)
        self.assertEqual([t["title"] for t in plan["tracks"]], ["歌26", "歌27"])
        with patch("nd_ai.post", return_value=fixtures.chat({"items": [{"id": 1, "match": True, "bpm": 120}]})):
            result = self.call("enrich", token=plan["token"])
        self.assertEqual((result["added"], result["skipped"], result["error"]), (1, 1, ""))
        self.assertEqual(self.call("detail", song="26")["bpm"], 120)
        self.assertEqual(self.prepare(True)["total_tracks"], 27)

    def test_web_error_and_rescan_skip_verified_tracks(self):
        self.library(21, daily=3)
        self.engine.progress = Mock()
        token = self.prepare()["token"]
        items = [{"id": i, "match": True, "genre": ["Jazz"]} for i in range(1, 11)]
        first = {"output": [SEARCH], "output_text": json.dumps({"items": items})}
        with patch("nd_ai.post", side_effect=[first, Access("HTTP 429")]) as post:
            result = self.call("enrich", token=token)
        self.assertEqual((result["added"], result["skipped"], result["error"]), (10, 0, "HTTP 429"))
        self.assertEqual(post.call_count, 2)
        self.assertEqual(self.engine.progress.call_args.args[0]["detail"], "正在批量识别 10/21 首（第 2/3 批）…")
        self.assertEqual(self.call("scan")["cached"], 10)
        self.assertTrue(self.call("detail", song="1")["ai"]["web_used"])
        plan = self.prepare(True)
        self.assertEqual((plan["total_tracks"], plan["requests"], plan["tracks"][0]["title"]), (10, 1, "歌11"))
        with patch("nd_ai.post", return_value=first):
            self.call("enrich", token=plan["token"])
        with self.assertRaisesRegex(Access, "额度不足"):
            self.prepare(False)

    def test_deepseek_explicit_offline_then_web(self):
        self.library(30, provider="deepseek", daily=4)
        offline = self.prepare(False)
        self.assertEqual((offline["batch_size"], offline["requests"]), (25, 2))
        with patch("nd_ai.request_json", return_value=fixtures.chat({"items": []})) as http:
            self.assertEqual(self.call("enrich", token=offline["token"])["skipped"], 30)
        self.assertEqual(http.call_count, 2)
        self.assertTrue(all(c.args[0].endswith("/chat/completions") for c in http.call_args_list))
        web = self.prepare(True)
        self.assertEqual((web["total_tracks"], web["batch_size"], web["requests"]), (1, 1, 2))
        answer = dict(web["tracks"][0], match=True, bpm=110, source_ids=[1])
        with patch("nd_ai.request_json", side_effect=[fixtures.search(), fixtures.chat(answer)]):
            result = self.call("enrich", token=web["token"])
        self.assertEqual((result["added"], result["config"]["remaining"]), (1, 0))
        self.assertEqual(self.call("detail", song="1")["ai"]["sources"], [fixtures.URL])

    def test_safe_metadata_page_counts_and_bpm_sources(self):
        self.library(4)
        self.server.songs[0].update(bpm="110 bpm", genre="user@example.org")
        self.server.songs[3].update(artist="")
        page = self.call("scan")
        self.assertEqual((page["uncached"], page["with_bpm"]), (3, 1))
        items = [{"id": i, "match": True, "bpm": 81} for i in (1, 2)]
        with patch("nd_ai.post", return_value=fixtures.chat({"items": items})) as post:
            self.call("enrich", token=self.prepare(False)["token"])
        tracks = sent(post.call_args.args[1])
        self.assertEqual([r["id"] for r in tracks], [1, 2, 3])
        self.assertEqual(tracks[0]["bpm"], 110)
        self.assertNotIn("genre", tracks[0])
        self.assertEqual(tracks[1]["genre"], "Pop")
        page = self.call("page", query="slow")
        self.assertEqual((page["uncached"], page["with_bpm"], page["matches"]), (1, 2, 1))
        for sid, bpm, source in (("1", 110, "曲库标签"), ("2", 81, "AI 估算"), ("3", None, "")):
            detail = self.call("detail", song=sid)
            self.assertEqual((detail["bpm"], detail["bpm_source"]), (bpm, source))

    def test_partial_curate_preview_can_be_saved(self):
        self.library(3)
        first = fixtures.chat({"picks": [{"id": 2}, {"id": 1}]})
        with patch("nd_ai.CURATE_CHUNK", 2), patch(
            "nd_ai.post", side_effect=[first, Access("AI 服务响应超时")]
        ):
            plan = self.call("curate", text="驾驶", seeds=[], count=3, per_artist=1)
        self.assertEqual(plan["mode"], "curate")
        self.assertEqual(plan["warning"], "第 2/2 批中断（AI 服务响应超时），已保留前 1 批选歌结果。")
        ids = [song["id"] for song in plan["songs"]]
        self.assertEqual(ids, ["2", "1"])
        self.assertEqual(self.call("save", token=plan["token"], name="驾驶", ids=ids)["count"], 2)
        self.assertEqual(self.server.lists[0]["entry"], [{"id": "2"}, {"id": "1"}])

    def test_curate_optional_columns_priority_and_first_chunk_search(self):
        self.library(3)
        self.mix.rows["2"]["ai"] = {
            "bpm": 118, "sources": [], "tags": {
                "voice": ["女声"], "language": ["日语"], "scene": ["驾驶"], "energy": ["动感"],
                "mood": ["欢快", "动感"], "genre": ["Jazz", "/private", "Pop", "a@b.org"],
            },
        }
        self.mix.rows["3"]["ai"] = {"sources": [], "tags": {"mood": ["温柔"]}}
        first = {"output_text": '{"picks":[]}'}
        with patch("nd_ai.CURATE_CHUNK", 2), patch(
            "nd_ai.post", side_effect=[first, fixtures.chat({"picks": []})]
        ) as post:
            plan = self.call("curate", text="驾驶", seeds=[], count=3, per_artist=1, use_web=True)
        self.assertNotIn("warning", plan)
        web, chat = post.call_args_list
        self.assertTrue(web.args[2])
        self.assertFalse(chat.args[2])
        self.assertIn("web_search", web.args[1])
        self.assertEqual(sent(web.args[1])["tracks"], [
            "1|歌1|艺人1|2026|Pop", "2|歌2|艺人2|2026|Pop|BPM:118|Jazz/Pop/欢快/动感/驾驶/日语",
        ])
        self.assertEqual(sent(chat.args[1])["tracks"], ["3|歌3|艺人3|2026|Pop|温柔"])


class PlaylistWorkflow(unittest.TestCase):
    call = fixtures.Workflow.call

    def setUp(self):
        fixtures.Workflow.setUp(self)
        self.server.songs = [
            fixtures.song("c", title="C", path="missing/c.flac"),
            fixtures.song("a", title="A", path=r"/合成 专辑\.\a.flac", duration="12.7"),
            fixtures.song("b", title="B", path="", artist="", duration=None),
            fixtures.song("other", "Jazz", title="Other"),
        ]
        self.target = dict(id="0", owner="guest", name="原歌单", entry=[{"id": "b"}], songCount=1)
        self.server.lists = [self.target]
        self.call("scan")
        self.selection = self.preview()
        self.server.requests.clear()

    def preview(self):
        plan = self.call("preview", text="+Pop", seeds=[], count=10, per_artist=10)
        ids = [s["id"] for s in plan["songs"]]
        self.assertEqual(ids, ["a", "b", "c"])
        return dict(token=plan["token"], ids=ids)

    def test_local_path_never_enters_cache_key_or_ai_inputs(self):
        marker = "private-folder-048"
        song = fixtures.song(path=marker + "/local.flac")
        row = nd_mix.catalog_row(song, "1")
        self.assertEqual(row["rel_path"], song["path"])
        for path in (None, 123, [], "changed.flac"):
            other = nd_mix.catalog_row(dict(song, path=path), "1")
            self.assertEqual(other["rel_path"], path if isinstance(path, str) else "")
            self.assertEqual(other["signature"], row["signature"])
            self.assertEqual(nd_mix.signature(other), nd_mix.signature(row))

        self.call("configure", **config(web=False))
        self.server.songs = [song]
        outputs = [
            nd_mix.identity(row), nd_mix.brief(row), nd_mix.tag_map(row),
            self.call("scan"), self.mix._library_summary(), self.call("detail", song="x"),
        ]
        replies = [
            fixtures.chat({"match": False}), fixtures.chat({"items": []}),
            fixtures.chat({"picks": [{"id": 1}]}), fixtures.chat({"keywords": ["流行乐"]}),
        ]
        with patch("nd_ai.post", side_effect=replies) as post:
            for batch in (False, True):
                approval = self.call("prepare", ids=["x"], batch=batch)
                outputs.append(approval)
                self.call("enrich", token=approval["token"])
            outputs.append(self.call("curate", text="流行", seeds=[], count=1, per_artist=1))
            self.call("hotspots")
        self.assertEqual(post.call_count, 4)
        outputs.extend(call.args[1] for call in post.call_args_list)
        for output in outputs:
            self.assertNotIn("rel_path", str(output))
            self.assertNotIn(marker, str(output))

    def test_new_actions_require_current_connection(self):
        self.mix.owner = "another-connection"
        for action in ("playlists", "append", "export_m3u8"):
            with self.subTest(action=action), self.assertRaisesRegex(Access, "请先读取当前连接的曲库"):
                self.call(action)
        self.assertEqual(self.server.requests, [])

    def test_list_and_append_enforce_playlist_permissions(self):
        restricted = [
            {"readonly": True}, {"readOnly": True}, {"smart": True},
            {"rules": {"genre": "Pop"}}, {"owner": "someone-else"},
        ]
        self.server.lists.extend(dict(self.target, id=str(i), **delta) for i, delta in enumerate(restricted, 1))
        self.server.visible = False
        with self.assertRaisesRegex(Access, "曲库已失效"):
            self.call("playlists")
        with self.assertRaisesRegex(Access, "曲库已失效"):
            self.call("append", playlist="0", **self.selection)
        self.assertEqual(self.server.requests, [])
        self.server.visible = True
        self.assertEqual(self.call("playlists"), [
            {"id": "0", "name": "原歌单", "owner": "guest", "count": 1, "writable": True},
        ])
        self.server.lists.append(dict(self.target, id="wrong"))
        plan = self.mix.plan
        for i in range(1, len(self.server.lists)):
            with self.subTest(i=i), self.assertRaisesRegex(Access, "只能追加到自己拥有的普通歌单"):
                self.call("append", playlist=str(i), **self.selection)
        self.assertIs(self.mix.plan, plan)

    def test_append_deduplicates_in_preview_order_and_confirms_tail(self):
        self.target["entry"] += [None, {}, {"id": "existing"}]
        self.call("export_m3u8", **self.selection)
        request = self.server.request

        def update(method, **kwargs):
            if method != "updatePlaylist":
                return request(method, **kwargs)
            self.assertIsNone(self.mix.plan)
            self.server.requests.append((method, kwargs))
            self.server.lists[0] = dict(self.target, name="  已  更新 ", entry=[
                *self.target["entry"], *({"id": sid} for sid in kwargs["songIdToAdd"]),
            ])
            return {}

        with patch.object(self.server, "request", side_effect=update):
            result = self.call("append", playlist="0", **self.selection)
        self.assertEqual(result, {"name": "已 更新", "added": 2, "skipped": 1, "total": 4})
        self.assertEqual(self.server.requests, [
            ("search3", dict(query="", musicFolderId="1", songOffset=0, songCount=200, albumCount=0, artistCount=0)),
            ("getPlaylist", {"id": "0"}),
            ("updatePlaylist", {"playlistId": "0", "songIdToAdd": ["a", "c"]}),
            ("getPlaylist", {"id": "0"}),
        ])
        self.assertIsNone(self.mix.plan)
        with self.assertRaisesRegex(Access, "预览已失效"):
            self.call("append", playlist="0", **self.selection)

    def test_invalid_target_and_all_duplicates_keep_preview(self):
        plan = self.mix.plan
        for target in (None, 0, "", " \t"):
            with self.assertRaisesRegex(Access, "请选择有效的歌单"):
                self.call("append", playlist=target, **self.selection)
        self.assertEqual(self.server.requests, [])
        with self.assertRaisesRegex(Access, "预览中的歌曲已全部在该歌单中"):
            self.call("append", playlist="0", token=self.selection["token"], ids=["b"])
        self.assertIs(self.mix.plan, plan)
        self.assertEqual([method for method, _ in self.server.requests], ["search3", "getPlaylist"])

    def test_reject_invalid_preview_before_any_requests(self):
        plan = self.mix.plan
        for action, opts, message in (
            ("append", {"playlist": "0"}, "只能保存"),
            ("save", {"name": "新歌单"}, "只能保存"),
            ("export_m3u8", {}, "只能导出"),
        ):
            with self.subTest(action=action):
                with self.assertRaisesRegex(Access, "预览已失效"):
                    self.call(action, token="bad", ids=["a"], **opts)
                with patch("nd_mix.time.monotonic", return_value=plan[1] + 1):
                    with self.assertRaisesRegex(Access, "预览已失效"):
                        self.call(action, **self.selection, **opts)
                for ids in (None, [], "a", ("a",), [1], [{}], ["a", "a"], ["c", "a"], ["other"], ["invalid"]):
                    with self.subTest(ids=ids), self.assertRaisesRegex(Access, message):
                        self.call(action, token=self.selection["token"], ids=ids, **opts)
        del self.mix.rows["a"]
        with self.assertRaisesRegex(Access, "只能导出"):
            self.call("export_m3u8", **self.selection)
        self.assertIs(self.mix.plan, plan)
        self.assertEqual(self.server.requests, [])

    def test_append_rechecks_signature_filters_and_library_scope(self):
        plan = self.mix.plan
        for delta in ({"size": 102}, {"genre": "Rock"}, {"musicFolderId": "2"}, {"missing": True}):
            with self.subTest(delta=delta), patch.dict(self.server.songs[0], delta):
                with self.assertRaisesRegex(Access, "部分歌曲已变化或无法访问"):
                    self.call("append", playlist="0", **self.selection)
        self.assertTrue(all(method == "search3" for method, _ in self.server.requests))
        self.assertIs(self.mix.plan, plan)

    def test_append_pages_catalog_and_honors_cancel_before_write(self):
        self.server.songs[:0] = [fixtures.song(f"new-{i}") for i in range(200)]
        request = self.server.request
        plan = self.mix.plan

        def cancel_on_target(method, **kwargs):
            result = request(method, **kwargs)
            if method == "getPlaylist":
                self.engine.cancel.set()
            return result

        with patch.object(self.server, "request", side_effect=cancel_on_target), self.assertRaises(InterruptedError):
            self.call("append", playlist="0", **self.selection)
        self.assertEqual([kw["songOffset"] for method, kw in self.server.requests if method == "search3"], [0, 200])
        self.assertEqual(self.server.requests[-1], ("getPlaylist", {"id": "0"}))
        self.assertIs(self.mix.plan, plan)

    def test_ambiguous_append_consumes_preview(self):
        saved = dict(self.target, entry=[{"id": "b"}, {"id": "a"}, {"id": "c"}])
        for reply in (
            {"playlist": dict(saved, entry=[])}, {"playlist": dict(saved, entry=saved["entry"][::-1])},
            {"playlist": dict(saved, owner="other")}, {"playlist": dict(saved, id="other")},
            {"playlist": None}, {}, OSError("lost reply"),
        ):
            selection = self.preview()
            responses = [{"searchResult3": {"song": self.server.songs}}, {"playlist": self.target}, {}, reply]
            with self.subTest(reply=reply), patch.object(self.server, "request", side_effect=responses) as request:
                with self.assertRaisesRegex(Access, "追加结果未能确认，请先查看服务器歌单，避免重复追加"):
                    self.call("append", playlist="0", **selection)
                self.assertEqual(request.call_args_list[2].args, ("updatePlaylist",))
                self.assertIsNone(self.mix.plan)
                with self.assertRaisesRegex(Access, "预览已失效"):
                    self.call("append", playlist="0", **selection)
                self.assertEqual(request.call_count, 4)

    def test_repeat_offline_export_then_save(self):
        plan = self.mix.plan
        self.server.visible = False
        for _ in range(2):
            result = self.call("export_m3u8", name="  晚间歌单  ", **self.selection)
            self.assertEqual(result, {
                "count": 3, "local_paths": 0, "relative_paths": 2, "fallback_paths": 1,
                "content": "#EXTM3U\n#PLAYLIST:晚间歌单\n#EXTINF:13,虚构艺人 - A\n合成 专辑/a.flac\n"
                           "#EXTINF:-1,B\nB\n#EXTINF:180,虚构艺人 - C\nmissing/c.flac\n",
            })
        self.assertIs(self.mix.plan, plan)
        self.assertEqual(self.server.requests, [])
        self.server.visible = True
        with self.assertRaisesRegex(Access, "已存在同名歌单"):
            self.call("save", name="原歌单", **self.selection)
        self.assertIs(self.mix.plan, plan)
        self.server.songs[0]["path"] = "renamed.flac"
        self.assertEqual(self.call("save", name="新歌单", **self.selection), {"name": "新歌单", "count": 3})

    def test_export_local_file_via_profile_and_sync_setting(self):
        track = self.db_path.with_suffix(".合成 音频.flac")
        track.touch(exist_ok=False)
        self.addCleanup(track.unlink)
        self.server.songs[1]["path"] = track.name
        self.call("scan")
        selection = self.preview()
        root = str(track.parent)
        for profile, sync, local in ((root, "", True), ("", root, True), (str(track), root, False)):
            with self.subTest(profile=profile, sync=sync):
                self.d.profile["root"] = profile
                nd_mix.put_setting(self.d, "sync", {"local": sync})
                result = self.call("export_m3u8", **selection)
                self.assertEqual(result["local_paths"], int(local))
                self.assertEqual(result["relative_paths"], 2 - int(local))
                self.assertEqual(result["fallback_paths"], 1)
                self.assertEqual(result["content"].splitlines()[2], str(track.resolve()) if local else track.name)
                self.assertTrue(result["content"].endswith("\nmissing/c.flac\n"))

    def test_export_does_not_emit_resolved_file_outside_root(self):
        # Simulate a junction without requiring Windows symlink privileges.
        root = fixtures.ROOT
        self.d.profile["root"] = str(root)
        with patch("nd_mix.Path.resolve", side_effect=[root, self.db_path]):
            result = self.call("export_m3u8", token=self.selection["token"], ids=["a"])
        self.assertEqual((result["local_paths"], result["relative_paths"]), (0, 1))
        self.assertEqual(result["content"].splitlines()[-1], "合成 专辑/a.flac")

    def test_export_unsafe_paths_and_control_characters(self):
        row = self.mix.rows["a"]
        row.update(artist="A\r\nB", title="C\x00D/E\\F\n#EXTINF", duration="-3")
        for raw in (
            "", None, "../private", r"dir\..\private", r"C:\private", "C:private", "/C:/private",
            "//server/share", r"\\server\share", "https://example.invalid", "./file:private",
            "a\r\n#EXTINF:99", "a\x00b", "a\u2028b",
        ):
            with self.subTest(path=raw):
                row["rel_path"] = raw
                result = self.call("export_m3u8", token=self.selection["token"], ids=["a"], name="夜\r\n晚\x00歌单")
                self.assertEqual(result, {
                    "count": 1, "local_paths": 0, "relative_paths": 0, "fallback_paths": 1,
                    "content": "#EXTM3U\n#PLAYLIST:夜 晚 歌单\n#EXTINF:-1,A B - C D/E\\F #EXTINF\n"
                               "A B - C D-E-F #EXTINF\n",
                })

    def test_export_optional_header_and_duration_bounds(self):
        args = dict(token=self.selection["token"], ids=["b"])
        for name in (None, 1, " \r\n\x00"):
            result = self.call("export_m3u8", name=name, **args)
            self.assertEqual(result["content"], "#EXTM3U\n#EXTINF:-1,B\nB\n")
        for duration, expected in (("0", 0), ("nan", -1), ("inf", -1), ("invalid", -1)):
            self.mix.rows["b"].update(duration=duration, rel_path="#song.flac")
            result = self.call("export_m3u8", name="夜" * 130, **args)
            self.assertEqual(result["content"].splitlines(), [
                "#EXTM3U", "#PLAYLIST:" + "夜" * 120, f"#EXTINF:{expected},B", "./#song.flac",
            ])


if __name__ == "__main__":
    unittest.main()
