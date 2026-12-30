"""Read-only catalogue/lyrics matching. Never uploads audio or writes music."""
from __future__ import annotations

import base64
import html
import os
import xml.etree.ElementTree as ET
from difflib import SequenceMatcher
import email.utils
import json
import random
import re
import threading
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKC", str(value)).casefold() if c.isalnum())


def similarity(a, b):
    a, b = normalized(a), normalized(b)
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def candidate_score(local, candidate):
    title = similarity(local["title"], candidate.get("title", ""))
    artist = similarity(local["artist"], candidate.get("artist", ""))
    album = similarity(local.get("album", ""), candidate.get("album", ""))
    duration = float(candidate.get("duration") or 0)
    delta = abs(float(local.get("duration") or 0) - duration) if duration else 9999
    duration_score = max(0.0, 1.0 - delta / 10)
    score = 0.50 * title + 0.30 * artist + 0.10 * album + 0.10 * duration_score
    strict = title >= 0.94 and artist >= 0.90 and delta <= 3 and score >= 0.90
    return round(score, 4), strict


def ranked(local, candidates):
    result = []
    for candidate in candidates:
        candidate = dict(candidate)
        candidate["score"], candidate["ready"] = candidate_score(local, candidate)
        result.append(candidate)
    result.sort(key=lambda x: (x["score"], bool(x.get("syncedLyrics"))), reverse=True)
    if len(result) > 1 and result[0]["score"] - result[1]["score"] < 0.02:
        # Identical duplicate records are harmless; different releases require review.
        first, second = result[:2]
        if normalized(first.get("album")) != normalized(second.get("album")) or abs(first.get("duration", 0) - second.get("duration", 0)) > 1:
            result[0]["ready"] = False
            result[0]["review_reason"] = "存在接近的其他版本，请确认候选"
    return result


class MatchCancelled(Exception):
    pass


def apple_ttml(xml):
    if not xml or "<!" in xml.upper():
        return {}
    lines, timed = [], []
    for node in ET.fromstring(xml).iterfind(".//{*}p"):
        line = "".join(node.itertext()).strip()
        if not line:
            continue
        lines.append(line)
        stamp = node.get("begin", "").removesuffix("s")
        if re.fullmatch(r"(?:\d{1,3}:){0,2}\d{1,5}(?:\.\d+)?", stamp):
            seconds = 0
            for part in stamp.split(":"):
                seconds = seconds * 60 + float(part)
            minutes, rest = divmod(round(seconds * 100), 6000)
            timed.append(f"[{minutes:02d}:{rest // 100:02d}.{rest % 100:02d}]{line}")
    return {"plainLyrics": "\n".join(lines),
            "syncedLyrics": "\n".join(timed) if len(timed) == len(lines) else ""}


def apple_tokens():
    developer = os.getenv("MUSIC_WORKBENCH_APPLE_DEVELOPER_TOKEN")
    user = os.getenv("MUSIC_WORKBENCH_APPLE_USER_TOKEN")
    if developer or user:
        return developer, user
    # Only the two explicit AMDL settings. Do not inspect browser or WSL sessions.
    from music_core import Settings
    path = Settings.load().downloader.with_name("config.yaml")
    if not path.is_file():
        return None, None
    values = dict(re.findall(
        r"""^(authorization-token|media-user-token):[ \t]*["']?([a-zA-Z0-9._~+/%=-]{40,})["']?[ \t]*(?:#.*)?$""",
        path.read_text(encoding="utf-8-sig"), re.M))
    return values.get("authorization-token"), values.get("media-user-token")


def apple_full(country, song_id):
    developer, user = apple_tokens()
    if not developer or not user:
        return {}
    request = Request(f"https://amp-api.music.apple.com/v1/catalog/{country}/songs/{song_id}/lyrics")
    request.add_unredirected_header("Authorization", "Bearer " + developer)
    request.add_unredirected_header("Music-User-Token", user)
    request.add_unredirected_header("Cookie", "media-user-token=" + user)
    request.add_unredirected_header("Origin", "https://music.apple.com")
    with urlopen(request, timeout=8) as response:
        data = json.loads(response.read(2_000_000))
    for item in data.get("data", []):
        content = apple_ttml(item.get("attributes", {}).get("ttml"))
        if content.get("plainLyrics"):
            return content
    return {}


