"""User-requested playlist suggestions, verified playlist writes and local M3U8 export."""

import hashlib
import json
import re
import time
import unicodedata
import uuid
from collections import Counter
from pathlib import Path

import nd_ai
from nd_api import Access
from nd_manage import modifiable, named, playlists as list_playlists, short
from nd_sync import get_setting, put_setting

PAGE = 80
MAX_SONGS = 100_000
MAX_LOOKUPS = 30
CACHE_SECONDS = 90 * 86400
PRIVATE_METADATA = nd_ai.PRIVATE_METADATA
TAG_LABELS = {
    "bpm": "BPM / 节奏", "genre": "曲风 / 流派", "mood": "情绪", "voice": "人声",
    "language": "语言", "instruments": "乐器", "energy": "节奏与能量", "scene": "场景",
}
ALIASES = {
    "日语": ("日文", "日本語", "japanese", "ja", "jpn"),
    "英语": ("英文", "english", "en", "eng"),
    "中文": ("国语", "普通话", "mandarin", "zh"),
    "女声": ("female vocals", "female vocal", "female", "女歌手"),
    "男声": ("male vocals", "male vocal", "male", "男歌手"),
    "纯音乐": ("instrumental", "器乐", "无人声"),
    "原声音乐": ("soundtrack", "ost", "原声", "配乐", "电影原声", "游戏原声"),
    "二次元": ("anime", "acg", "动漫", "动画"),
    "现场": ("live", "现场版", "现场录音"),
    "翻唱": ("cover", "翻唱版"),
    "混音": ("remix", "混音版"),
    "摇滚": ("rock",),
    "爵士": ("jazz",),
    "电子": ("electronic", "electronica", "电子乐"),
    "古典": ("classical",),
    "流行": ("pop", "流行乐"),
    "日系流行": ("j-pop", "jpop", "日本流行"),
    "舒缓": ("relaxing", "轻松", "relaxed", "平静"),
    "夜晚": ("深夜", "夜间", "night"),
    "驾驶": ("开车", "driving", "驾车"),
    "钢琴": ("piano",),
    "抒情": ("ballad",),
    "快节奏": ("快歌", "uptempo", "fast", "高bpm"),
    "慢节奏": ("慢歌", "downtempo", "slow", "低bpm"),
    "中速": ("midtempo", "中等节奏"),
}
FUZZY_EXPANSIONS = {
    ("春节", "过年", "新年", "贺岁", "拜年"): ("春节", "过年", "新年", "贺岁", "喜庆", "恭喜", "发财", "好运", "吉祥", "团圆", "拜年", "欢快", "热闹", "红", "福", "春"),
    ("喜庆", "开心", "快乐", "欢快", "热闹"): ("喜庆", "开心", "快乐", "欢快", "愉快", "轻松", "阳光", "热闹", "派对", "舞曲", "Pop", "Dance"),
    ("开车", "驾驶", "公路"): ("开车", "驾驶", "公路", "节奏", "动感", "摇滚", "电子", "Rock", "Electronic", "快节奏"),
    ("夜晚", "深夜", "助眠", "睡觉", "安静", "放松"): ("夜晚", "安静", "舒缓", "轻音乐", "钢琴", "纯音乐", "治愈", "温柔", "Ambient", "Piano", "Acoustic", "慢节奏"),
    ("运动", "健身", "跑步"): ("运动", "健身", "跑步", "燃", "节奏", "动感", "摇滚", "电子", "Hip-Hop", "Rock", "Electronic", "快节奏"),
    ("伤感", "失恋", "难过", "emo"): ("伤感", "失恋", "温柔", "抒情", "慢歌", "民谣", "孤独", "Ballad", "Folk", "慢节奏"),
}


