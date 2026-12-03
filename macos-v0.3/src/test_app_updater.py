import io
import json
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import patch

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
