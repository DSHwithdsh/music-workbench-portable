"""Read-only GitHub Releases check for the desktop client."""
import http.client
import json
import re
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


APP_VERSION = "0.4.4"
REPOSITORY = "DSHwithdsh/music-workbench-portable"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases"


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
        if hasattr(response, "geturl") and response.geturl() != url:
            raise ValueError("GitHub 更新接口发生重定向")
        return json.loads(response.read(2 * 1024 * 1024))


def release_page(tag):
    # Do not use externally supplied html_url or links in release notes.
    parse_version(tag)
    return f"{RELEASES}/tag/{quote(tag, safe='')}"


def _mac_release(entry):
    if not isinstance(entry, dict) or entry.get("draft") or entry.get("prerelease"):
        return None
    raw = entry.get("tag_name")
    tag = re.sub(r"%2[Bb]", "+", raw) if isinstance(raw, str) else ""
    match = re.fullmatch(r"v([0-9]+[.][0-9]+[.][0-9]+)([+]macos)?", tag)
    if not match or not isinstance(entry.get("assets"), list):
        return None
    version, platform = match.groups()
    try:
        key = parse_version(version)
    except ValueError:
        return None
    if not platform and key[:3] > (0, 3, 4):
        return None
    dmg = f"MusicWorkbench-{version}-arm64.dmg"
    required = {dmg, dmg + ".sha256"} if platform else {dmg}
    urls = {}
    for asset in entry["assets"]:
        if not isinstance(asset, dict):
            continue
        name, url = asset.get("name"), asset.get("browser_download_url")
        if not isinstance(name, str) or name not in required:
            continue
        # Even a second invalid record makes the identity ambiguous. Apply
        # the same rule here and when the user starts the actual download.
        if (name in urls or asset.get("state", "uploaded") != "uploaded"
                or not isinstance(url, str)
                or re.sub(r"%2[Bb]", "+", url) != f"{RELEASES}/download/{tag}/{name}"
                or ("size" in asset and (type(asset["size"]) is not int or asset["size"] <= 0))):
            return None
        urls[name] = url
    if required == urls.keys():
        return key, tag, urls[dmg]


def _mac_notes(body, version):
    # Also handle the mixed-platform 0.3.4 release description.
    if not isinstance(body, str):
        return ""
    # A pasted multi-version changelog must not leak notes from another release.
    versions = re.split(r"(?m)^# Music 工作台 v([^\s]+)[ \t]*\r?$", body)
    if len(versions) > 1:
        body = next((text for name, text in zip(versions[1::2], versions[2::2])
                     if name in (version, version + "+macos")), "")
    sections = re.split(r"(?m)^## (.+)$", body)
    blocks = list(zip(sections[1::2], sections[2::2]))
    if any(re.search(r"Windows|Apple Silicon Mac|macOS", title, re.I) for title, _ in blocks):
        return "\n".join(text.strip() for title, text in blocks
                         if re.search(r"macOS|Apple Silicon Mac|^通用$", title, re.I) and "windows" not in title.lower())
    return body.strip()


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
        best = None
        page = 1
        while True:
            remaining = timeout if page == 1 else deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("检查更新超时")
            feed = _release_json(f"{url}?per_page=30&page={page}", remaining)
            if not isinstance(feed, list):
                raise ValueError("GitHub 版本列表无效")
            for entry in feed:
                candidate = _mac_release(entry)
                if candidate and (not best or candidate > best):
                    best, selected = candidate, entry
            if len(feed) < 30:
                break
            page += 1
        if not best:
            return {"status": "no_mac_release"}
        key, latest, download = best
        newer = key > parse_version(current_version)
        result = {"status": "update_available" if newer else "up_to_date", "latest": latest, "url": download}
        if newer and latest.endswith("+macos") and url == API_URL:
            result["entry"] = selected
        notes = _mac_notes(selected.get("body"), latest[1:].split("+")[0])
        if newer and notes:
            result["notes"] = notes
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