def norm(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


LEXICON = {norm(w): tag for tag, words in ALIASES.items() for w in words}


def canonical(s):
    key = norm(s)
    return LEXICON.get(key, key)


def expand_fuzzy_terms(terms):
    labels = {canonical(term): term for term in terms if term.strip()}
    # Match composite prompts such as 春节喜庆, without recursively expanding synonyms.
    original = tuple(labels)
    for triggers, related in FUZZY_EXPANSIONS.items():
        if any(word in term for term in original for word in triggers):
            for label in related:
                labels.setdefault(canonical(label), label)
    return set(labels), labels


def bounded(n, hi):
    if type(n) is not int or not 1 <= n <= hi:
        raise Access(f"请输入 1 至 {hi} 的整数")
    return n


def tempo_bucket(bpm):
    return "慢节奏" if bpm < 90 else "中速" if bpm < 120 else "快节奏"


def bpm_of(row):
    return row.get("bpm") or (row.get("ai") or {}).get("bpm")


def identity(row):
    return {k: row[k] for k in ("title", "artist", "album", "year", "duration", "bpm") if row.get(k)}


def signature(row):
    content = [row["id"], identity(row), row["size"], row["modified"], sorted(set(map(norm, row["native"])))]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def catalog_row(song, library):
    if (
        not isinstance(song, dict)
        or not song.get("id")
        or not song.get("title")
        or song.get("isDir")
        or song.get("missing")
        or song.get("isMissing")
        or any(k in song and str(song[k]) != library for k in ("musicFolderId", "libraryId"))
    ):
        return None
    row = {k: short(song.get(k), 180) for k in ("title", "artist", "album")}
    year, duration = str(song.get("year", "")), str(song.get("duration", ""))
    row.update(
        id=str(song["id"]),
        bpm=nd_ai.clean_bpm(song.get("bpm")),
        year=year if re.fullmatch(r"[0-9]{4}", year) else "",
        duration=duration if re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,5})?", duration) else "",
        size=short(song.get("size"), 20),
        modified=short(song.get("updated") or song.get("created"), 48),
    )
    genres = [short(song.get("genre"), 52)]
    genres_field = song.get("genres")
    for item in genres_field[:12] if isinstance(genres_field, list) else []:
        genres.append(short(item.get("name") if isinstance(item, dict) else item, 52))
    native = [t for t in dict.fromkeys(genres) if t]
    if re.search(r"\blive\b|现场版|演唱会|ライブ", row["title"] + " " + row["album"], re.IGNORECASE):
        native.append("现场")
    if re.search(r"\bremix\b|混音版", row["title"], re.IGNORECASE):
        native.append("混音")
    if re.search(r"\bcover\b|翻唱版", row["title"], re.IGNORECASE):
        native.append("翻唱")
    row["native"] = list(dict.fromkeys(native))
    row["signature"] = signature(row)
    # Local export only. Keep paths out of cache keys, summaries and AI inputs.
    row["rel_path"] = song.get("path") if isinstance(song.get("path"), str) else ""
    return row


def safe_metadata(row):
    # Tags may occasionally contain file paths, addresses or URLs. Keep these local.
    return (
        row["title"]
        and row["artist"]
        and not any(PRIVATE_METADATA.search(s) for s in (row["title"], row["artist"], row["album"]))
    )


def tag_map(row):
    tags = {}
    for label in row["native"]:
        tags[canonical(label)] = label
    for labels in (row.get("ai") or {}).get("tags", {}).values():
        for label in labels:
            tags.setdefault(canonical(label), label)
    if bpm := bpm_of(row):
        tags.setdefault(canonical(f"{bpm} BPM"), f"{bpm} BPM")
        bucket = tempo_bucket(bpm)
        tags.setdefault(canonical(bucket), bucket)
    return tags


def source(row):
    if row.get("ai"):
        return "联网资料" if row["ai"].get("sources") or row["ai"].get("web_used") else "模型推断"
    return "曲库标签" if row["native"] or row.get("bpm") else "待识别"


def brief(row, reason=""):
    return {
        "id": row["id"],
        "title": row["title"],
        "artist": row["artist"],
        "album": row["album"],
        "bpm": bpm_of(row),
        "tags": " · ".join(tag_map(row).values())[:230],
        "source": source(row),
        "reason": reason,
    }


# Consume ranges and bounds before treating a lone BPM as an approximate tempo.
_BPM_RANGE = r"(\d{2,3})\s*[-~～到至]\s*(\d{2,3})"
_BPM_LOWER = r"(?:>=?|大于|高于|超过)\s*(\d{2,3})"
_BPM_UPPER = r"(?:<=?|小于|低于)\s*(\d{2,3})"
_BPM_PATTERNS = (
    ("range", rf"(?<!\d){_BPM_RANGE}\s*bpm"),
    ("range", rf"bpm\s*[:：]?\s*{_BPM_RANGE}(?!\d)"),
    ("bpm_min", rf"{_BPM_LOWER}\s*bpm"),
    ("bpm_min", rf"bpm\s*{_BPM_LOWER}(?!\d)"),
    ("bpm_min", r"(?<!\d)(\d{2,3})\s*bpm(?:\+|\s*(?:以上|\+(?!\w)|起))"),
    ("bpm_max", rf"{_BPM_UPPER}\s*bpm"),
    ("bpm_max", rf"bpm\s*{_BPM_UPPER}(?!\d)"),
    ("bpm_max", r"(?<!\d)(\d{2,3})\s*bpm\s*(?:以下|以内)"),
    ("around", r"(?<!\d)(\d{2,3})\s*bpm"),
)


def local_rules(text):
    bounds = {}

    def consume(match):
        values = [int(value) for value in match.groups()]
        if all(30 <= n <= 300 for n in values):
            n = values[0]
            if kind == "range":
                bounds["bpm_min"], bounds["bpm_max"] = sorted(values)
            elif kind == "around":
                bounds.update(bpm_min=max(30, n - 10), bpm_max=min(300, n + 10))
            else:
                bounds[kind] = n
        return " "

    for kind, pattern in _BPM_PATTERNS:
        text = re.sub(pattern, consume, text, flags=re.IGNORECASE)
    wanted, blocked, required = [], [], []
    for term in re.split(r"[,，、;；\s]+", text):
        if not term:
            continue
        negative = re.match(r"^(?:-|不要|排除|去掉|不含)(.+)", term)
        if term.startswith("+") and len(term) > 1:
            required.append(term[1:])
        elif negative:
            blocked.append(negative[1])
        else:
            wanted.append(term)
    return {"require": required, "prefer": wanted, "exclude": blocked, **bounds}


