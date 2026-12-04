import io
import json
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import patch

import app_updater as updater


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
            page = updater.RELEASES + "/tag/v0.3.0"
            data = {"tag_name": "v0.3.0", "html_url": page}
            with patch.object(updater, "urlopen", return_value=io.BytesIO(json.dumps(data).encode())) as fetch:
                result = updater.check_for_updates(current_version=current, timeout=0.3)
            self.assertEqual(result, {"status": status, "latest": "v0.3.0", "url": page})
            self.assertEqual(fetch.call_args.kwargs["timeout"], 0.3)

    def test_offline_and_http_errors(self):
        for error in (TimeoutError(), URLError("offline"), HTTPError(updater.API_URL, 403, "rate limit", {}, None)):
            with patch.object(updater, "urlopen", side_effect=error):
                self.assertEqual(updater.check_latest_release()["status"], "error")

    def test_invalid_json_and_tags(self):
        for data in (b"html", b"[]", b"{}", b'{"tag_name":"nightly"}'):
            with patch.object(updater, "urlopen", return_value=io.BytesIO(data)):
                self.assertEqual(updater.check_latest_release()["status"], "error")

    def test_repository_with_only_preview_releases(self):
        missing = HTTPError(updater.API_URL, 404, "not found", {}, None)
        feed = [{"tag_name": "v0.2.0", "prerelease": True}, {"tag_name": "v0.4.0", "draft": True},
                {"tag_name": "v0.2.1", "prerelease": True}, {"tag_name": "unversioned"}]
        with patch.object(updater, "urlopen", side_effect=[missing, io.BytesIO(json.dumps(feed).encode())]) as fetch:
            result = updater.check_latest_release("0.2.0")
        self.assertEqual((result["status"], result["latest"], result["prerelease"]), ("update_available", "v0.2.1", True))
        self.assertIn("/releases?", fetch.call_args.args[0].full_url)
