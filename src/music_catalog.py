"""Public Apple Music and iTunes catalogue metadata."""
import json
import re
import subprocess
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from music_core import ffmpeg_subprocess_kwargs


STOREFRONTS = ("cn", "hk", "tw", "jp", "us", "gb", "kr")


def request_json(endpoint, parameters, timeout=20):
    url = "https://itunes.apple.com/" + endpoint + "?" + urlencode(parameters)
    request = Request(url, headers={"User-Agent": "MusicWorkbench/0.2", "Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(8 * 1024 * 1024).decode("utf-8"))


def request_ssr(url, timeout=20):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ("music.apple.com", "beta.music.apple.com"):
        raise ValueError("请使用 music.apple.com 的链接")
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,ja;q=0.8,en;q=0.7",
    })
    with urlopen(request, timeout=timeout) as response:
        html = response.read(12 * 1024 * 1024).decode("utf-8", errors="replace")
    match = re.search(r"""<script\b[^>]*\sid=["']serialized-server-data["'][^>]*>(.*?)</script>""", html, re.I | re.S)
    try:
        payload = json.loads(match[1] if match else "")
    except ValueError as exc:
        raise ValueError("Apple Music 页面未返回目录数据") from exc
    pages = payload.get("data") if isinstance(payload, dict) else payload
    sections = []
    if isinstance(pages, list) and pages and isinstance(pages[0], dict):
        data = pages[0].get("data")
        if isinstance(data, dict) and isinstance(data.get("sections"), list):
            sections = [section for section in data["sections"] if isinstance(section, dict)]
    ld = []
    for script in re.findall(r"""<script\b[^>]*\stype=["']application/ld\+json["'][^>]*>(.*?)</script>""", html, re.I | re.S):
        try:
            value = json.loads(script)
        except ValueError:
            continue
        ld.extend(value if isinstance(value, list) else [value])
    return sections, ld


def extract_apple_music_url(query):
    query = query.strip()
    markdown = re.fullmatch(r"\[[^\]]*\]\((https?://[^)]+)\)", query, re.I)
    if markdown:
        query = markdown[1]
    match = re.search(r"""https?://(?:beta\.)?music\.apple\.com/[^\s<>)"'，,；;]+""", query, re.I)
    if match:
        parts = urlsplit(match[0].rstrip(""".,;:'")>!?，。；：、！？~～】）》」』"""))
        return urlunsplit(("https", "music.apple.com", parts.path, parts.query, parts.fragment))
    if query.lower().startswith(("http://", "https://")):
        raise ValueError("请使用 music.apple.com 的链接")
    return ""


def query_variants(query):
    raw = " ".join(re.sub(r"[\ufeff\u200b-\u200d]", "", query).split())
    cleaned = re.sub(r"[《》〈〉「」『』【】〔〕〖〗“”‘’]+", " ", raw)
    cleaned = " ".join(re.sub(r"(?:\s+[-—–·/|｜~～]+\s+|[—–·｜]+)", " ", cleaned).split())
    noise = (r"\s*(?:\([^)]*(?:feat\.?|ft\.?|live|ver\.?|version|remix|inst|伴奏|现场)[^)]*\)"
             r"|（[^）]*(?:feat\.?|ft\.?|live|版|伴奏|现场)[^）]*）|\[[^\]]*\])")
    stripped = " ".join(re.sub(noise, " ", cleaned, flags=re.I).split())
    return list(dict.fromkeys(term for term in (cleaned, raw, stripped) if term))


def format_artwork_url(artwork_obj, size=100):
    artwork = artwork_obj or {}
    url = (artwork.get("dictionary") or {}).get("url") or artwork.get("url") or ""
    return (url.replace("{w}", str(size)).replace("{h}", str(size)).replace("{c}", "bb")
            .replace("{f}", "jpg").replace("http://", "https://"))


def _numeric(value):
    return int(value) if re.fullmatch(r"[0-9]+", str(value)) else None


def _extract_adam_id(item):
    descriptor = item.get("contentDescriptor") or {}
    identifier = _numeric((descriptor.get("identifiers") or {}).get("storeAdamID"))
    if identifier:
        return identifier
    for value in (item.get("id"), descriptor.get("url"), item.get("url")):
        if value:
            parts = urlsplit(str(value))
            single = parse_qs(parts.query).get("i", [None])[0]
            match = re.search(r"(\d+)/?$", parts.path)
            if _numeric(single) or match:
                return _numeric(single) or int(match[1])
    return None