def matches_filters(keys, patterns):
    return patterns["require"] <= keys and not keys & patterns["exclude"]


def rank(rows, rules, seeds, count, per_artist, *, fuzzy=False):
    """Hard filters first. Rank by shared, human-readable traits, never by an AI-supplied ID."""
    patterns = {k: set(map(canonical, rules[k])) for k in ("require", "prefer", "exclude")}
    bpm_min, bpm_max = rules.get("bpm_min"), rules.get("bpm_max")
    has_bpm = bpm_min is not None or bpm_max is not None
    ref = Counter(t for sid in seeds for t in tag_map(rows[sid]))
    if seeds and not ref:
        raise Access("参考曲还没有特征，请先识别曲风或换一首有标签的歌曲")
    if not ref and not any(patterns.values()) and not has_bpm:
        raise Access("请输入偏好或选一首参考曲")
    needles = {}
    if fuzzy and rules["prefer"]:
        _, labels = expand_fuzzy_terms(rules["prefer"])
        # Use full genre names for substring matching. Short aliases like "en" are tag-only.
        for key, label in labels.items():
            needles[key] = {key, norm(label)}
            needles[key].update(norm(alias) for alias in ALIASES.get(key, ()) if len(alias) >= 3)
    ranked = []
    for sid, row in rows.items():
        if sid in seeds:
            continue
        if has_bpm:
            bpm = bpm_of(row)
            if (
                bpm is None
                or (bpm_min is not None and bpm < bpm_min)
                or (bpm_max is not None and bpm > bpm_max)
            ):
                continue
        tags = tag_map(row)
        keys = set(tags)
        if not matches_filters(keys, patterns):
            continue
        matched = keys & (patterns["prefer"] | patterns["require"])
        common = keys & ref.keys()
        hits = []
        if needles:
            fields = "\n".join(map(norm, (row["title"], row["artist"], row["album"], *tags.values())))
            for key, variants in needles.items():
                if key not in matched and (key in keys or any(word in fields for word in variants)):
                    hits.append(key)
                    if len(hits) == 2:  # Even multiple fuzzy hits rank below one exact tag.
                        break
        if (ref or patterns["prefer"] or patterns["require"]) and not (common or matched or hits or has_bpm):
            continue
        score = len(matched) * 3 + 4 * sum(ref[t] for t in common) / max(1, len(ref) * len(seeds))
        reason = "、".join(tags[k] for k in tags if k in matched | common)
        if hits:
            score += len(hits)
            key = hits[0]
            kind = "关键词" if key in patterns["prefer"] else "氛围联想"
            reason = reason or f"{kind}「{labels[key]}」"
        if has_bpm:
            score += 2
            tempo = f"{bpm} BPM"
            if tempo not in reason:
                reason = f"{reason} · {tempo}" if reason else tempo
        ranked.append((-score, norm(row["title"]), sid, reason or "已排除指定标签"))
    out, repeats = [], Counter()
    used = {(norm(rows[k]["title"]), norm(rows[k]["artist"])) for k in seeds}
    for _, title, sid, reason in sorted(ranked):
        row = rows[sid]
        artist = norm(row["artist"])
        if (artist and repeats[artist] >= per_artist) or (title, artist) in used:
            continue
        used.add((title, artist))
        repeats[artist] += 1
        out.append(brief(row, reason))
        if len(out) == count:
            break
    return out


_LINE_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def _m3u_text(text):
    return _LINE_CONTROLS.sub(" ", text).strip()


def _m3u_relative(raw):
    if not isinstance(raw, str) or not raw.strip() or _LINE_CONTROLS.search(raw):
        return ""
    path = raw.replace("\\", "/")
    if path.startswith("//"):
        return ""
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if not parts or not parts[0].strip() or ":" in parts[0] or any(part.strip() == ".." for part in parts):
        return ""
    relative = "/".join(parts)
    # A file starting with '#' would otherwise become a playlist directive.
    return "./" + relative if relative.lstrip().startswith("#") else relative


def _m3u_root(d):
    raw = d.profile.get("root") or (get_setting(d, "sync") or {}).get("local") or ""
    if isinstance(raw, str) and raw.strip():
        try:
            root = Path(raw).resolve()
            if root.is_dir():
                return root
        except (OSError, ValueError, RuntimeError):
            pass
    return None


def _m3u_local_file(root, relative):
    if root is not None and relative:
        try:
            candidate = (root / relative).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                return _m3u_text(str(candidate))
        except (OSError, ValueError, RuntimeError):
            pass
    return ""


def _playlist_ids(playlist):
    return [str(s["id"]) for s in playlist.get("entry") or [] if isinstance(s, dict) and s.get("id")]