def apple_excerpt(country, song_id):
    from music_catalog import request_ssr
    _, records = request_ssr(f"https://music.apple.com/{country}/song/{song_id}", timeout=8)
    for record in records:
        lyrics = record.get("lyrics") if isinstance(record, dict) else None
        if isinstance(lyrics, dict) and isinstance(lyrics.get("text"), str):
            return normalized(lyrics["text"])[:12]
    return ""


QQ = "https://c.y.qq.com"


class PublicClient:
    def __init__(self, stop=None):
        self.stop = stop or threading.Event()
        self.last_request = 0.0
        self.last_by_host = {}
        self.blocked_until = {}
        self.cache = {}

    def wait(self, seconds):
        if self.stop.wait(max(0, seconds)):
            raise MatchCancelled("已停止匹配")

    def get(self, host, path, params=None):
        url = host + path + (("?" + urlencode(params)) if params else "")
        if url in self.cache:
            return self.cache[url]
        if self.blocked_until.get(host, 0) > time.monotonic():
            raise RuntimeError("来源正在限流，请稍后重试")
        for attempt in range(2):
            interval = 3.1 if host == "https://itunes.apple.com" else 0.7
            self.wait(max(0.2 - (time.monotonic() - self.last_request),
                          interval - (time.monotonic() - self.last_by_host.get(host, 0))))
            self.last_request = time.monotonic()
            self.last_by_host[host] = self.last_request
            try:
                request = Request(url, headers={
                    "User-Agent": "MusicWorkbench/0.2 (https://github.com/DSHwithdsh/music-workbench-portable)",
                    "Accept": "application/json"})
                if host == QQ:
                    request.add_header("Referer", "https://y.qq.com/")
                    request.add_header("User-Agent", "Mozilla/5.0")
                with urlopen(request, timeout=8 if host == QQ else 18) as response:
                    content_type = response.headers.get("Content-Type", "").lower()
                    if "json" not in content_type and host != QQ and not (host == "https://itunes.apple.com" and "javascript" in content_type):
                        raise RuntimeError("来源没有返回 JSON")
                    data = json.loads(response.read(12 * 1024 * 1024).decode("utf-8"))
                self.cache[url] = data
                return data
            except HTTPError as exc:
                if exc.code == 404:
                    self.cache[url] = None
                    return None
                if exc.code not in (429, 503):
                    raise RuntimeError(f"来源请求失败：HTTP {exc.code}") from exc
                retry = exc.headers.get("Retry-After", "2")
                try:
                    delay = float(retry)
                except ValueError:
                    try:
                        delay = email.utils.parsedate_to_datetime(retry).timestamp() - time.time()
                    except (TypeError, ValueError):
                        delay = 2
                delay = max(1, delay) * (1 + random.random() * 0.1)
                self.blocked_until[host] = time.monotonic() + delay
                if attempt or delay > 10:
                    raise RuntimeError(f"来源暂时繁忙，请在 {int(delay) + 1} 秒后重试") from exc
                self.wait(delay)
        raise RuntimeError("来源暂时不可用")


