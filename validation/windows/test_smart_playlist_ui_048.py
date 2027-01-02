"""Offline SmartPage checks using real Tk widgets and a mocked component."""

import sys
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import NamedTemporaryFile
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from extension_tools_ui import Tools
from smart_playlist_ui import PROVIDERS, SmartPage


def widgets(parent, kind):
    for child in parent.winfo_children():
        if isinstance(child, kind):
            yield child
        yield from widgets(child, kind)


def control(parent, kind, text=""):
    return next(w for w in widgets(parent, kind) if not text or text in w.cget("text"))


class SmartPageTests(unittest.TestCase):
    def setUp(self):
        root = self.root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("960x660+10000+10000")
        tools = self.tools = Tools.__new__(Tools)
        tools.top, tools.busy, tools.closed = root, False, False
        tools.px = lambda *args: args[0] if len(args) == 1 else args
        tools.status, tools.request = Mock(), Mock()
        tools.center = SimpleNamespace(app=SimpleNamespace(
            size_window=lambda dlg, w, h, minimum: dlg.geometry(f"{w}x{h}+10000+10000")
        ))
        tools.tabs = ttk.Notebook(root)
        tools.tabs.pack(fill="both", expand=True)
        page = ttk.Frame(tools.tabs)
        tools.tabs.add(page, text="智能歌单")
        self.ui = SmartPage(tools, page)
        self.cfg = dict(
            configured=True, provider="minimax_cn", web=True, model="fixture",
            base="https://example.invalid/v1", remaining=42, used=0,
        )
        self.catalog = dict(
            config=self.cfg, total=1013, cached=12, partial=False,
            groups=["流行", "摇滚", "古典", "爵士", "民谣", "电子", "其他"],
            songs=[
                dict(id=sid, title="合成" + sid, artist="艺人", album="专辑", tags="", source="曲库")
                for sid in ("A", "B", "C")
            ],
        )
        self.ui.loaded(self.catalog)
        root.update()

    def modal(self, title):
        self.root.update()
        dlg = self.root.grab_current()
        self.assertIsInstance(dlg, tk.Toplevel)
        self.assertEqual(dlg.title(), title)
        return dlg

    def batch(self):
        self.ui.batch_enrich_button.invoke()
        dlg = self.modal("批量识别曲库特征")
        return dlg, control(dlg, ttk.Spinbox), control(dlg, ttk.Checkbutton, "启用联网搜索")

    def check_estimate(self, dlg, size, requests):
        label = control(dlg, ttk.Label, "预计消耗")
        self.assertEqual(
            label.cget("text").splitlines()[0],
            f"约 {size} 首/批 · 预计消耗 {requests} 次请求 · 今日剩余 42 次",
        )

    def test_header_layout_and_summary(self):
        ui = self.ui
        self.assertIs(ui.batch_enrich_button.master, ui.read_button.master)
        self.assertEqual(ui.batch_enrich_button.cget("text"), "批量识别曲库…")
        self.assertTrue(ui.batch_enrich_button.winfo_ismapped())
        self.assertEqual(tuple(ui.tree["columns"]), ("title", "artist", "tags", "reason"))
        self.assertIs(ui.hotspots_button.master, ui.chips.master)
        self.assertEqual(ui.hotspots_button.cget("text"), "AI 整理热词")
        self.assertEqual(len(ui.chips.winfo_children()), 9)
        self.assertEqual(
            [b.cget("text") for b in ui.chips.winfo_children()],
            ["春节喜庆", "开车动感", "深夜放松", *self.catalog["groups"][:6]],
        )
        self.assertFalse(ui.advanced_frame.winfo_manager())
        self.assertIn("120 BPM", ui.hint.cget("text"))
        base = "   曲库 1013 首  ·  AI 缓存 12 首"
        self.assertEqual(ui.summary.cget("text"), base)
        ui.loaded(dict(self.catalog, with_bpm=0))
        self.assertEqual(ui.summary.cget("text"), base)
        ui.loaded(dict(self.catalog, with_bpm=37, partial=True))
        self.assertEqual(ui.summary.cget("text"), base + "  ·  含 BPM 37 首  ·  仅读取了部分曲目")

    def test_loaded_hotspots_replace_examples_and_fill_prompt(self):
        ui = self.ui
        terms = ["燃系二次元", "游戏原声", "深夜轻电音"]
        ui.loaded(dict(self.catalog, hotspots=terms))
        chips = ui.chips.winfo_children()
        self.assertEqual([b.cget("text") for b in chips], terms)
        self.assertEqual(ui.hotspots_button.cget("text"), "刷新 AI 热词")
        for chip, term in zip(chips, terms):
            chip.invoke()
            self.assertEqual(ui.prompt.get(), term)
        self.tools.request.assert_not_called()

    def test_hotspots_filter_limit_and_preserve_full_prompt(self):
        ui = self.ui
        term = "适合深夜独自开车的轻电音"
        others = [f"热词{i}" for i in range(9)]
        ui.set_chips([], [None, " ", f" {term} ", term, *others])
        chips = ui.chips.winfo_children()
        self.assertEqual([b.cget("text") for b in chips], [term[:9] + "…", *others[:8]])
        chips[0].invoke()
        self.assertEqual(ui.prompt.get(), term)
        ui.set_chips(self.catalog["groups"], ["", None])
        self.assertEqual(len(ui.chips.winfo_children()), 9)
        self.assertEqual(ui.hotspots_button.cget("text"), "AI 整理热词")

    @patch("smart_playlist_ui.messagebox.askyesno")
    def test_hotspots_guards(self, ask):
        ui = self.ui
        self.tools.status.reset_mock()
        self.tools.busy = True
        ui.generate_hotspots()
        self.tools.status.assert_not_called()
        self.tools.busy = False
        ui.catalog = None
        ui.generate_hotspots()
        self.tools.status.assert_called_once_with("请先读取曲库。", True)
        self.tools.request.assert_not_called()
        ui.catalog = self.catalog
        ui.set_config({"configured": False})
        ui.generate_hotspots()
        self.tools.request.assert_called_once_with("mix", ui.settings, action="info", can_cancel=False)
        ask.assert_not_called()

    @patch("smart_playlist_ui.messagebox.askyesno", return_value=False)
    def test_hotspots_consent_and_result(self, ask):
        ui = self.ui
        ui.hotspots_button.invoke()
        ask.assert_called_once_with(
            "AI 整理曲库热词",
            "MiniMax 国内站 · fixture\nhttps://example.invalid/v1\n\n"
            "将汇总当前曲库（1013 首）的高频流派、已识别特征、艺人与节奏统计，"
            "调用 1 次 AI 生成动态热词芯片。\n"
            "仅发送高频统计词，不发送完整歌单、音频或文件路径。继续吗？",
            parent=self.root, default="no",
        )
        self.tools.status.assert_called_with("已取消整理热词。")
        self.tools.request.assert_not_called()
        ask.return_value = True
        ui.hotspots_button.invoke()
        self.tools.request.assert_called_once_with(
            "mix", ui.hotspots_ready, action="hotspots", can_cancel=True, on_failure=ui.refresh_after_error,
        )
        ready = self.tools.request.call_args.args[1]
        with self.assertRaisesRegex(ValueError, "^invalid hotspots$"):
            ready([])
        terms = ["游戏原声", "轻快钢琴"]
        ready(dict(hotspots=terms, config=dict(self.cfg, remaining=41)))
        self.assertEqual(ui.config["remaining"], 41)
        self.assertEqual(ui.catalog["hotspots"], terms)
        self.assertEqual([b.cget("text") for b in ui.chips.winfo_children()], terms)
        self.assertEqual(ui.hotspots_button.cget("text"), "刷新 AI 热词")
        self.tools.status.assert_called_with("已根据曲库高频特征生成 2 个动态热词，点击即可填入搜索。")

    def test_scan_and_clear_reset_hotspots(self):
        ui = self.ui
        for action in ("scan", "clear"):
            with self.subTest(action=action):
                ui.loaded(dict(self.catalog, hotspots=["游戏原声"]))
                if action == "scan":
                    ui.scan()
                else:
                    ui.settings(self.cfg)
                    dlg = self.modal("智能歌单 · AI 设置")
                    with patch("smart_playlist_ui.messagebox.askyesno", return_value=True):
                        control(dlg, ttk.Button, "清除缓存").invoke()
                    self.assertEqual(self.tools.request.call_args.kwargs["action"], "clear")
                    self.tools.request.call_args.args[1]({})
                self.assertIsNone(ui.catalog)
                self.assertEqual(ui.hotspots_button.cget("text"), "AI 整理热词")
                self.assertEqual([b.cget("text") for b in ui.chips.winfo_children()], ["春节喜庆", "开车动感", "深夜放松"])

    def test_enriched_hotspots_reminder_only_after_successful_additions(self):
        for added, error, remind in ((2, "", True), (0, "", False), (1, "请求失败", False)):
            with self.subTest(added=added, error=error):
                self.ui.enriched(dict(config=self.cfg, added=added, skipped=1, error=error))
                self.tools.request.call_args.args[1](self.catalog)
                notice = f"已识别 {added} 首，依据不足 1 首。{error}"
                if remind:
                    notice += " 可点「AI 整理热词」更新曲库热词。"
                self.tools.status.assert_called_with(notice, bool(error))

    def test_settings_web_providers_and_minimax_hint(self):
        for overrides in ({}, {"web_providers": ["gemini", "minimax"]}):
            with self.subTest(overrides=overrides):
                self.ui.settings(dict(self.cfg, **overrides))
                dlg = self.modal("智能歌单 · AI 设置")
                provider = control(dlg, ttk.Combobox)
                allow = control(dlg, ttk.Checkbutton, "联网检索")
                enabled = overrides.get("web_providers", ["minimax_cn", "minimax", "responses", "deepseek"])
                for code in PROVIDERS:
                    provider.current(list(PROVIDERS).index(code))
                    provider.event_generate("<<ComboboxSelected>>")
                    self.assertEqual(allow.instate(["!disabled"]), code in enabled, code)
                    self.assertEqual(allow.instate(["selected"]), code == "minimax_cn" and code in enabled)
                    if code in ("minimax", "minimax_cn"):
                        hint = control(dlg, ttk.Label, "MiniMax Responses API").cget("text")
                        self.assertIn("web_search", hint)
                        self.assertIn("低思考深度", hint)
                        self.assertIn("MiniMax-M4-Highspeed", hint)
                        self.assertIn("批量识别曲库时可单独勾选是否联网", hint)
                        self.assertTrue(hint.endswith(" 缓存保留 90 天，可随时清除。"))
                control(dlg, ttk.Button, "取消").invoke()

    def test_batch_library_estimate_validation_and_start(self):
        dlg, limit, web = self.batch()
        self.assertTrue(control(dlg, ttk.Radiobutton, "未标记").instate(["selected"]))
        self.assertTrue(control(dlg, ttk.Radiobutton, "选中").instate(["disabled"]))
        self.assertTrue(control(dlg, ttk.Label, "未识别 1001 首").winfo_ismapped())
        self.assertEqual(limit.get(), "250")
        self.assertTrue(web.instate(["!disabled", "!selected"]))
        self.check_estimate(dlg, 25, 10)
        start = control(dlg, ttk.Button, "开始识别")
        for invalid in ("", "0", "2001", "abc"):
            limit.set(invalid)
            start.invoke()
            self.assertTrue(control(dlg, ttk.Label, "请输入 1 至 2000 的整数").winfo_ismapped())
            self.tools.request.assert_not_called()
        limit.set("51")
        self.check_estimate(dlg, 25, 3)
        web.invoke()
        self.check_estimate(dlg, 10, 6)
        limit.set("2000")
        self.check_estimate(dlg, 10, 101)
        start.invoke()
        self.assertFalse(dlg.winfo_exists())
        self.check_batch_request("library", [], 2000, True)

    def check_batch_request(self, scope, ids, limit, use_web):
        ui, request = self.ui, self.tools.request
        request.assert_called_once_with(
            "mix", ui.run_prepared_batch, action="prepare", can_cancel=False,
            ids=ids, limit=limit, batch=True, scope=scope, use_web=use_web, on_failure=ui.refresh_after_error,
        )
        prepared = request.call_args.args[1]
        request.reset_mock()
        with patch.object(ui, "dialog") as dialog, patch("smart_playlist_ui.messagebox.askyesno") as ask:
            prepared({"config": dict(ui.config, remaining=41), "token": "fixture-token"})
            dialog.assert_not_called()
            ask.assert_not_called()
        self.assertEqual(ui.config["remaining"], 41)
        request.assert_called_once_with(
            "mix", ui.enriched, action="enrich", can_cancel=True,
            token="fixture-token", on_failure=ui.refresh_after_error,
        )

    def test_batch_deepseek_selected_tracks(self):
        self.ui.set_config(dict(self.cfg, provider="deepseek"))
        self.ui.tree.selection_set("0", "2")
        dlg, limit, web = self.batch()
        limit.set("26")
        self.check_estimate(dlg, 25, 2)
        web.invoke()
        self.check_estimate(dlg, 1, 52)
        control(dlg, ttk.Radiobutton, "选中").invoke()
        self.check_estimate(dlg, 1, 4)
        control(dlg, ttk.Button, "开始识别").invoke()
        self.check_batch_request("ids", ["A", "C"], 26, True)

    def test_batch_web_disabled_and_configured_batch_size(self):
        cfg = dict(self.cfg, web=False, enrich_batch=7)
        self.ui.loaded(dict(self.catalog, config=cfg, uncached=16))
        dlg, limit, web = self.batch()
        self.assertTrue(web.instate(["disabled", "!selected"]))
        self.assertEqual(limit.get(), "16")
        self.check_estimate(dlg, 7, 3)
        control(dlg, ttk.Button, "开始识别").invoke()
        self.check_batch_request("library", [], 16, False)

    def test_batch_guards(self):
        ui = self.ui
        self.tools.busy = True
        ui.batch_identify()
        self.tools.busy = False
        ui.plan = {"songs": []}
        ui.batch_identify()
        self.assertIsNone(self.root.grab_current())
        ui.plan = None
        ui.catalog = None
        ui.batch_identify()
        self.tools.status.assert_called_with("请先读取曲库。", True)
        self.tools.request.assert_not_called()
        ui.catalog = self.catalog
        ui.set_config({"configured": False})
        ui.batch_identify()
        self.tools.request.assert_called_once_with("mix", ui.settings, action="info", can_cancel=False)

    def test_single_identification_still_requires_confirmation(self):
        ui = self.ui
        ui.identify_one("1")
        self.tools.request.assert_called_once_with(
            "mix", ui.confirm, action="prepare", can_cancel=False, ids=["B"], limit=10,
        )
        self.tools.request.call_args.args[1](
            dict(config=self.cfg, requests=1, tracks=[ui.visible[1]], token="single")
        )
        dlg = self.modal("确认发送曲目资料")
        self.assertEqual(self.tools.request.call_count, 1)
        control(dlg, ttk.Button, "确认发送").invoke()
        self.tools.request.assert_called_with(
            "mix", ui.enriched, action="enrich", can_cancel=True, token="single", on_failure=ui.refresh_after_error,
        )

    def test_detail_bpm_and_dynamic_labels(self):
        self.ui.set_config(dict(self.cfg, tag_labels={"genre": "曲风", "custom": "补充"}))
        for bpm, source in ((128, "曲库标签"), (96, "AI 估算")):
            with self.subTest(bpm=bpm):
                self.ui.detail(dict(
                    self.ui.visible[0], native=[], bpm=bpm, bpm_source=source,
                    curated={"reason": "合适", "model": "fixture"},
                    ai={"tags": {"genre": ["流行"], "custom": ["轻快"], "bpm": ["重复"]}},
                ))
                dlg = self.modal("特征与出处")
                text = control(dlg, tk.Text).get("1.0", "end")
                self.assertIn(f"推荐理由    合适  ·  fixture\nBPM    {bpm}（{source}）\n曲库标签", text)
                self.assertEqual(text.count("BPM"), 1)
                self.assertNotIn("重复", text)
                self.assertIn("曲风    流行", text)
                self.assertIn("补充    轻快", text)
                control(dlg, ttk.Button, "关闭").invoke()

    def test_request_surfaces_callback_error(self):
        tools = self.tools
        tools.key = "fixture"
        tools.cancel = ttk.Button(self.root)
        tools.center.call = Mock(return_value=True)
        callback = Mock(side_effect=RuntimeError("private detail"))
        Tools.request(tools, "mix", callback, can_cancel=True)
        succeeded = tools.center.call.call_args.args[1]
        succeeded({"songs": []})
        callback.assert_called_once_with({"songs": []})
        tools.status.assert_called_with("界面更新失败（RuntimeError），请重试。", True)
        self.assertFalse(tools.busy)
        self.assertTrue(tools.cancel.instate(["disabled"]))

    def test_preview_declined(self):
        self.ui.set_prompt("快节奏")
        for mode, title in ((0, "确认智能生成"), (2, "确认理解歌单描述")):
            with self.subTest(title=title):
                self.ui.mode.current(mode)
                self.tools.status.reset_mock()
                with patch("smart_playlist_ui.messagebox.askyesno", return_value=False) as ask:
                    self.ui.preview()
                self.assertEqual(ask.call_args.args[0], title)
                self.tools.status.assert_called_once_with("已取消智能生成。")
                self.tools.request.assert_not_called()

    def test_generated_without_config_or_rules(self):
        ui = self.ui
        songs = [dict(ui.visible[0], reason="快节奏")]
        with patch.object(ui.results, "lift", wraps=ui.results.lift) as lift:
            ui.generated(dict(count=2, per_artist=2, songs=songs))
            lift.assert_called_once_with()
        self.assertIs(ui.config, self.cfg)
        self.assertEqual(ui.visible, songs)
        self.assertEqual(ui.hint.cget("text"), "按参考曲的共有特征选歌。")
        self.tools.status.assert_called_with(
            "比目标少 1 首，可放宽条件或补充曲目特征。双击查看特征和出处。确认新建或追加前不会写入服务器。"
        )
        ui.generated(dict(count=1, per_artist=2, songs=songs, config=None, rules={"prefer": ["快节奏"]}))
        self.assertEqual(ui.hint.cget("text"), "偏好 快节奏")

    def test_generated_rejects_non_dict(self):
        with self.assertRaisesRegex(ValueError, "^invalid plan$"):
            self.ui.generated([])
        self.assertIsNone(self.ui.plan)

    def preview_plan(self):
        songs = [dict(self.catalog["songs"][i], reason="快节奏") for i in (2, 0, 1)]
        plan = dict(token="preview-token", count=3, per_artist=2, songs=songs)
        self.ui.generated(plan)
        self.root.update()
        return plan

    def test_preview_toolbar_order(self):
        self.preview_plan()
        ui = self.ui
        controls = [
            control(ui.results, ttk.Button, "曲库列表"), ui.outcome, control(ui.results, ttk.Button, "移出"),
            ui.export_button, ui.append_button, ui.save_button,
        ]
        self.assertEqual([w.cget("text") for w in controls[-3:]], ["导出 M3U8…", "追加到歌单…", "新建歌单…"])
        self.assertEqual(ui.save_button.cget("style"), "Accent.TButton")
        for widget in controls:
            self.assertIs(widget.master, ui.results)
            self.assertTrue(widget.winfo_ismapped())
            self.assertGreaterEqual(widget.winfo_width(), widget.winfo_reqwidth())
        for left, right in zip(controls, controls[1:] + [ui.advanced_button]):
            self.assertLessEqual(left.winfo_rootx() + left.winfo_width(), right.winfo_rootx())

    @patch("smart_playlist_ui.filedialog.asksaveasfilename", return_value="")
    def test_preview_action_guards(self, save_as):
        ui = self.ui
        ui.append_to_playlist()
        ui.export_m3u8()
        self.preview_plan()
        self.tools.busy = True
        ui.append_to_playlist()
        ui.export_m3u8()
        self.tools.busy = False
        ui.tree.selection_set(*ui.tree.get_children())
        ui.remove()
        ui.append_to_playlist()
        self.tools.status.assert_called_with("没有可追加的歌曲。", True)
        ui.export_m3u8()
        self.tools.status.assert_called_with("没有可导出的歌曲。", True)
        save_as.assert_not_called()
        self.tools.request.assert_not_called()

    def test_append_no_writable_playlists(self):
        self.preview_plan()
        self.ui.append_button.invoke()
        self.tools.request.assert_called_once_with(
            "mix", self.ui.choose_append_target, action="playlists", can_cancel=False,
        )
        choose = self.tools.request.call_args.args[1]
        with self.assertRaisesRegex(ValueError, "^invalid playlists$"):
            choose({})
        choose([])
        self.tools.status.assert_called_with("当前没有可写入的自建普通歌单，请先点「新建歌单…」。", True)
        self.assertIsNone(self.root.grab_current())

    @patch("smart_playlist_ui.messagebox.askyesno")
    def test_append_selected_playlist_in_preview_order(self, ask):
        ui = self.ui
        self.tools.profile = {"label": "测试曲库"}
        self.preview_plan()
        ui.tree.selection_set("1")
        ui.remove()
        ui.append_button.invoke()
        self.tools.request.call_args.args[1]([dict(id="one", name="晨间"), dict(id="two", name="夜晚", count=9)])
        dlg = self.modal("追加到已有歌单")
        combo = control(dlg, ttk.Combobox)
        self.assertTrue(combo.instate(["readonly"]))
        self.assertEqual(tuple(combo["values"]), ("晨间（0 首）", "夜晚（9 首）"))
        self.assertEqual(combo.current(), 0)
        combo.current(1)
        ask.side_effect = lambda *args, **kwargs: not dlg.winfo_exists()
        self.tools.request.reset_mock()
        control(dlg, ttk.Button, "追加到所选歌单").invoke()
        ask.assert_called_once_with(
            "确认追加歌曲", "向「测试曲库」的「夜晚」追加 2 首预览歌曲？\n重复歌曲会自动跳过，保留当前预览顺序。",
            parent=self.root, default="no",
        )
        done = self.tools.request.call_args.args[1]
        self.tools.request.assert_called_once_with(
            "mix", done, action="append", can_cancel=False, token="preview-token", playlist="two", ids=["C", "B"],
        )
        done(dict(name="夜晚", added=1, skipped=1, total=10))
        self.assertIsNone(ui.plan)
        self.assertEqual(ui.visible, self.catalog["songs"])
        self.tools.status.assert_called_with("已向「夜晚」追加 1 首（跳过重复 1 首），现共 10 首。")

    @patch("smart_playlist_ui.messagebox.askyesno", return_value=False)
    def test_append_cancel_and_decline_preserve_preview(self, ask):
        self.tools.profile = {"label": "测试曲库"}
        plan = self.preview_plan()
        for action in ("取消", "追加到所选歌单"):
            self.ui.choose_append_target([dict(id="one", name="晨间")])
            dlg = self.modal("追加到已有歌单")
            control(dlg, ttk.Button, action).invoke()
            self.assertFalse(dlg.winfo_exists())
            self.assertIs(self.ui.plan, plan)
        ask.assert_called_once()
        self.tools.request.assert_not_called()

    @patch("smart_playlist_ui.filedialog.asksaveasfilename")
    def test_export_m3u8_bytes_and_path_counts(self, save_as):
        ui = self.ui
        plan = self.preview_plan()
        ui.set_prompt('  夜<星>:"/\\|?*\x01   轻音乐...  ')
        with NamedTemporaryFile(prefix="试听 清单", suffix=".m3u8", delete_on_close=False) as output:
            output.close()
            target = Path(output.name)
            save_as.return_value = str(target)
            ui.export_button.invoke()
            save_as.assert_called_once_with(
                title="导出 M3U8 歌单", initialfile="夜星 轻音乐.m3u8", defaultextension=".m3u8",
                filetypes=[("M3U8 歌单", "*.m3u8"), ("所有文件", "*.*")], parent=self.root,
            )
            done = self.tools.request.call_args.args[1]
            self.tools.request.assert_called_once_with(
                "mix", done, action="export_m3u8", can_cancel=False, token="preview-token",
                ids=["C", "A", "B"], name="夜星 轻音乐",
            )
            self.assertEqual(target.read_bytes(), b"")
            content = "#EXTM3U\nD:/音乐/合成C.flac\n专辑/合成A.flac\n合成B.flac\n"
            done(dict(content=content, count=3, local_paths=1, relative_paths=1, fallback_paths=1))
            self.assertEqual(target.read_bytes(), content.encode("utf-8"))
            self.assertIs(ui.plan, plan)
            self.tools.status.assert_called_with(
                f"已导出 3 首至 {target.name}（本机路径 1 首，相对路径 1 首，回退名称 1 首）。"
            )

    @patch("smart_playlist_ui.filedialog.asksaveasfilename", return_value="测试.m3u8")
    def test_export_omits_zero_path_counts(self, save_as):
        self.preview_plan()
        with patch.object(Path, "write_text"):
            for relative, note in ((3, "（相对路径 3 首）"), (0, "")):
                self.ui.export_m3u8()
                done = self.tools.request.call_args.args[1]
                done(dict(content="#EXTM3U\n", count=3, local_paths=0, relative_paths=relative, fallback_paths=0))
                self.tools.status.assert_called_with(f"已导出 3 首至 测试.m3u8{note}。")

    @patch("smart_playlist_ui.filedialog.asksaveasfilename", return_value="")
    def test_export_cancel_and_default_filename(self, save_as):
        plan = self.preview_plan()
        for prompt, stem in [(" ?*... ", "智能歌单"), ("歌" * 41, "歌" * 40), ("歌" * 39 + ".长", "歌" * 39)]:
            self.ui.set_prompt(prompt)
            self.ui.export_m3u8()
            self.assertEqual(save_as.call_args.kwargs["initialfile"], stem + ".m3u8")
        self.tools.request.assert_not_called()
        self.assertIs(self.ui.plan, plan)

    @patch("smart_playlist_ui.filedialog.asksaveasfilename", return_value="测试.m3u8")
    def test_export_invalid_response_and_write_failure(self, save_as):
        plan = self.preview_plan()
        self.ui.export_m3u8()
        done = self.tools.request.call_args.args[1]
        with patch.object(Path, "write_text", side_effect=OSError("只读")) as write:
            for invalid in (None, {}, {"content": b"bytes"}):
                with self.assertRaisesRegex(ValueError, "^invalid m3u8$"):
                    done(invalid)
            write.assert_not_called()
            done(dict(content="#EXTM3U\n", count=3))
            self.tools.status.assert_called_with("导出失败：只读", True)
        self.assertIs(self.ui.plan, plan)

    def test_generated_partial_curation_warning(self):
        ui = self.ui
        warning = "部分批次未完成，仅展示已选曲目。"
        songs = [dict(row, reason="快节奏") for row in ui.visible[:2]]
        ui.generated(dict(
            mode="curate", count=10, per_artist=2, songs=songs, warning=warning,
            config=dict(self.cfg, remaining=40), rules={"prefer": None},
        ))
        self.root.update()
        self.assertEqual(ui.config["remaining"], 40)
        self.assertTrue(ui.results.winfo_ismapped())
        self.assertTrue(ui.save_button.winfo_ismapped())
        self.assertEqual(ui.visible, songs)
        self.tools.status.assert_called_with(warning, True)

    def test_preview_chunk_default_and_save_actions(self):
        ui = self.ui
        ui.set_prompt("快节奏")
        with patch("smart_playlist_ui.messagebox.askyesno", return_value=True) as ask:
            ui.preview()
            self.assertIn("预计调用 5 次", ask.call_args.args[1])
        self.tools.request.call_args.args[1](dict(
            config=self.cfg, mode="curate", count=1, per_artist=2,
            rules={"prefer": ["快节奏"]}, songs=[dict(ui.visible[0], reason="快节奏")],
        ))
        self.root.update()
        self.assertTrue(ui.save_button.winfo_ismapped())
        self.assertEqual(ui.save_button.cget("text"), "新建歌单…")
        with patch.object(ui.tree, "identify_row", return_value="0"), patch.object(ui.menu, "tk_popup"):
            ui.context_menu(SimpleNamespace(y=20, x_root=30, y_root=40))
        self.assertEqual(ui.menu.index("新建歌单…"), ui.menu.index("移出预览") + 1)
        ui.menu.invoke("追加到已有歌单…")
        self.tools.request.assert_called_with("mix", ui.choose_append_target, action="playlists", can_cancel=False)
        with patch("smart_playlist_ui.filedialog.asksaveasfilename", return_value="") as save_as:
            ui.menu.invoke("导出 M3U8…")
            save_as.assert_called_once()
        with patch("smart_playlist_ui.simpledialog.askstring", return_value=None) as name:
            ui.menu.invoke("新建歌单…")
            name.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
