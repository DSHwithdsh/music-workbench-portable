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
            with patch.object(updater, "urlopen", return_value=io.BytesIO(json.dumps(data).encode())) as fetch:
                result = updater.check_for_updates(current_version=current, timeout=0.3)
            self.assertEqual(result, {"status": status, "latest": "v0.3.0", "url": page})
            self.assertEqual(fetch.call_args.kwargs["timeout"], 0.3)

    def test_offline_and_http_errors(self):
        for error in (TimeoutError(), URLError("offline"), HTTPError(updater.API_URL, 403, "rate limit", {}, None)):
            with patch.object(updater, "urlopen", side_effect=error):
                self.assertEqual(updater.check_latest_release()["status"], "error")

    def test_release_pages_share_timeout_budget(self):
        with patch.object(updater, "monotonic", side_effect=[10, 12, 16]), \
             patch.object(updater, "_release_json", side_effect=[{}, [{}] * 30]) as fetch:
            self.assertEqual(updater.check_latest_release()["status"], "error")
        self.assertEqual([call.args[1] for call in fetch.call_args_list], [5.0, 3.0])

    def test_invalid_json_and_tags(self):
        for data in (b"html", b"[]", b"{}", b'{"tag_name":"nightly"}'):
            with patch.object(updater, "urlopen", side_effect=lambda *args, **kwargs: io.BytesIO(data)):
                self.assertEqual(updater.check_latest_release()["status"], "error")

    def test_repository_with_only_preview_releases(self):
        missing = HTTPError(updater.API_URL, 404, "not found", {}, None)
        feed = [release("v0.2.0", "MusicWorkbench-0.2.0-arm64.dmg", prerelease=True),
                release("v0.4.0", "MusicWorkbench-0.4.0-arm64.dmg", draft=True),
                release("v0.2.1", "MusicWorkbench-0.2.1-arm64.dmg", prerelease=True),
                {"tag_name": "unversioned"}]
        with patch.object(updater, "urlopen", side_effect=[missing, io.BytesIO(json.dumps(feed).encode())]) as fetch:
            result = updater.check_latest_release("0.2.0")
        self.assertEqual((result["status"], result["latest"], result["prerelease"]), ("update_available", "v0.2.1", True))
        self.assertIn("/releases?", fetch.call_args.args[0].full_url)


    def test_windows_and_untrusted_downloads_are_not_offered(self):
        windows = release("v1.0.0", "MusicWorkbench-1.0.0-Windows.exe")
        intel = release("v0.6.0", "MusicWorkbench-0.6.0-x86_64.dmg")
        bad = release("v0.5.0", "MusicWorkbench-0.5.0-arm64.dmg")
        bad["assets"][0]["browser_download_url"] = "https://outside.invalid/installer.dmg"
        mac = release("v0.4.0", "MusicWorkbench-0.4.0-arm64.dmg")
        for feed, expected in (([windows, intel, bad, mac], "update_available"), ([windows, intel, bad], "no_mac_release")):
            with patch.object(updater, "_release_json", side_effect=[windows, feed]):
                result = updater.check_for_updates()
            self.assertEqual(result["status"], expected)
            if expected == "update_available":
                self.assertEqual(result["url"], mac["assets"][0]["browser_download_url"])
            else:
                self.assertNotIn("url", result)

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
        entry = release("v9.0.0", "MusicWorkbench-9.0.0-arm64.dmg", body="Fixture notes")
        entry["html_url"] = "https://example.invalid/untrusted"
        with patch.object(updater, "_release_json", return_value=entry):
            result = updater.check_latest_release()
        self.assertEqual(result["notes"], "Fixture notes")
        app = SimpleNamespace(root=object())
        with patch("release_notice.webbrowser.open", return_value=True) as opened, \
                patch("release_notice.messagebox.showinfo") as detail:
            set_update_result(app, result)
            self.assertEqual(enabled_update_actions(result), ("updateChanges", "updatePage"))
            perform_update_action(app, "updatePage")
            opened.assert_called_once_with(updater.RELEASES + "/tag/v9.0.0")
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
        tag = SimpleNamespace(app=app, events=Queue(), status=Mock(), after=Mock(), poll=Mock())
        tag.events.put(("callback", (True, broken, None)))
        TagPanel.poll(tag)
        tag.status.set.assert_called_once()
        tag.after.assert_called_once_with(100, tag.poll)
        browser = SimpleNamespace(app=app, process_events=broken, note=Mock(), after=Mock(), poll=Mock())
        LibraryBrowser.poll(browser)
        browser.note.set.assert_called_once()
        browser.after.assert_called_once_with(120, browser.poll)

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
