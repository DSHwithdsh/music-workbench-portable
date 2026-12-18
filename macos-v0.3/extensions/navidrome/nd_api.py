"""Navidrome's public Subsonic API. No file writes, redirects or credentials in URLs."""
import hashlib
import http.client
import json
import re
import secrets
import ssl
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, unquote
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler


SCAN_REQUESTED = "已请求扫描，等待曲库确认"


class Offline(RuntimeError):
    """Transient; retry later."""


class Access(RuntimeError):
    """Requires attention. Never retry authentication in a loop."""


class Refused(Access):
    """The authenticated user is not permitted to perform this operation."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise Access("服务器返回重定向。请填写最终的 Navidrome 地址（含子路径）。")


def endpoint(value):
    url = value.strip().rstrip("/")
    if re.search(r"[\x00-\x20\\?#]", url):
        raise ValueError("服务器地址不能含空白、参数或片段")
    parts = urlsplit(url)
    if (parts.scheme not in ("https", "http") or not parts.hostname or parts.username is not None
            or parts.port == 0 or any(p in ("..", ".") for p in unquote(parts.path).split("/"))
            or not url.isascii()):
        raise ValueError("请填写完整的 HTTP(S) 地址，可含子路径，不含账号或密码")
    return url


def _text(value):
    return unicodedata.normalize("NFC", str(value or "").strip()).casefold()


def supports_target_scan(version):
    # Earlier servers silently ignore "target" and launch a server-wide scan.
    parsed = re.match(r"^[vV]?(\d{1,3})\.(\d{1,4})\.(\d{1,4})(?:\b|$)", str(version))
    return bool(parsed and tuple(map(int, parsed.groups())) >= (0, 59, 0))


def matching_song(songs, meta, library, relative):
    """Only use results from a folder-scoped search. Simulated paths are not identifiers."""
    matches = {}
    for s in songs:
        if not s.get("id") or s.get("isDir") or s.get("missing") or s.get("isMissing"):
            continue
        if any(key in s and str(s[key]) != str(library) for key in ("musicFolderId", "libraryId")):
            continue
        if _text(s.get("suffix")) != "flac" or s.get("size") != meta["size"]:
            continue
        if _text(s.get("title")) != _text(meta["title"]):
            continue
        if any(meta[k] and _text(s.get(k)) != _text(meta[k]) for k in ("album", "artist")):
            continue
        if any(s.get(k) and meta.get(k) and s[k] != meta[k]
               for k in ("track", "discNumber", "samplingRate", "bitDepth", "channelCount")):
            continue
        if type(s.get("duration")) not in (float, int) or not abs(s["duration"]-meta["duration"]) <= 1.5:
            continue
        path = _text(s.get("path")).replace("\\", "/")
        same_path = path == _text(relative) or path.endswith("/"+_text(relative))
        # Older servers may not publish PCM specs. With a virtual path, require
        # at least one PCM attribute in addition to tags, size and duration.
        if not same_path and not any(s.get(k) for k in ("samplingRate", "channelCount", "bitDepth")):
            continue
        matches[str(s["id"])] = same_path
    exact = [key for key, same in matches.items() if same]
    if len(matches) == 1:
        return next(iter(matches)), ""
    if len(exact) == 1 and meta.get("real_paths"):
        return exact[0], ""
    return None, "存在多个相符版本，请在服务器核对" if matches else "等待服务器扫描或核对标签与目录"


class Api:
    def __init__(self, url, user, secret, kind="password", *, timeout=7):
        self.url = endpoint(url)
        if kind not in ("password", "apiKey") or not secret or (kind == "password" and not user):
            raise ValueError("请填写用户名和密码，或选择 API 密钥")
        self.user, self.secret, self.kind = user, secret, kind
        self.timeout = timeout
        self.http = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, method, *, audio=False, **fields):
        form = dict(v="1.16.1", c="MusicWorkbench", f="json", **fields)
        if self.kind == "apiKey":
            form["apiKey"] = self.secret
        else:
            salt = secrets.token_hex(16)
            form.update(u=self.user, s=salt, t=hashlib.md5(
                (self.secret + salt).encode("utf8"), usedforsecurity=False).hexdigest())
        try:
            # Never send the password, token or API key in URL/query strings.
            with self.http.open(self.url + "/rest/" + method,
                                data=urlencode(form, doseq=True).encode(), timeout=self.timeout) as resp:
                if audio and resp.headers.get_content_type().startswith("audio/"):
                    return resp.read(8 * 1024 * 1024)
                raw = resp.read(4 * 1024 * 1024 + 1)
                if len(raw) > 4 * 1024 * 1024:
                    raise Access("服务器响应过大")
                doc = json.loads(raw)["subsonic-response"]
                if not isinstance(doc, dict):
                    raise ValueError()
        except HTTPError as err:
            if err.code == 403:
                raise Refused("服务器拒绝访问（403）") from None
            if err.code == 429 or err.code >= 500:
                raise Offline(f"服务器暂时繁忙（HTTP {err.code}）") from None
            raise Access(f"HTTP {err.code}，请检查服务器地址、授权和反向代理") from None
        except URLError as err:
            if isinstance(err.reason, ssl.SSLError):
                raise Access("TLS 证书验证失败，已停止连接") from None
            raise Offline("无法连接服务器，请检查地址和网络") from None
        except (OSError, http.client.HTTPException):
            raise Offline("服务器超时或连接已中断") from None
        except (ValueError, TypeError, KeyError):
            raise Access("无法解析 Navidrome 响应，请检查地址或版本") from None
        if doc.get("status") != "ok":
            code = str((doc.get("error") or {}).get("code", "?"))
            if code == "50":
                raise Refused("当前账号没有此权限")
            if code in ("40", "41", "42", "43", "44"):
                raise Access("认证失败或暂时受限，已停止重试，请核对登录方式和凭据")
            if code == "70":
                raise Access("曲库不可见，请检查访问权限和曲库编号")
            raise Access("Navidrome 请求失败，错误码 " + (code if code.isdigit() else "?"))
        if audio:
            raise Access("服务器没有返回可试听的音频")
        return doc

    def folders(self):
        rows = self.request("getMusicFolders")["musicFolders"].get("musicFolder") or []
        return [{"id": str(r["id"]), "name": str(r["name"])} for r in rows
                if str(r.get("id", "")).isdigit() and r.get("name")]

    def ensure_folder(self, profile):
        if {"id": profile["library"], "name": profile["library_name"]} not in self.folders():
            raise Access("目标音乐库已更名、不可访问或已移除，请重新验证连接")

    def inspect(self):
        ping = self.request("ping")
        if str(ping.get("type", "")).lower() != "navidrome":
            raise Access("请使用 Navidrome 服务器")
        folders = self.folders()
        if not folders:
            raise Access("当前账号没有可访问的音乐库")
        exts = []
        if ping.get("openSubsonic"):
            try:
                exts = [x["name"] for x in self.request("getOpenSubsonicExtensions")["openSubsonicExtensions"]]
            except (KeyError, Refused):
                pass
        user = self.user
        if self.kind == "apiKey":
            user = self.request("tokenInfo")["tokenInfo"]["username"]
        try:
            roles = self.request("getUser", username=user)["user"]
        except Refused:
            roles = {}
        return dict(folders=folders, version=ping.get("serverVersion", "未知版本"),
                    user=user, admin=bool(roles.get("adminRole")), stream=bool(roles.get("streamRole")),
                    extensions=exts)

    def search(self, library, query, limit=80):
        def lookup(term, count):
            result = self.request("search3", query=term, musicFolderId=str(library),
                                  songCount=count, artistCount=0, albumCount=0)
            return result["searchResult3"].get("song") or []

        rows = lookup(query, limit)
        terms = query.split()
        if rows or len(terms) < 2:
            return rows
        # Navidrome 0.65 can return no rows for a mixed-script title such as
        # "Café 乐队" even after indexing it. Try one term in the same library,
        # keep exact titles only, and never use a truncated page as proof.
        term = max(terms, key=len)
        if len(term) < 2 or not any(ch.isalnum() for ch in term):
            return []
        matches = lookup(term, 100)
        if len(matches) >= 100:
            return []
        return [row for row in matches if _text(row.get("title")) == _text(query)][:limit]

    def confirm(self, profile, meta, relative):
        self.ensure_folder(profile)
        rows = self.search(profile["library"], meta["title"], 100)
        if len(rows) >= 100:
            return None, "同名结果过多，需人工核对"
        return matching_song(rows, meta, profile["library"], relative)

    def scan(self, profile, folders):
        if not profile["admin"]:
            return "普通账号，等待服务器自动扫描"
        if not supports_target_scan(profile.get("version", "")):
            return "未确认服务器支持按目录扫描，等待服务器自动扫描"
        try:
            self.request("startScan", target=[str(profile["library"])+":"+p for p in sorted(folders)])
            return SCAN_REQUESTED
        except Refused:
            return "账号无扫描权限，等待服务器自动扫描"
