"""Read-only GitHub Releases check for the desktop client."""
import http.client
import json
import re
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


APP_VERSION = "0.4.7"
REPOSITORY = "DSHwithdsh/music-workbench-portable"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=100"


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


def validate_windows_assets(assets, tag, version, *, legacy=False):
    if not isinstance(assets, list):
        return False
    required = {f"MusicWorkbench-{version}-{suffix}" for suffix in
                ("Setup-x64.exe", "Portable-Windows-x64.zip")}
    if not legacy:
        required |= {name + ".sha256" for name in required}
    found = set()
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        if not isinstance(name, str) or name not in required:
            continue
        if (name in found or asset.get("state", "uploaded") != "uploaded"
                or asset.get("browser_download_url") not in (
                    f"{RELEASES}/download/{tag}/{name}",
                    f"{RELEASES}/download/{quote(tag, safe='')}/{name}")):
            return False
        found.add(name)
    return found == required


def _windows_release(entry):
    if not isinstance(entry, dict) or entry.get("draft"):
        return None
    tag = entry.get("tag_name")
    if not isinstance(tag, str):
        return None
    match = re.fullmatch(r"v(\d+\.\d+\.\d+)(\+windows|-windows)?", tag)
    if not match:
        return None
    version, platform = match.groups()
    try:
        key = parse_version(version)
    except ValueError:
        return None
    legacy = not platform and key[:3] <= (0, 3, 4)
    if not legacy and not platform:
        return None
    if entry.get("prerelease") and not legacy:
        return None
    # Historical releases can predate sidecars or even the assets field.
    if not legacy or "assets" in entry:
        if not validate_windows_assets(entry.get("assets"), tag, version, legacy=legacy):
            return None
    return key, tag


def check_latest_release(current_version=APP_VERSION, *, url=API_URL, timeout=5.0):
    try:
        try:
            published = _release_json(url, timeout)
        except HTTPError as exc:
            if exc.code != 404:
                raise
            exc.close()
            published = _release_json(url.split("?")[0].removesuffix("/latest") + "?per_page=10", timeout)
        if isinstance(published, dict):
            published = [published]
        if not isinstance(published, list):
            raise ValueError("发布列表格式错误")
        candidates = []
        for entry in published:
            candidate = _windows_release(entry)
            if candidate:
                key, tag = candidate
                candidates.append((not entry.get("prerelease"), key, tag))
        if not candidates:
            raise ValueError("未找到可验证的 Windows 版本")
        stable, key, latest = max(candidates)
        result = {"status": "update_available" if key > parse_version(current_version) else "up_to_date",
                  "latest": latest, "url": RELEASES + "/tag/" + quote(latest, safe="")}
        if not stable:
            result["prerelease"] = True
        if result["status"] == "update_available" and latest.endswith(("+windows", "-windows")):
            entry = next(item for item in published if _windows_release(item) == (key, latest))
            result["release"] = entry
        return result
    except HTTPError as exc:
        exc.close()
        return {"status": "error", "detail": str(exc)}
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
        return {"status": "error", "detail": str(exc)}


check_for_updates = check_latest_release