class Matcher:
    def __init__(self, country="gb", stop=None, client=None):
        self.stop = stop or threading.Event()
        self.country = country
        self._custom_client = client is not None
        self.client = client if self._custom_client else PublicClient(self.stop)

    def metadata(self, local, query=""):
        if self.stop.is_set():
            raise MatchCancelled("已停止匹配")
        term = query or (local["title"] + " " + local["artist"]).strip()
        songs = []
        region = self.country
        if self._custom_client or self.country != "cn":
            data = self.client.get("https://itunes.apple.com", "/search", {
                "term": term, "country": self.country, "media": "music", "entity": "song", "limit": 20})
            songs = [row for row in (data or {}).get("results", []) if row.get("kind") == "song"]
        if not songs and not self._custom_client:
            if self.stop.is_set():
                raise MatchCancelled("已停止匹配")
            from music_catalog import lookup
            catalog = lookup(term, country=self.country, entity="song", allow_fallback=True)
            region = catalog.get("country", region)
            songs = [row for row in catalog["items"] if row.get("kind") == "song"]
        candidates = []
        for item in songs:
            candidates.append({"provider": "Apple 目录", "id": str(item["trackId"]),
                "title": item.get("trackName", ""), "artist": item.get("artistName", ""),
                "album": item.get("collectionName", ""), "albumartist": item.get("artistName", ""),
                "date": item.get("releaseDate", "")[:10], "genre": item.get("primaryGenreName", ""),
                "tracknumber": str(item.get("trackNumber", "")), "discnumber": str(item.get("discNumber", "")),
                "duration": (item.get("trackTimeMillis") or 0) / 1000,
                "artworkUrl100": item.get("artworkUrl100", ""), "url": item.get("trackViewUrl", "")})
            if region != self.country:
                candidates[-1]["country"] = region
        return ranked(local, candidates)

    def _lrclib(self, local):
        data = self.client.get("https://lrclib.net", "/api/search", {
            "q": (local["title"] + " " + local["artist"]).strip()}) or []
        if not isinstance(data, list):
            raise RuntimeError("歌词来源返回格式异常")
        candidates = []
        for item in data:
            if not item.get("syncedLyrics") and not item.get("plainLyrics") and not item.get("instrumental"):
                continue
            candidates.append({"provider": "LRCLIB", "id": str(item["id"]),
                "title": item.get("trackName", ""), "artist": item.get("artistName", ""),
                "album": item.get("albumName", ""), "duration": float(item.get("duration") or 0),
                "instrumental": bool(item.get("instrumental")),
                "syncedLyrics": item.get("syncedLyrics") or "", "plainLyrics": item.get("plainLyrics") or "",
                "url": "https://lrclib.net/api/get/" + str(item["id"])})
        return ranked(local, candidates)

    def _qq(self, local):
        response = self.client.get(QQ, "/soso/fcgi-bin/client_search_cp",
                                   {"format": "json", "w": local["title"]})
        rows = response["data"]["song"]["list"]
        songs = []
        for row in rows:
            title = html.unescape(row.get("songname") or "")
            if normalized(title) != normalized(local["title"]):
                continue
            mid = row.get("songmid") or ""
            if not re.fullmatch("[A-Za-z0-9]+", mid):
                continue
            artists = [html.unescape(s["name"]) for s in row.get("singer", []) if s.get("name")]
            songs.append(dict(provider="QQ 音乐", title=title, artist=" / ".join(artists),
                              album=html.unescape(row.get("albumname") or ""), id=mid,
                              duration=float(row.get("interval") or 0), artists=artists,
                              url=f"https://y.qq.com/n/ryqq/songDetail/{mid}"))
        results = []
        for song in ranked(local, songs)[:3]:
            if local.get("duration") and abs(song["duration"] - local["duration"]) > 5:
                continue
            payload = self.client.get(QQ, "/lyric/fcgi-bin/fcg_query_lyric_new.fcg",
                                      {"format": "json", "songmid": song["id"]})
            if not payload or payload.get("code") or payload.get("retcode") or not payload.get("lyric"):
                continue
            text = html.unescape(base64.b64decode(payload["lyric"]).decode("utf-8-sig")).strip()
            plain = re.sub(r"\[[^\]\n]*\]", "", text).strip()
            if normalized(plain) and "此歌曲为没有填词的纯音乐" not in plain:
                results.append(dict(song, syncedLyrics=text if is_synced(text) else "", plainLyrics=plain))
        return results

    def lyrics(self, local, metadata=None):
        errors = []

        def attempt(label, action, default):
            if self.stop.is_set():
                raise MatchCancelled("已停止匹配")
            try:
                return action()
            except MatchCancelled:
                raise
            except Exception:
                errors.append(label)
                return default

        title = local["title"].strip()
        if not title:
            return []
        def same_version(item):
            return (normalized(item["title"]) == normalized(title)
                    and (not local.get("duration") or abs(local["duration"] - item["duration"]) <= 3))

        def apple_version(item):
            # A same-title recording by a different artist must not suppress a
            # closer fallback or supply a fingerprint for unrelated lyrics.
            artist = local.get("artist")
            return same_version(item) and (not artist or similarity(artist, item.get("artist")) >= .90)

        apple = next((m for m in metadata or [] if apple_version(m)), None)
        if not apple:
            matches = attempt("Apple 目录", lambda: self.metadata(local, title), [])
            apple = next((m for m in matches if apple_version(m)), None)
        excerpt = ""
        region = (apple or {}).get("country", self.country)
        if apple and re.fullmatch("[a-z]{2}", region) and apple["id"].isdigit():
            key = region, apple["id"]
            full = attempt("Apple Music", lambda: apple_full(*key), {})
            if full:
                return [dict(apple, provider="Apple Music", **full)]
            # The public page exposes only a preview. Use it solely as a fingerprint.
            excerpt = attempt("Apple Music 预览", lambda: apple_excerpt(*key), "")

        chinese = re.search(r"[\u4e00-\u9fff]", title)
        sources = [("QQ 音乐", self._qq), ("LRCLIB", self._lrclib)]
        candidates = []
        for source, fetch in sources if chinese else reversed(sources):
            rows = attempt(source, lambda: fetch(local), [])
            for row in rows:
                if not same_version(row) or row.get("instrumental"):
                    continue
                text = row.get("syncedLyrics") or row.get("plainLyrics") or ""
                if len(excerpt) >= 10 and excerpt not in normalized(re.sub(r"\[[^\]\n]*\]", "", text)):
                    row["review_reason"] = "未匹配 Apple Music 歌词片段，请确认版本"
                    row["ready"] = False
                elif len(excerpt) >= 10:
                    row["apple_verified"] = True
                    # Artist credits may use different languages on the two services.
                    if (apple.get("ready") and abs(apple["duration"] - row["duration"]) <= 2
                            and any(len(normalized(a)) >= 4 and normalized(a) in normalized(apple["artist"])
                                    for a in row.get("artists", []))):
                        row["source_artist"] = row["artist"]
                        row["artist"] = apple["artist"]
            candidates.extend(rows)
            if any(r.get("apple_verified") or (r.get("ready") and same_version(r) and not r.get("instrumental")) for r in rows):
                break
        if not candidates and errors:
            raise RuntimeError("未找到完整歌词，以下来源请求失败：" + "、".join(errors))
        result = ranked(local, candidates)
        for row in result:
            if row.get("instrumental") or not same_version(row) or row.get("review_reason"):
                row["ready"] = False
        result.sort(key=lambda r: (r.get("ready", False), r.get("apple_verified", False), same_version(r)), reverse=True)
        return result

    def match(self, local, query=""):
        result = {"metadata_candidates": [], "lyrics_candidates": [], "metadata": None, "lyric": None, "errors": []}
        if not local.get("title"):
            result["errors"].append("缺少歌名，请先填写检索词")
            return result
        try:
            result["metadata_candidates"] = self.metadata(local, query)
            if result["metadata_candidates"]:
                result["metadata"] = result["metadata_candidates"][0]
        except MatchCancelled:
            raise
        except Exception as exc:
            result["errors"].append("标签检索：" + str(exc))
        if local.get("lyrics") or local.get("sidecar_lyrics"):
            text = local.get("lyrics") or local["sidecar_lyrics"]
            result["lyric"] = {"provider": "现有歌词", "id": "local", "ready": True, "score": 1.0,
                               "syncedLyrics": text if is_synced(text) else "", "plainLyrics": text}
        else:
            try:
                result["lyrics_candidates"] = self.lyrics(local, result["metadata_candidates"])
                if result["lyrics_candidates"]:
                    result["lyric"] = result["lyrics_candidates"][0]
            except MatchCancelled:
                raise
            except Exception as exc:
                result["errors"].append("歌词检索：" + str(exc))
        return result


def is_synced(text):
    return bool(re.search(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]", text or ""))


def lyric_text(candidate):
    if not candidate or candidate.get("instrumental"):
        return "", "纯音乐" if candidate and candidate.get("instrumental") else "无匹配"
    synced = candidate.get("syncedLyrics", "")
    if is_synced(synced):
        return synced, "同步 LRC"
    return candidate.get("plainLyrics", ""), "纯文本"