class Mix:
    def __init__(self, engine):
        self.engine = engine
        self.reset()

    def reset(self):
        self.rows = {}
        self.curated = {}
        self.hotspots_cache = []
        self.owner = self.plan = self.approval = None
        self.partial = False

    def check(self):
        if self.engine.stop.is_set() or (self.engine.cancel and self.engine.cancel.is_set()):
            raise InterruptedError()

    def progress(self, text):
        self.engine.progress({"stage": "smart", "detail": text})

    def quota(self, d, daily, charge=False):
        today = time.strftime("%Y-%m-%d")
        raw = d.flag("smart-usage").split("/")
        used = int(raw[1]) if len(raw) == 2 and raw[0] == today else 0
        if charge:
            if used >= daily:
                raise Access("此连接今日 AI 请求已达上限，可继续使用已有标签")
            d.set_flag("smart-usage", f"{today}/{used + 1}")
            used += 1
        return max(daily - used, 0)

    def charge(self, d, cfg):
        self.check()
        self.quota(d, cfg["daily"], True)

    def info(self, d):
        cfg = get_setting(d, "smart")
        public = {k: v for k, v in cfg.items() if k != "secret"}
        daily = cfg.get("daily", 30)
        return dict(
            public, configured=bool(cfg), remaining=self.quota(d, daily), used=500 - self.quota(d, 500),
            curate_chunk=nd_ai.CURATE_CHUNK, enrich_batch=nd_ai.ENRICH_BATCH,
            enrich_web_batch=nd_ai.ENRICH_WEB_BATCH, web_providers=list(nd_ai.WEB_PROVIDERS),
            tag_labels=dict(TAG_LABELS),
        )

    def configure(self, d, provider, base, model, secret, web, daily, test=False):
        old = get_setting(d, "smart")
        if not secret:
            if provider != old.get("provider") or base.strip().rstrip("/") != old.get("base"):
                raise Access("切换服务或地址后，请重新输入 API Key")
            secret = old["secret"]
        cfg = nd_ai.settings(provider, base, model.strip(), secret.strip(), web, daily)
        if test:
            # A single rule parsing request, no access to Navidrome and no web search.
            nd_ai.analyze(
                cfg, description="选一些摇滚歌曲，不要现场版", before_call=lambda: self.charge(d, cfg)
            )
            return self.info(d)
        put_setting(d, "smart", cfg)
        self.approval = None
        return self.info(d)

    def scan(self, d):
        self.reset()
        lib = d.profile["library"]
        self.check()
        d.api.ensure_folder(d.profile)
        rows = {}
        offset = 0
        while offset < MAX_SONGS:
            self.check()
            page = (
                d.api.request(
                    "search3",
                    query="",
                    musicFolderId=lib,
                    songOffset=offset,
                    songCount=200,
                    albumCount=0,
                    artistCount=0,
                )["searchResult3"].get("song")
                or []
            )
            if not page:
                break
            old = len(rows)
            for song in page:
                row = catalog_row(song, lib)
                if row:
                    rows[row["id"]] = row
            offset += len(page)
            if len(rows) == old:
                self.partial = True
                break
            self.progress(f"正在读取曲库，已找到 {len(rows)} 首")
        else:
            self.partial = True
        by_hash = {row["signature"]: row for row in rows.values()}
        now = time.time()
        until = now - CACHE_SECONDS
        with d.db:
            d.db.execute("DELETE FROM mw_traits WHERE saved < ?", (until,))
        for rec in d.db.execute("SELECT signature, payload FROM mw_traits"):
            row = by_hash.get(rec[0])
            if row:
                self.check()
                row["ai"] = d.store.vault.open(d.key, "traits-" + rec[0], rec[1])
        saved = get_setting(d, "smart_hotspots")
        if (
            isinstance(saved, dict)
            and type(saved.get("saved")) in (int, float)
            and until <= saved["saved"] <= now
            and isinstance(saved.get("keywords"), list)
        ):
            self.hotspots_cache = nd_ai.clean_hotspots(saved["keywords"])
        self.check()
        self.rows, self.owner = rows, d.key
        return self.page()

    def page(self, query="", offset=0):
        if type(offset) is not int or offset < 0 or len(query) > 160:
            raise Access("无效的筛选条件")
        match = norm(query)
        result = []
        groups = Counter()
        for row in self.rows.values():
            tags = tag_map(row)
            groups.update(tags.keys())
            if (
                not match
                or canonical(match) in tags
                or match
                in norm(
                    " ".join([row["title"], row["artist"], row["album"], *tags.values(), source(row)])
                )
            ):
                result.append(row)
        return {
            "songs": [brief(row) for row in result[offset : offset + PAGE]],
            "offset": offset,
            "total": len(self.rows),
            "matches": len(result),
            "partial": self.partial,
            "cached": sum(bool(row.get("ai")) for row in self.rows.values()),
            "uncached": sum(1 for r in self.rows.values() if safe_metadata(r) and not r.get("ai")),
            "with_bpm": sum(1 for r in self.rows.values() if bpm_of(r)),
            "groups": [name for name, _ in groups.most_common(80)],
            "hotspots": list(self.hotspots_cache),
        }

    def _library_summary(self) -> dict:
        tag_counts, artist_counts = Counter(), Counter()
        tempo_counts, decade_counts = Counter(), Counter()
        labels, bpms = {}, []
        for row in self.rows.values():
            for key, label in tag_map(row).items():
                if not key or re.fullmatch(r"\d{2,3}\s*bpm", label, re.IGNORECASE):
                    continue
                if nd_ai.safe_hotspot_label(label):
                    labels.setdefault(key, key if key in ALIASES else label)
                    tag_counts[key] += 1
            artist = row["artist"].strip()
            if artist and nd_ai.safe_hotspot_label(artist):
                artist_counts[artist] += 1
            if bpm := bpm_of(row):
                bpms.append(bpm)
                tempo_counts[tempo_bucket(bpm)] += 1
            if re.fullmatch(r"\d{4}", row["year"]):
                decade_counts[f"{row['year'][:3]}0s"] += 1

        summary = {
            "total": len(self.rows),
            "cached": sum(bool(r.get("ai")) for r in self.rows.values()),
            "top_tags": [{"tag": labels[key], "count": count} for key, count in tag_counts.most_common(30)],
            "top_artists": [{"artist": artist, "count": count} for artist, count in artist_counts.most_common(15)],
        }
        if tempo_counts:
            summary["tempo"] = dict(tempo_counts)
            summary["avg_bpm"] = round(sum(bpms) / len(bpms))
        if decade_counts:
            summary["decades"] = dict(decade_counts.most_common(6))
        return summary

    def hotspots(self, d):
        self.check()
        d.api.ensure_folder(d.profile)
        cfg = get_setting(d, "smart")
        if not cfg:
            raise Access("请先在 AI 设置中配置接口")
        if not self.rows:
            raise Access("当前曲库没有可用于整理热词的歌曲")
        self.progress("正在汇总曲库高频特征并生成动态热词…")
        summary = self._library_summary()
        keywords = nd_ai.hotspots(cfg, summary=summary, before_call=lambda: self.charge(d, cfg))
        put_setting(d, "smart_hotspots", {
            "keywords": keywords, "saved": time.time(), "model": cfg["model"], "total": len(self.rows),
        })
        self.hotspots_cache = keywords
        return {"hotspots": keywords, "config": self.info(d)}

    def prepare(self, d, ids=None, limit=30, batch=False, scope="ids", use_web=None):
        self.approval = None
        bounded(limit, 2000 if batch else MAX_LOOKUPS)
        cfg = get_setting(d, "smart")
        if not cfg:
            raise Access("请先配置 AI 接口")
        remaining = self.quota(d, cfg["daily"])
        if batch:
            effective_web = bool(cfg["web"] if use_web is None else use_web and cfg["web"])
            batch_size = nd_ai.enrich_batch_size(cfg, use_web=effective_web)
            if effective_web and cfg["provider"] == "deepseek":
                max_tracks = remaining // 2
            else:
                max_tracks = remaining * batch_size
        else:
            effective_web = cfg["web"]
            units = nd_ai.requests_per_track(cfg)
            max_tracks = remaining // units
        if max_tracks <= 0:
            raise Access("此连接的今日请求额度不足，可使用已有标签")
        n = min(limit, max_tracks)
        if batch and scope == "library":
            pool = list(self.rows)
        elif not batch or scope == "ids":
            max_ids = max(PAGE, len(self.rows)) if batch else PAGE
            if not isinstance(ids, list) or len(ids) > max_ids:
                raise Access("请仅选择当前页的歌曲")
            try:
                pool = list(dict.fromkeys(ids))
            except TypeError:
                raise Access("曲目已过期，请重新读取曲库") from None
        else:
            raise Access("无效的识别范围")
        chosen = []
        for sid in pool:
            if sid not in self.rows:
                raise Access("曲目已过期，请重新读取曲库")
            row = self.rows[sid]
            ai = row.get("ai")
            if not safe_metadata(row) or (
                ai and (not effective_web or ai.get("sources") or (batch and ai.get("web_used")))
            ):
                continue
            chosen.append(sid)
            if len(chosen) == n:
                break
        if not chosen:
            raise Access("没有可识别的曲目。已跳过缓存命中、缺少艺人或疑似含路径的歌曲")
        token = uuid.uuid4().hex
        if batch:
            self.approval = (token, time.monotonic() + 300, chosen, True, effective_web)
            return {
                "token": token, "tracks": [identity(self.rows[k]) for k in chosen[:PAGE]],
                "total_tracks": len(chosen), "batch": True, "batch_size": batch_size,
                "use_web": effective_web,
                "requests": nd_ai.enrich_batches(cfg, len(chosen), use_web=effective_web),
                "config": self.info(d),
            }
        self.approval = (token, time.monotonic() + 300, chosen)
        return {
            "token": token,
            "tracks": [identity(self.rows[k]) for k in chosen],
            "requests": len(chosen) * units,
            "config": self.info(d),
        }

    def enrich(self, d, token):
        pending, self.approval = self.approval, None
        if not pending or token != pending[0] or time.monotonic() > pending[1]:
            raise Access("识别计划已过期，请重新选择")
        self.check()
        d.api.ensure_folder(d.profile)
        cfg = get_setting(d, "smart")
        ids, added, skipped = pending[2], 0, 0
        batch_mode, effective_web = pending[3:] if len(pending) == 5 else (False, None)
        use_web = bool(cfg["web"] if effective_web is None else effective_web and cfg["web"])
        batch_size = nd_ai.enrich_batch_size(cfg, use_web=use_web) if batch_mode else 1
        total_batches = (len(ids) + batch_size - 1) // batch_size
        self.plan = None
        error = ""
        for idx, processed in enumerate(range(0, len(ids), batch_size), 1):
            self.check()
            chunk = [self.rows[sid] for sid in ids[processed : processed + batch_size]]
            try:
                if batch_size == 1:
                    row = chunk[0]
                    self.progress(f"正在识别 {idx}/{len(ids)}   ·   {row['title']}")
                    traits = nd_ai.analyze(
                        cfg, track=identity(row), use_web=use_web, before_call=lambda: self.charge(d, cfg)
                    )
                    matches = {1: traits}
                else:
                    self.progress(f"正在批量识别 {processed}/{len(ids)} 首（第 {idx}/{total_batches} 批）…")
                    tracks = []
                    for i, row in enumerate(chunk, 1):
                        track = dict(identity(row), id=i)
                        if row["native"] and not PRIVATE_METADATA.search(row["native"][0]):
                            track["genre"] = row["native"][0]
                        tracks.append(track)
                    matches = nd_ai.analyze_batch(
                        cfg, tracks=tracks, use_web=use_web, before_call=lambda: self.charge(d, cfg)
                    )
            except Access as exc:
                error = str(exc)
                break
            for i, row in enumerate(chunk, 1):
                traits = matches.get(i)
                if not traits:
                    skipped += 1
                    continue
                sig = row["signature"]
                sealed = d.store.vault.seal(d.key, "traits-" + sig, traits)
                with d.db:
                    d.db.execute(
                        "INSERT OR REPLACE INTO mw_traits VALUES(?,?,?)", (sig, time.time(), sealed)
                    )
                row["ai"] = traits
                added += 1
        self.check()
        return {"added": added, "skipped": skipped, "error": error, "config": self.info(d)}

    def preview(self, d, text, seeds, count, per_artist, use_ai=False, fuzzy=False):
        self.plan = None
        self.check()
        bounded(count, 100)
        bounded(per_artist, 100)
        if len(text) > 400 or len(seeds) > 3 or any(k not in self.rows for k in seeds):
            raise Access("描述最多 400 字，参考曲最多 3 首")
        d.api.ensure_folder(d.profile)
        if use_ai:
            cfg = get_setting(d, "smart")
            if not cfg or not text.strip():
                raise Access("请配置 API 并输入歌单描述")
            rules = nd_ai.analyze(cfg, description=text, before_call=lambda: self.charge(d, cfg))
        else:
            rules = local_rules(text)
        count = rules.get("count", count)
        per_artist = rules.get("per_artist", per_artist)
        selected = rank(self.rows, rules, set(seeds), count, per_artist, fuzzy=fuzzy and not use_ai)
        self.curated = {}
        return self._preview_plan(d, selected, count, per_artist, rules)

    def curate(self, d, text, seeds, count, per_artist, use_web=False):
        self.plan = None
        self.check()
        bounded(count, 100)
        bounded(per_artist, 100)
        if not isinstance(text, str) or not text.strip() or len(text) > 400:
            raise Access("请用 1 至 400 个字描述歌单")
        if (
            not isinstance(seeds, list) or len(seeds) > 3
            or any(not isinstance(k, str) or k not in self.rows for k in seeds)
        ):
            raise Access("请从当前曲库选择最多 3 首参考曲")
        d.api.ensure_folder(d.profile)
        cfg = get_setting(d, "smart")
        if not cfg:
            raise Access("请先在 AI 设置中配置接口")

        catalog, index = [], {}
        for sid, row in self.rows.items():
            self.check()
            if sid in seeds or not safe_metadata(row):
                continue
            genre = row["native"][0] if row["native"] else ""
            if PRIVATE_METADATA.search(genre):
                continue
            i = len(catalog) + 1
            index[i] = (sid, row)
            item = {
                "id": i, "title": row["title"], "artist": row["artist"],
                "year": row["year"], "genre": genre,
            }
            if bpm := bpm_of(row):
                item["bpm"] = bpm
            if row.get("ai"):
                tags = row["ai"].get("tags", {})
                traits = dict.fromkeys(
                    label
                    for key in ("genre", "mood", "energy", "scene", "language", "voice")
                    for label in tags.get(key, [])
                    if label and not PRIVATE_METADATA.search(label)
                )
                traits_text = "/".join(list(traits)[:6])[:60]
                if traits_text:
                    item["traits"] = traits_text
            catalog.append(item)
        if not catalog:
            raise Access("当前曲库没有可供 AI 挑选的歌曲")
        needed = nd_ai.curate_batches(cfg, len(catalog), use_web=use_web)
        rem = self.quota(d, cfg["daily"])
        if rem < needed:
            raise Access(f"今日 AI 额度不足（需 {needed} 次，剩余 {rem} 次）")
        result = nd_ai.curate(
            cfg, description=text, catalog=catalog, count=count, per_artist=per_artist,
            use_web=use_web, before_call=lambda: self.charge(d, cfg), progress=self.progress,
        )
        self.check()
        selected, repeats, self.curated = [], Counter(), {}
        used = {(norm(self.rows[k]["title"]), norm(self.rows[k]["artist"])) for k in seeds}
        sources = result["sources"]
        for pick in result["picks"]:
            sid, row = index[pick["id"]]
            title, artist = norm(row["title"]), norm(row["artist"])
            if (title, artist) in used or repeats[artist] >= per_artist:
                continue
            used.add((title, artist))
            repeats[artist] += 1
            self.curated[sid] = {
                "reason": pick["reason"], "sources": sources,
                "model": cfg["model"], "provider": cfg["provider"],
            }
            item = brief(row, pick["reason"])
            item["source"] = "AI 联网精选" if sources else "AI 精选"
            selected.append(item)
            if len(selected) == count:
                break

        rules = {"require": [], "prefer": [text], "exclude": []}
        plan = self._preview_plan(d, selected, count, per_artist, rules)
        out = dict(plan, summary=result["summary"], sources=sources, mode="curate")
        if result.get("warning"):
            out["warning"] = result["warning"]
        return out

    def _preview_plan(self, d, selected, count, per_artist, rules):
        self.check()
        token = uuid.uuid4().hex
        filters = {k: set(map(canonical, rules[k])) for k in ("require", "exclude")}
        ids = [row["id"] for row in selected]
        fingerprints = {sid: (self.rows[sid]["signature"], set(tag_map(self.rows[sid]))) for sid in ids}
        self.plan = (token, time.monotonic() + 1800, ids, filters, fingerprints)
        return {
            "token": token,
            "songs": selected,
            "count": count,
            "per_artist": per_artist,
            "rules": rules,
            "config": self.info(d),
        }

    def _preview_selection(self, token, ids, *, exporting=False):
        if not self.plan or token != self.plan[0] or time.monotonic() > self.plan[1]:
            raise Access("歌单预览已失效，请重新生成")
        error = "只能导出预览中的歌曲，请重新生成" if exporting else "只能保存预览中的歌曲，请重新生成"
        if not isinstance(ids, list) or not ids or not all(isinstance(sid, str) for sid in ids):
            raise Access(error)
        selected = set(ids)
        if ids != [k for k in self.plan[2] if k in selected]:
            raise Access(error)
        if exporting and any(sid not in self.rows for sid in ids):
            raise Access(error)
        return selected

    def _verify_preview_ids(self, d, token, ids):
        remaining = self._preview_selection(token, ids)
        filters, fingerprints = self.plan[3:]
        d.api.ensure_folder(d.profile)
        # Re-read the scoped catalog rather than trusting stale song IDs or a UI-supplied list.
        seen = set()
        offset = 0
        while remaining and offset < MAX_SONGS:
            self.check()
            page = (
                d.api.request(
                    "search3",
                    query="",
                    musicFolderId=d.profile["library"],
                    songOffset=offset,
                    songCount=200,
                    albumCount=0,
                    artistCount=0,
                )["searchResult3"].get("song")
                or []
            )
            if not page:
                break
            previous = len(seen)
            for song in page:
                row = catalog_row(song, d.profile["library"])
                if row:
                    seen.add(row["id"])
                if row and row["id"] in remaining:
                    sid = row["id"]
                    # Cached traits apply only to the same catalog signature.
                    if row["signature"] == self.rows[sid]["signature"] and self.rows[sid].get("ai"):
                        row["ai"] = self.rows[sid]["ai"]
                    keys = set(tag_map(row))
                    if not matches_filters(keys, filters) or (row["signature"], keys) != fingerprints[sid]:
                        raise Access("部分歌曲已变化或无法访问，请重新读取曲库")
                    remaining.remove(sid)
            if len(seen) == previous:
                break
            offset += len(page)
        if remaining:
            raise Access("部分歌曲已变化或无法访问，请重新读取曲库")

    def save(self, d, token, name, ids):
        name = named(name)
        self._verify_preview_ids(d, token, ids)
        lists = d.api.request("getPlaylists")["playlists"].get("playlist") or []
        if any(norm(p.get("name", "")) == norm(name) for p in lists):
            raise Access("已存在同名歌单，请换一个名称")
        self.check()
        self.plan = None
        try:
            playlist = d.api.request("createPlaylist", name=name, songId=ids)["playlist"]
            saved = d.api.request("getPlaylist", id=playlist["id"])["playlist"]
            if (
                saved.get("owner") != d.profile["user"]
                or saved.get("name") != name
                or [str(s["id"]) for s in saved.get("entry", [])] != ids
            ):
                raise ValueError()
        except (RuntimeError, KeyError, TypeError, ValueError, OSError):
            raise Access("创建结果未能确认，请先查看服务器歌单，避免重复创建") from None
        return {"name": name, "count": len(ids)}

    def playlists(self, d):
        d.api.ensure_folder(d.profile)
        return [p for p in list_playlists(d) if p["writable"]]

    def append(self, d, token, playlist, ids):
        if not isinstance(playlist, str) or not playlist.strip():
            raise Access("请选择有效的歌单")
        self._verify_preview_ids(d, token, ids)
        p = d.api.request("getPlaylist", id=playlist)["playlist"]
        if not isinstance(p, dict) or str(p.get("id")) != playlist or not modifiable(d, p):
            raise Access("只能追加到自己拥有的普通歌单")
        existing = set(_playlist_ids(p))
        to_add = [sid for sid in ids if sid not in existing]
        skipped = len(ids) - len(to_add)
        if not to_add:
            raise Access("预览中的歌曲已全部在该歌单中")
        self.check()
        self.plan = None
        try:
            d.api.request("updatePlaylist", playlistId=playlist, songIdToAdd=to_add)
            saved = d.api.request("getPlaylist", id=playlist)["playlist"]
            if (
                not isinstance(saved, dict)
                or saved.get("owner") != d.profile["user"]
                or str(saved.get("id")) != playlist
            ):
                raise ValueError()
            saved_ids = _playlist_ids(saved)
            if len(saved_ids) < len(to_add) or saved_ids[-len(to_add):] != to_add:
                raise ValueError()
        except (RuntimeError, KeyError, TypeError, ValueError, OSError):
            raise Access("追加结果未能确认，请先查看服务器歌单，避免重复追加") from None
        return {
            "name": short(saved.get("name") or p.get("name") or ""),
            "added": len(to_add), "skipped": skipped, "total": len(saved_ids),
        }

    def export_m3u8(self, d, token, ids, name=""):
        self._preview_selection(token, ids, exporting=True)
        root = _m3u_root(d)
        lines = ["#EXTM3U"]
        if isinstance(name, str) and (label := _m3u_text(name)):
            lines.append(f"#PLAYLIST:{label[:120]}")
        local_paths = relative_paths = fallback_paths = 0
        for sid in ids:
            row = self.rows[sid]
            try:
                seconds = float(row.get("duration"))
                duration = round(seconds) if seconds >= 0 else -1
            except (TypeError, ValueError, OverflowError):
                duration = -1
            display = _m3u_text(f"{row['artist']} - {row['title']}" if row.get("artist") else row["title"])
            relative = _m3u_relative(row.get("rel_path"))
            path = _m3u_local_file(root, relative)
            if path:
                local_paths += 1
            elif relative:
                path = relative
                relative_paths += 1
            else:
                path = re.sub(r"[/\\:]", "-", display).lstrip("# ")
                if path in ("", ".", ".."):
                    path = "Unknown"
                fallback_paths += 1
            lines.extend((f"#EXTINF:{duration},{display}", path))
        return {
            "content": "\n".join(lines) + "\n", "count": len(ids),
            "local_paths": local_paths, "relative_paths": relative_paths, "fallback_paths": fallback_paths,
        }

    def handle(self, d, action, **args):
        if action == "info":
            return self.info(d)
        if action in ("configure", "test"):
            return self.configure(d, test=action == "test", **args)
        if action == "forget":
            put_setting(d, "smart", {})
            self.approval = None
            return self.info(d)
        with d.db:
            d.db.execute(
                "CREATE TABLE IF NOT EXISTS mw_traits(signature TEXT PRIMARY KEY, saved REAL, payload TEXT)"
            )
        if action == "clear":
            with d.db:
                d.db.execute("DELETE FROM mw_traits")
            put_setting(d, "smart_hotspots", {})
            self.reset()
            return
        if action == "scan":
            return dict(self.scan(d), config=self.info(d))
        if self.owner != d.key:
            raise Access("请先读取当前连接的曲库")
        if action == "page":
            return self.page(**args)
        if action == "detail":
            if args["song"] not in self.rows:
                raise Access("当前曲库未找到这首歌")
            row = self.rows[args["song"]]
            return dict(
                brief(row), native=row["native"], ai=row.get("ai"),
                bpm_source="曲库标签" if row.get("bpm") else ("AI 估算" if bpm_of(row) else ""),
                curated=getattr(self, "curated", {}).get(args["song"]),
            )
        if action == "play":
            song = args["song"]
            if song not in self.rows:
                raise Access("请先选择曲目")
            d.api.ensure_folder(d.profile)
            old = self.engine.search
            try:
                self.engine.search = (d.key, {song})
                return self.engine.play(d, song)
            finally:
                self.engine.search = old
        if action not in (
            "prepare", "enrich", "preview", "curate", "save", "hotspots", "playlists", "append", "export_m3u8",
        ):
            raise Access("智能歌单操作无效")
        return getattr(self, action)(d, **args)