def _extract_artist(item, strip_kind_prefix=False):
    names = [link.get("title", "").strip() for link in item.get("subtitleLinks") or []]
    artist = ", ".join(filter(None, names)) or item.get("artists") or item.get("artistName")
    if artist:
        return artist if isinstance(artist, str) else ", ".join(name for name in artist if isinstance(name, str))
    if strip_kind_prefix:
        return re.split(r"[·•\u202f]", item.get("subtitle") or "")[-1].strip()
    return ""


def _extract_collection_id_from_url(url):
    match = re.search(r"/album/(?:[^/?]+/)?(\d+)(?=[/?#]|$)", url)
    return int(match[1]) if match else None


def _song_album_id(item):
    play = item.get("playAction") or {}
    first = (play.get("items") or [{}])[0]
    container = play.get("containerContentDescriptor") or {}
    album = (_extract_collection_id_from_url(item["contentDescriptor"].get("url") or "")
             or _numeric((first.get("contentDescriptor") or {}).get("albumID"))
             or _numeric((container.get("identifiers") or {}).get("storeAdamID")))
    if album:
        return album
    segues = item.get("segues") or item.get("segue") or []
    for segue in [segues] if isinstance(segues, dict) else segues:
        destination = segue.get("destination") or {}
        descriptor = destination.get("contentDescriptor") or {}
        if descriptor.get("kind") == "album":
            return _extract_adam_id(destination)
    return None


def _section_items(sections, kind):
    for section in sections:
        if section.get("itemKind") == kind:
            yield from section.get("items") or []


def _album(item, identifier, country, top=False):
    title_link = (item.get("titleLinks") or [{}])[0]
    album = dict(wrapperType="collection", collectionType="Album", collectionId=identifier,
                 collectionName=(None if top else title_link.get("title")) or item.get("title", ""),
                 artistName=_extract_artist(item, top), artworkUrl100=format_artwork_url(item.get("artwork")),
                 collectionViewUrl=(item.get("contentDescriptor") or {}).get("url", ""), country=country)
    count = item.get("trackCount")
    if isinstance(count, int) and count > 0:
        album["trackCount"] = count
    return album


def _song(item, identifier, country, top=False):
    duration = item.get("duration")
    return dict(wrapperType="track", kind="song", trackId=identifier, trackName=item.get("title", ""),
                artistName=_extract_artist(item, top), trackViewUrl=(item.get("contentDescriptor") or {}).get("url", ""),
                artworkUrl100=format_artwork_url(item.get("artwork")), country=country,
                trackTimeMillis=int(duration) if isinstance(duration, (int, float)) and duration > 0 else 0)


def parse_ssr_search(sections, country):
    shelf = {}
    for item in _section_items(sections, "squareLockup"):
        identifier = _extract_adam_id(item)
        if identifier and (item.get("contentDescriptor") or {}).get("kind") == "album":
            shelf.setdefault(identifier, _album(item, identifier, country))
    songs, albums = {}, {}
    for section_kind in ("topSearchLockup", "trackLockup"):
        top = section_kind == "topSearchLockup"
        for item in _section_items(sections, section_kind):
            kind = (item.get("contentDescriptor") or {}).get("kind")
            identifier = _extract_adam_id(item)
            if not identifier:
                continue
            if kind == "song" and identifier not in songs:
                album_id = _song_album_id(item)
                song = _song(item, identifier, country, top)
                song.update(collectionId=album_id, collectionName=shelf.get(album_id, {}).get("collectionName", ""))
                songs[identifier] = song
            elif top and kind == "album":
                album = _album(item, identifier, country, top)
                if shelf.get(identifier, {}).get("trackCount"):
                    album["trackCount"] = shelf[identifier]["trackCount"]
                albums.setdefault(identifier, album)
    for identifier, album in shelf.items():
        albums.setdefault(identifier, album)
    return list(songs.values()), list(albums.values())


def _itunes_rows(data):
    rows = data.get('results') if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError('目录响应缺少有效的结果列表')
    valid = [row for row in rows if isinstance(row, dict)]
    if rows and not valid:
        raise ValueError('目录结果中的条目格式异常')
    return valid


def _item_key(item):
    if item.get("kind") == "song":
        return "track", _numeric(item.get("trackId"))
    if item.get("wrapperType") == "collection":
        return "collection", _numeric(item.get("collectionId"))
    return "", None


