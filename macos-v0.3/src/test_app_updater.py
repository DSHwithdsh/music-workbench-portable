import io
import json
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import Mock, patch
from types import SimpleNamespace

import app_updater as updater


def release(tag, asset_name, **kwargs):
    page = updater.RELEASES + "/tag/" + tag
    link = updater.RELEASES + "/download/" + tag + "/" + asset_name
    return dict(tag_name=tag, html_url=page, assets=[dict(name=asset_name, browser_download_url=link)], **kwargs)


class UpdateTests(unittest.TestCase):
    def test_semantic_versions(self):
        self.assertEqual(updater.parse_version("v0.3.0"), updater.parse_version("0.3.0+build.12"))
        versions = ["0.2.2", "0.3.0-beta.2", "0.3.0-beta.10", "v0.3.0", "0.10.0", "1.0.0"]
        for old, new in zip(versions, versions[1:]):
            self.assertTrue(updater.is_newer_version(new, old))
            self.assertFalse(updater.is_newer_version(old, new))
        with self.assertRaises(ValueError):
            updater.parse_version("not a release")

    def test_git_release_responses(self):
        for current, status in (("0.2.2", "update_available"), ("0.3.0", "up_to_date"), ("1.0.0", "up_to_date")):
            data = release("v0.3.0", "MusicWorkbench-0.3.0-arm64.dmg")
            page = data["assets"][0]["browser_download_url"]
            with patch.object(updater, "urlopen", return_value=io.BytesIO(json.dumps([data]).encode())) as fetch:
                result = updater.check_for_updates(current_version=current, timeout=0.3)
            self.assertEqual(result, {"status": status, "latest": "v0.3.0", "url": page})
            self.assertEqual(fetch.call_args.kwargs["timeout"], 0.3)

    def test_offline_and_http_errors(self):
        for error in (TimeoutError(), URLError("offline"), HTTPError(updater.API_URL, 403, "rate limit", {}, None)):
            with patch.object(updater, "urlopen", side_effect=error):
                self.assertEqual(updater.check_latest_release()["status"], "error")

    def test_release_pages_share_timeout_budget(self):
        with patch.object(updater, "monotonic", side_effect=[10, 12, 16]), \
             patch.object(updater, "_release_json", side_effect=[[{}] * 30, [{}] * 30]) as fetch:
            self.assertEqual(updater.check_latest_release()["status"], "error")
        self.assertEqual([call.args[1] for call in fetch.call_args_list], [5.0, 3.0])

    def test_invalid_json_and_tags(self):
        for data in (b"html", b"{}", b'{"tag_name":"nightly"}'):
            with patch.object(updater, "urlopen", side_effect=lambda *args, **kwargs: io.BytesIO(data)):
                self.assertEqual(updater.check_latest_release()["status"], "error")

    def test_staggered_platform_releases_across_pages(self):
        old = release("v0.3.4", "MusicWorkbench-0.3.4-arm64.dmg")
        win = self.platform_release("2.0.0", "windows")
        mac = self.platform_release("0.3.6")
        mac["body"] = "## Windows 安装版和便携版\nWindows only\n## Apple Silicon Mac\nMac only"
        for encoded in (False, True):
            if encoded:
                for item in mac["assets"]:
                    item["browser_download_url"] = item["browser_download_url"].replace("+", "%2B")
            with patch.object(updater, "_release_json", side_effect=[[win] * 29 + [old], [mac]]) as fetch:
                result = updater.check_latest_release("0.3.5")
            self.assertEqual(result, dict(status="update_available", latest="v0.3.6+macos", entry=mac,
                                            url=mac["assets"][0]["browser_download_url"], notes="Mac only"))
            self.assertNotIn("/latest", fetch.call_args_list[0].args[0])
            self.assertIn("page=2", fetch.call_args.args[0])
        mac["tag_name"] = "v0.3.6%2Bmacos"
        with patch.object(updater, "_release_json", return_value=[mac, old]):
            self.assertEqual(updater.check_latest_release("0.3.6")["status"], "up_to_date")

    def test_notes_are_limited_to_selected_version_and_platform(self):
        body = ("# Music 工作台 v0.3.7\n## Apple Silicon Mac\nFuture\n"
                "# Music 工作台 v0.3.6\n## Windows 安装版和便携版\nOther\n## Apple Silicon Mac\nCurrent")
        with patch.object(updater, "_release_json", return_value=[dict(self.platform_release("0.3.6"), body=body)]):
            self.assertEqual(updater.check_latest_release("0.3.5")["notes"], "Current")
        with patch.object(updater, "_release_json", return_value=[dict(self.platform_release("0.3.8"), body=body)]):
            self.assertNotIn("notes", updater.check_latest_release())

    @staticmethod
    def platform_release(version, platform="macos"):
        tag = "v" + version + "+" + platform
        name = f"MusicWorkbench-{version}-arm64.dmg"
        entry = release(tag, name)
        entry["assets"].extend(release(tag, name + ".sha256")["assets"])
        return entry

    def test_duplicate_mac_assets_skip_ambiguous_release_even_with_one_valid_copy(self):
        prior = self.platform_release("0.4.1")
        for i in (0, 1):
            for bad in ({}, {"state": "new"}, {"size": False}, {"browser_download_url": "https://outside.invalid"}):
                for first in (True, False):
                    newer = self.platform_release("0.4.4")
                    assets = newer["assets"]
                    assets.insert(0 if first else len(assets), dict(assets[i], **bad))
                    self.assertIsNone(updater._mac_release(newer))
                    with patch.object(updater, "_release_json", return_value=[newer, prior]):
                        result = updater.check_latest_release("0.4.0")
                        self.assertEqual(result["latest"], "v0.4.1+macos")

    def test_reject_incomplete_or_non_mac_releases(self):
        fresh = lambda: self.platform_release("1.0.0")
        missing, partial, wrong, outside, zero = (fresh() for _ in range(5))
        missing["assets"].pop()
        partial["assets"][0]["state"] = "new"
        wrong["assets"][0]["name"] = "MusicWorkbench-0.3.4-arm64.dmg"
        outside["assets"][1]["browser_download_url"] = "https://outside.invalid/a"
        zero["assets"][0]["size"] = 0
        feed = [missing, partial, wrong, outside, zero, self.platform_release("1.0.0", "windows"),
                dict(fresh(), draft=True), dict(fresh(), prerelease=True), None, {"tag_name": []},
                release("v0.3.1", "MusicWorkbench-0.3.1-arm64.dmg", prerelease=True),
                release("v0.3.6", "MusicWorkbench-0.3.6-arm64.dmg"),
                release("v0.3.4", "MusicWorkbench-0.3.4-x86_64.dmg")]
        with patch.object(updater, "_release_json", return_value=feed):
            self.assertEqual(updater.check_latest_release(), {"status": "no_mac_release"})
        feed.append(release("v0.3.4", "MusicWorkbench-0.3.4-arm64.dmg"))
        with patch.object(updater, "_release_json", return_value=feed):
            self.assertEqual(updater.check_latest_release()["latest"], "v0.3.4")

    def test_classified_update_errors(self):
        def http(code, headers=None):
            return HTTPError(updater.API_URL, code, "fixture", headers or {}, None)
        cases = [([http(403, {"X-RateLimit-Remaining": "0"})], "rate_limit"),
                 ([http(429)], "rate_limit"), ([http(403)], "http_error"),
                 ([http(404), http(404)], "not_found"), ([URLError("offline")], "offline"),
                 ([URLError(TimeoutError())], "timeout"), ([TimeoutError()], "timeout"),
                 ([{"assets": [None]}], "invalid_response"), ([ValueError("invalid JSON")], "invalid_response")]
        for responses, reason in cases:
            with self.subTest(reason=reason), patch.object(updater, "_release_json", side_effect=responses):
                result = updater.check_latest_release()
                self.assertEqual((result["status"], result["reason"]), ("error", reason))
                self.assertTrue(result["detail"] and result["message"])
                self.assertNotIn("url", result)

    def test_actions_only_open_selected_repository_release(self):
        from release_notice import enabled_update_actions, perform_update_action, set_update_result
        entry = dict(self.platform_release("9.0.0"), body="Fixture notes")
        entry["html_url"] = "https://example.invalid/untrusted"
        with patch.object(updater, "_release_json", return_value=[entry]):
            result = updater.check_latest_release()
        self.assertEqual(result["notes"], "Fixture notes")
        app = SimpleNamespace(root=object())
        with patch("release_notice.webbrowser.open", return_value=True) as opened, \
                patch("release_notice.messagebox.showinfo") as detail:
            set_update_result(app, result)
            self.assertEqual(enabled_update_actions(result), ("updateChanges", "updatePage"))
            perform_update_action(app, "updatePage")
            opened.assert_called_once_with(updater.RELEASES + "/tag/v9.0.0%2Bmacos")
            set_update_result(app, {"status": "error", "message": "正在限流", "detail": "HTTP 429"})
            perform_update_action(app, "updatePage")
            perform_update_action(app, "updateDetails")
            detail.assert_called_once_with("检查更新", "正在限流", detail="HTTP 429", parent=app.root)
            self.assertEqual(opened.call_count, 1)
            for latest in ("../current", "https://example.invalid"):
                self.assertEqual(enabled_update_actions(dict(result, latest=latest)), ())
            for status in ("up_to_date", "no_mac_release", ""):
                self.assertEqual(enabled_update_actions({"status": status}), ())


