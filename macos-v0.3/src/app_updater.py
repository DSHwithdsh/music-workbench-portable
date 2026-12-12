"""Read-only GitHub Releases check for the desktop client."""
import http.client
import json
import re
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


APP_VERSION = "0.3.4"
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


def release_page(tag):
    # Do not use externally supplied html_url or links in release notes.
    parse_version(tag)
    return f"{RELEASES}/tag/{quote(tag, safe='')}"


def _mac_download(release):
    tag = release.get("tag_name", "")
    if not isinstance(tag, str) or not isinstance(release.get("assets", []), list):
        raise ValueError("GitHub 发布信息格式异常")
    prefix = f"{RELEASES}/download/{quote(tag, safe='')}/"
    for asset in release.get("assets", []):
        if not isinstance(asset, dict) or not isinstance(asset.get("name"), str):
            raise ValueError("GitHub 安装文件信息格式异常")
        name = asset["name"]
        if (re.fullmatch(r"MusicWorkbench[-_.A-Za-z0-9]*[-_](?:arm64|aarch64|universal(?:2)?)[-_.A-Za-z0-9]*\.dmg",
                         name, re.I) and asset.get("state", "uploaded") == "uploaded"
                and asset.get("browser_download_url") == prefix + quote(name, safe="")):
            return asset["browser_download_url"]
    return None


ERROR_HINTS = {
    "rate_limit": "GitHub 暂时限制了请求频率，请稍后重试。",
    "not_found": "没有找到 GitHub 发布页，请稍后重试。",
    "offline": "未能连接 GitHub，请检查网络后重试。",
    "timeout": "检查更新超时，请稍后重试。",
    "invalid_response": "GitHub 发布信息解析失败，请查看详情。",
    "http_error": "GitHub 未能处理更新请求，请查看详情。",
}


def _error(reason, detail):
    return {"status": "error", "reason": reason, "message": ERROR_HINTS[reason],
            "detail": str(detail) or ERROR_HINTS[reason]}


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
        if newer and isinstance(release.get("body"), str) and release["body"].strip():
            result["notes"] = release["body"].strip()
        return result
    except HTTPError as exc:
        exc.close()
        headers = exc.headers or {}
        if exc.code == 429 or (exc.code == 403 and (headers.get("X-RateLimit-Remaining") == "0"
                or headers.get("Retry-After") or "rate limit" in str(exc.reason).lower())):
            reason = "rate_limit"
        elif exc.code == 404:
            reason = "not_found"
        else:
            reason = "http_error"
        return _error(reason, exc)
    except TimeoutError as exc:
        return _error("timeout", exc)
    except URLError as exc:
        return _error("timeout" if isinstance(exc.reason, TimeoutError) else "offline", exc)
    except (OSError, http.client.HTTPException) as exc:
        return _error("offline", exc)
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        return _error("invalid_response", exc)


check_for_updates = check_latest_release
