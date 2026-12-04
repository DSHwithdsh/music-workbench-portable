"""Read-only GitHub Releases check for the desktop client."""
import http.client
import json
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen


APP_VERSION = "0.3.2"
REPOSITORY = "DSHwithdsh/music-workbench-portable"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"


def parse_version(value):
    match = re.fullmatch(r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                         r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
                         r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", str(value).strip())
    if not match:
        raise ValueError("无法识别版本号")
    prerelease = []
    for part in (match[4] or "").split(".") if match[4] else ():
        if part.isdigit() and len(part) > 1 and part.startswith("0"):
            raise ValueError("预发布版本号无效")
        prerelease.append((0, int(part)) if part.isdigit() else (1, part))
    return (*map(int, match.groups()[:3]), not prerelease, tuple(prerelease))


def is_newer_version(latest, current):
    return parse_version(latest) > parse_version(current)


def _release_json(url, timeout):
    request = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "MusicWorkbench"})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(2 * 1024 * 1024))


def check_latest_release(current_version=APP_VERSION, *, url=API_URL, timeout=5.0):
    try:
        try:
            release = _release_json(url, timeout)
        except HTTPError as exc:
            if exc.code != 404 or not url.endswith("/releases/latest"):
                raise
            exc.close()
            # GitHub returns 404 for /latest when every published release is a preview.
            published = _release_json(url.removesuffix("/latest") + "?per_page=10", timeout)
            versions = []
            for entry in published:
                if isinstance(entry, dict) and not entry.get("draft"):
                    try:
                        versions.append((parse_version(entry.get("tag_name")), entry))
                    except ValueError:
                        continue
            if not versions:
                raise ValueError("GitHub 暂无可比较的发布版本")
            release = max(versions, key=lambda pair: pair[0])[1]
        latest = release["tag_name"]
        newer = is_newer_version(latest, current_version)
        page = release.get("html_url", "")
        if not isinstance(page, str) or not page.startswith(RELEASES + "/tag/"):
            page = RELEASES + "/latest"
        result = {"status": "update_available" if newer else "up_to_date", "latest": latest, "url": page}
        if release.get("prerelease"):
            result["prerelease"] = True
        return result
    except HTTPError as exc:
        exc.close()
        return {"status": "error", "detail": str(exc)}
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
        return {"status": "error", "detail": str(exc)}


check_for_updates = check_latest_release