class OfflineFormTests(unittest.TestCase):
    def test_library_selection_keeps_path_not_row_number(self):
        from music_library_ui import LibraryBrowser
        browser = SimpleNamespace(view=Mock(), tree=Mock(), visible=[{"path": "a.flac"}, {"path": "b.flac"}])
        browser.view.get.return_value = "曲目列表"
        browser.tree.selection.return_value = ("1",)
        keep = LibraryBrowser.selected_ids(browser)
        browser.visible.reverse()
        LibraryBrowser.restore_selection(browser, keep)
        browser.tree.selection_set.assert_called_once_with(["0"])
        browser.tree.focus.assert_called_with("0")

    def test_tag_and_library_timers_reschedule_after_failed_event(self):
        from queue import Queue
        from music_tags_ui import TagPanel
        from music_library_ui import LibraryBrowser
        app = SimpleNamespace(closing=False, append_log=Mock())
        broken = Mock(side_effect=ValueError("fixture failure"))
        tag = SimpleNamespace(app=app, events=Queue(), status=Mock(), after=Mock(), poll=Mock(),
                              winfo_exists=lambda: True)
        tag.process_event = lambda *event: TagPanel.process_event(tag, *event)
        good = Mock()
        tag.events.put(("callback", (True, broken, None)))
        tag.events.put(("callback", (True, good, 42)))
        TagPanel.poll(tag)
        good.assert_called_once_with(42)
        tag.status.set.assert_called_once()
        tag.after.assert_called_once_with(100, tag.poll)
        browser = SimpleNamespace(app=app, process_events=broken, note=Mock(), after=Mock(), poll=Mock(),
                                  winfo_exists=lambda: True)
        LibraryBrowser.poll(browser)
        browser.note.set.assert_called_once()
        browser.after.assert_called_once_with(120, browser.poll)
        tag.winfo_exists = lambda: False
        tag.events.put(("callback", (True, good, 43)))
        TagPanel.poll(tag)
        good.assert_called_once_with(42)
        tag.after.assert_called_once()

    def test_tag_shutdown_waits_for_active_completion_and_never_starts_more_work(self):
        from queue import Queue
        from music_tags_ui import TagPanel
        done = Mock()
        for end in [("callback", (False, done, 1)), ("match_done", True),
                    ("loaded", ([], [], True, None)), ("fatal", "cancel")]:
            with self.subTest(kind=end[0]):
                tag = Mock(app=Mock(closing=True), events=Queue())
                tag.process_event.side_effect = lambda *e: TagPanel.process_event(tag, *e)
                tag.events.put(("callback", (True, done, None)))
                TagPanel.poll(tag)
                tag.set_busy.assert_not_called()
                tag.after.assert_called_once_with(100, tag.poll)
                tag.events.put(end)
                TagPanel.poll(tag)
                tag.set_busy.assert_called_once_with(False)
                tag.write_selected.assert_not_called()
                tag.match_selected.assert_not_called()
                done.assert_not_called()
                tag.app.append_log.assert_not_called()

    def test_failed_tag_render_releases_busy_and_continues_polling(self):
        from queue import Queue
        from music_tags_ui import TagPanel
        tag = Mock(app=Mock(closing=False), events=Queue())
        tag.process_event.side_effect = lambda *e: TagPanel.process_event(tag, *e)
        tag.tree.delete.side_effect = ValueError("invalid row")
        tag.tree.get_children.return_value = []
        done = Mock()
        tag.events.put(("loaded", ([], [], True, None)))
        tag.events.put(("callback", (True, done, 7)))
        TagPanel.poll(tag)
        tag.set_busy.assert_called_once_with(False)
        tag.app.append_log.assert_called_once()
        done.assert_called_once_with(7)
        tag.after.assert_called_once_with(100, tag.poll)

    def test_service_guidance_never_assumes_unchecked_ports_are_offline(self):
        from mac_service_window import service_guidance
        for ports, label, hint in [(None, "尚未确认", "刷新"), ({10020: True}, "尚未确认", "未检查"),
                                   ({10020: False, 20020: False}, "尚未启动", "准备下载环境"),
                                   ({10020: True, 20020: False}, "部分就绪", "终端"),
                                   ({10020: True, 20020: True}, "已就绪", "队列")]:
            with self.subTest(ports=ports):
                title, detail = service_guidance(ports)
                self.assertIn(label, title)
                self.assertIn(hint, detail)
                self.assertIn("本地转码", detail)

    def test_preset_validation_retains_draft_and_rejects_stale_ack(self):
        from freac_engine import BUILTIN_PROFILES
        from music_core import Settings
        from mac_native_forms import NativeForms
        form = object.__new__(NativeForms)
        original = Settings()
        form.app = SimpleNamespace(settings=original, refresh_profiles=Mock(), studio_profile=lambda: BUILTIN_PROFILES["mp3_320"])
        form.lib, form.handles = Mock(), {"convert": 1}
        form.preset_serial, form.pending_preset = 0, None
        form.open_preset()
        def ack():
            return json.loads(form.lib.mw_forms_preset.call_args.args[1])
        serial = ack()["serial"]
        def submit(name, quality):
            form.commit_preset(dict(name=name, quality=quality, serial=serial))
        form.commit_preset(dict(name="ignored", quality="320", serial=serial-1))
        self.assertEqual(form.lib.mw_forms_preset.call_count, 1)
        with patch.object(Settings, "save") as save:
            for name, quality, field in (("", "320", "name"), ("FLAC", "320", "name"),
                                         ("Test", "na", "quality"), ("Test", "31", "quality")):
                submit(name, quality)
                self.assertEqual((ack()["result"], ack()["field"]), ("error", field))
                self.assertIs(form.app.settings, original)
                self.assertIsNotNone(form.pending_preset)
                save.assert_not_called()
            save.side_effect = OSError("fixture read-only directory")
            submit("Test", "320")
            self.assertEqual(ack()["result"], "error")
            self.assertIs(form.app.settings, original)
            save.side_effect = None
            submit("Test", "320")
            self.assertEqual(ack(), {"serial": serial, "result": "ok"})
            self.assertIsNone(form.pending_preset)
            self.assertEqual(len(form.app.settings.transcode_presets), 1)
            form.app.refresh_profiles.assert_called_once_with()
            submit("Duplicate callback", "320")
            self.assertEqual(save.call_count, 2)
