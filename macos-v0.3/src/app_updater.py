"""Read-only GitHub Releases check for the desktop client."""
import http.client
import json
import re
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


APP_VERSION = "0.3.1"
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


def _mac_download(release):
    tag = release.get("tag_name", "")
    prefix = f"{RELEASES}/download/{quote(tag, safe='')}/"
    for asset in release.get("assets", []):
        name = asset.get("name", "")
        if (re.fullmatch(r"MusicWorkbench[-_.A-Za-z0-9]*[-_](?:arm64|aarch64|universal(?:2)?)[-_.A-Za-z0-9]*\.dmg",
                         name, re.I) and asset.get("state", "uploaded") == "uploaded"
                and asset.get("browser_download_url") == prefix + quote(name, safe="")):
            return asset["browser_download_url"]
    return None


def check_latest_release(current_version=APP_VERSION, *, url=API_URL, timeout=5.0):
    deadline = monotonic() + timeout
    try:
        try:
            release = _release_json(url, timeout)
        except HTTPError as exc:
            if exc.code != 404 or not url.endswith("/releases/latest"):
                raise
            exc.close()
            release = {}
        if not isinstance(release, dict):
            raise ValueError("GitHub 发布信息无效")
        download = _mac_download(release)
        if not download:
            # A Windows-only release can be newer than the latest Mac package.
            candidates = []
            page = 1
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError("检查更新超时")
                feed = _release_json(url.removesuffix("/latest") + f"?per_page=30&page={page}", remaining)
                if not isinstance(feed, list):
                    raise ValueError("GitHub 版本列表无效")
                for entry in feed:
                    if not isinstance(entry, dict) or entry.get("draft"):
                        continue
                    try:
                        version = parse_version(entry.get("tag_name"))
                    except ValueError:
                        continue
                    asset = _mac_download(entry)
                    if asset:
                        candidates.append((not entry.get("prerelease"), version, entry, asset))
                if len(feed) < 30:
                    break
                page += 1
            if not candidates:
                return {"status": "no_mac_release"}
            _, _, release, download = max(candidates, key=lambda item: item[:2])
        latest = release["tag_name"]
        newer = is_newer_version(latest, current_version)
        result = {"status": "update_available" if newer else "up_to_date", "latest": latest, "url": download}
        if release.get("prerelease"):
            result["prerelease"] = True
        return result
    except HTTPError as exc:
        exc.close()
        return {"status": "error", "detail": str(exc)}
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
        return {"status": "error", "detail": str(exc)}


check_for_updates = check_latest_release