def enrich_with_itunes(items, country):
    ids = {}
    for item in items:
        kind, identifier = _item_key(item)
        fields = ("trackTimeMillis", "collectionName") if kind == "track" else ("trackCount", "releaseDate")
        if identifier and not all(item.get(field) for field in fields):
            ids[identifier] = None
        if len(ids) == 50:
            break
    if ids:
        try:
            data = request_json("lookup", {"id": ",".join(map(str, ids)), "country": country}, timeout=12)
            by_key = {_item_key(row): row for row in _itunes_rows(data)}
            for item in items:
                row = by_key.get(_item_key(item), {})
                for field in ("collectionId", "collectionName", "trackTimeMillis", "trackNumber", "discNumber",
                              "trackCount", "releaseDate", "primaryGenreName", "artworkUrl100", "trackViewUrl",
                              "collectionViewUrl"):
                    if not item.get(field) and row.get(field):
                        item[field] = row[field]
        except Exception:
            pass
    return items


def search_storefront(term, country, entity="all"):
    entity = entity if entity in ("song", "album") else "all"
    ssr_error = None
    try:
        sections, _ = request_ssr(f"https://music.apple.com/{country}/search?" + urlencode({"term": term}))
        songs, albums = parse_ssr_search(sections, country)
        selected = {"song": songs, "album": albums, "all": songs + albums}[entity]
    except Exception as exc:
        ssr_error = exc
        selected = []
    enrich_with_itunes(selected, country)
    if selected and (entity == "all" or country == "cn" or len(selected) >= 5):
        return selected
    queries = [("song" if entity == "all" else entity, 40)]
    if entity == "all" and ssr_error is not None:
        queries.append(("album", 15))
    seen = {_item_key(item) for item in selected}
    completed = False
    itunes_error = None
    for kind, limit in queries:
        try:
            data = request_json("search", dict(term=term, country=country, entity=kind, media="music", limit=limit))
            rows = _itunes_rows(data)
        except Exception as exc:
            itunes_error = exc
            continue
        completed = True
        for row in rows:
            key = _item_key(row)
            if key[1] and key not in seen:
                seen.add(key)
                selected.append(dict(row, country=country))
    if ssr_error is not None and not completed:
        raise RuntimeError(f"Apple Music: {ssr_error} / iTunes: {itunes_error}") from itunes_error
    return selected


def _album_details(sections, main_id, country):
    header = next(_section_items(sections, "containerDetailHeaderLockup"), None)
    album = _album(header, int(main_id), country) if header else {}
    if header:
        for part in re.split(r"[·•\u202f]", header.get("quaternaryTitle") or ""):
            year = re.search(r"\b(\d{4})\b", part)
            if year:
                album["releaseDate"] = year[1]
            elif part.strip():
                album.setdefault("primaryGenreName", part.strip())
    tracks = []
    for section in sections:
        labels = [section.get(key) for key in ("id", "identifier", "sectionType")]
        if any(labels) and not any("track-list" in str(label) for label in labels):
            continue
        if section.get("itemKind") != "trackLockup":
            continue
        for item in section.get("items") or []:
            identifier = _extract_adam_id(item)
            if not identifier:
                continue
            song = _song(item, identifier, country)
            song.update(collectionId=int(main_id), collectionName=album.get("collectionName", ""),
                        artistName=song["artistName"] or album.get("artistName", ""),
                        artworkUrl100=song["artworkUrl100"] or album.get("artworkUrl100", ""),
                        trackNumber=item.get("trackNumber") or len(tracks) + 1)
            tracks.append(song)
    if album and tracks:
        album["trackCount"] = len(tracks)
    return album, tracks


def _song_details(sections, ld, identifier, country, url):
    header = next(_section_items(sections, "songDetailHeader"), None)
    if not header:
        header = next(_section_items(sections, "songDetailHeaderLockup"), None)
    if not header:
        return []
    song = _song(header, int(identifier), country)
    song.update(collectionId=_extract_collection_id_from_url(song["trackViewUrl"]),
                collectionName=header.get("collectionName", ""), trackViewUrl=song["trackViewUrl"] or url)
    for data in ld:
        if not isinstance(data, dict):
            continue
        duration = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", data.get("timeRequired") or "")
        if duration:
            hours, minutes, seconds = (float(value or 0) for value in duration.groups())
            song["trackTimeMillis"] = round(1000 * (hours * 3600 + minutes * 60 + seconds))
        if data.get("datePublished"):
            song["releaseDate"] = data["datePublished"]
    return [song]


def _lookup_url(url, country):
    parts = urlsplit(url)
    region = parts.path.strip("/").split("/")[0]
    if re.fullmatch(r"[a-z]{2}", region):
        country = region
    result = dict(mode="playlist", items=[], country=country, url=url, from_url=True, fallback_from="")
    if "/playlist/" in parts.path:
        return result
    match = re.search(r"/(album|song)/(?:[^/]+/)?(\d+)(?:/|$)", parts.path)
    if not match:
        raise ValueError("无法识别专辑或单曲 ID")
    segment, main_id = match.groups()
    single = parse_qs(parts.query).get("i", [""])[0]
    single = single if single.isascii() and single.isdigit() else ""
    identifier = single or main_id
    result["mode"] = "song" if single or segment == "song" else "album"

    def itunes(**params):
        try:
            return _itunes_rows(request_json("lookup", dict(id=identifier, country=country, **params)))
        except Exception:
            return []

    def wanted(row):
        return row.get("kind") == "song" and (result["mode"] == "album" or str(row.get("trackId")) == identifier)

    rows = itunes(entity="song", limit=200)
    tracks = [row for row in rows if wanted(row)]
    header = next((row for row in rows if row.get("wrapperType") == "collection"), {})
    if not tracks:
        if segment == "album":
            try:
                sections, _ = request_ssr(f"https://music.apple.com/{country}/album/id/{main_id}")
            except Exception:
                if single:
                    tracks = [row for row in itunes() if wanted(row)]
                if not tracks and (single or not header):
                    raise
                sections = []
            album, songs = _album_details(sections, main_id, country)
            header = {**album, **{key: value for key, value in header.items() if value}}
            tracks.extend(song for song in songs if wanted(song))
            if single and not tracks:
                tracks = [row for row in itunes() if wanted(row)]
        else:
            tracks = [row for row in itunes() if wanted(row)]
            if not tracks:
                sections, ld = request_ssr(f"https://music.apple.com/{country}/song/id/{identifier}")
                tracks = _song_details(sections, ld, identifier, country, url)
    result["items"] = [dict(row, country=country) for row in ([header] if header else []) + tracks]
    return result


def lookup(query, country="us", entity="all", allow_fallback=True):
    country = (country or "us").strip().lower()
    url = extract_apple_music_url(query)
    if url:
        return _lookup_url(url, country)
    variants = query_variants(query)
    result = dict(mode="search", items=[], country=country, url="", from_url=False, fallback_from="")
    if not variants:
        return result
    attempts = [(country, variants)]
    if allow_fallback:
        if re.search(r"[\u3040-\u30ff]", query):
            regions = ("jp", "hk", "tw", "us", "gb", "cn")
        elif re.search(r"[\u4e00-\u9fff]", query):
            regions = ("cn", "tw", "hk", "jp", "us", "gb")
        elif re.search(r"[\uac00-\ud7af]", query):
            regions = ("kr", "jp", "us", "hk", "tw", "cn")
        else:
            regions = ("us", "gb", "jp", "hk", "tw", "cn")
        for index, alt in enumerate(region for region in regions if region != country):
            attempts.append((alt, variants[:2] if index == 0 else variants[:1]))
    clean_result = False
    last_error = None
    for region, terms in attempts:
        for term in terms:
            try:
                items = search_storefront(term, region, entity)
            except Exception as exc:
                last_error = exc
                if region != country:
                    break
                continue
            if items:
                return dict(result, items=items, country=region, fallback_from=country if region != country else "")
            clean_result = True
    if last_error and not clean_result:
        raise last_error
    return result


def item_url(item, country="us", track=False):
    country = (item.get("country") or country or "us").strip().lower()
    album, song = item.get("collectionId"), item.get("trackId")
    if album and (not track or song):
        base = f"https://music.apple.com/{country}/album/id/{album}"
        return f"{base}?i={song}" if track else base
    if song:
        return f"https://music.apple.com/{country}/song/id/{song}"
    raise ValueError("目录没有返回可用的音乐 ID")


def fetch_artwork(item, size=1200):
    url = format_artwork_url(item.get("artwork") or {"url": item.get("artworkUrl100", "")}, size)
    if not url:
        return None
    url = re.sub(r"\d+x\d+bb", f"{max(600, size)}x{max(600, size)}bb", url).replace("http://", "https://", 1)
    host = urlsplit(url).hostname or ""
    if not host.endswith(".mzstatic.com"):
        return None
    with urlopen(Request(url, headers={"User-Agent": "MusicWorkbench/1.0"}), timeout=20) as response:
        data = response.read(12 * 1024 * 1024 + 1)
    if len(data) > 12 * 1024 * 1024:
        raise ValueError("封面文件过大")
    return data


def artwork_png(item, ffmpeg, size=180):
    data = fetch_artwork(item, size)
    if not data:
        return None
    result = subprocess.run([str(ffmpeg), "-nostdin", "-v", "error", "-i", "pipe:0",
                             "-vf", f"scale={size}:{size}:flags=lanczos", "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"],
                            input=data, capture_output=True, timeout=25,
                            **ffmpeg_subprocess_kwargs(ffmpeg))
    return result.stdout if result.returncode == 0 else None
