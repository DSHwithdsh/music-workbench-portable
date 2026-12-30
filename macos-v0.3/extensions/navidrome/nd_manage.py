"""Scoped OpenSubsonic operations. No method name or arbitrary URL from the UI."""

import hashlib
import json

from nd_api import Access


def short(text, limit=180):
    return " ".join(str(text or "").split())[:limit]


def named(value):
    text = short(value, 101)
    if not text or len(text) > 100:
        raise ValueError("歌单名应为 1 到 100 个字")
    return text


def tracks(engine, d, rows, *, playlist=False):
    items = []
    for index, song in enumerate(rows):
        if not isinstance(song, dict) or not song.get("id"):
            continue
        if song.get("musicFolderId") is not None and str(song["musicFolderId"]) != d.profile["library"]:
            continue
        items.append(
            dict(
                id=str(song["id"]),
                title=short(song.get("title")),
                artist=short(song.get("artist")),
                album=short(song.get("album")),
                format=short(song.get("suffix"), 16).upper(),
                starred=bool(song.get("starred")),
                rating=int(song.get("userRating") or 0),
                plays=int(song.get("playCount") or 0),
                index=index if playlist else -1,
            )
        )
        if len(items) == 1000:
            break
    engine.search = (d.key, {s["id"] for s in items})
    return items


def playlists(d):
    rows = d.api.request("getPlaylists")["playlists"].get("playlist") or []
    return [
        dict(
            id=str(p["id"]),
            name=short(p["name"]),
            count=int(p.get("songCount", 0)),
            owner=short(p.get("owner")),
            writable=modifiable(d, p),
        )
        for p in rows[:1000]
    ]


def modifiable(d, p):
    return (
        p.get("owner") == d.profile["user"]
        and not p.get("smart")
        and not p.get("rules")
        and not p.get("readonly")
        and not p.get("readOnly")
    )


def stamp(p):
    contents = [(p.get(k)) for k in ("id", "owner", "name", "changed", "songCount")]
    contents.append([str(s["id"]) for s in p.get("entry") or []])
    return hashlib.sha256(json.dumps(contents).encode()).hexdigest()


def stats(d):
    # Page until the server returns an empty page. Incomplete results are labelled.
    offset, seconds, songs, play_count = 0, 0, 0, 0
    seen = set()
    for _ in range(200):
        if d.stop.is_set():
            raise ValueError("操作已取消")
        albums = (
            d.api.request(
                "getAlbumList2",
                type="alphabeticalByName",
                size=500,
                offset=offset,
                musicFolderId=d.profile["library"],
            )["albumList2"].get("album")
            or []
        )
        if not albums:
            return dict(albums=len(seen), songs=songs, duration=seconds, plays=play_count, partial=False)
        old = len(seen)
        for row in albums:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            songs += int(row.get("songCount") or 0)
            seconds += int(row.get("duration") or 0)
            play_count += int(row.get("playCount") or 0)
        if len(seen) == old:
            break
        offset += len(albums)
    return dict(albums=len(seen), songs=songs, duration=seconds, plays=play_count, partial=True)


def manage(engine, d, action, query="", song="", rating=0, playlist="", name="", revision="", index=-1):
    d.api.ensure_folder(d.profile)
    lib = d.profile["library"]
    if action == "stats":
        return stats(d)
    if action in ("scan", "status"):
        if action == "scan":
            if not d.api.inspect()["admin"]:
                raise Access("仅管理员可请求扫描")
            d.api.scan(dict(d.profile, admin=True), [""])
        status = d.api.request("getScanStatus")["scanStatus"]
        return dict(
            scanning=bool(status.get("scanning")),
            count=int(status.get("count") or 0),
            version=short(d.api.request("ping").get("serverVersion"), 60),
        )
    if action == "find":
        if not query.strip() or len(query) > 200:
            raise ValueError("请填写不超过 200 字的搜索词")
        return dict(songs=tracks(engine, d, d.api.search(lib, query.strip())))
    if action == "stars":
        result = d.api.request("getStarred2", musicFolderId=lib)["starred2"]
        return dict(songs=tracks(engine, d, result.get("song") or []))
    if action == "lists":
        return playlists(d)
    if action in ("star", "unstar", "rate", "append", "drop"):
        if not engine.search or engine.search[0] != d.key or song not in engine.search[1]:
            raise Access("曲目已失效，请在当前曲库重新选择")
        if action in ("star", "unstar"):
            d.api.request(action, id=song)
            return
        if action == "rate":
            if type(rating) is not int or not 0 <= rating <= 5:
                raise ValueError("评分为 0 至 5 的整数")
            d.api.request("setRating", id=song, rating=rating)
            return
    if action == "create":
        d.api.request("createPlaylist", name=named(name))
        return playlists(d)
    if action not in ("list", "append", "drop", "rename", "delete") or not playlist:
        raise ValueError("请选择有效的歌单")
    p = d.api.request("getPlaylist", id=playlist)["playlist"]
    if str(p["id"]) != playlist:
        raise Access("歌单标识不匹配")
    if action == "list":
        return dict(
            songs=tracks(engine, d, p.get("entry") or [], playlist=True),
            revision=stamp(p),
            writable=modifiable(d, p),
        )
    if not modifiable(d, p):
        raise Access("只能修改自己拥有的普通歌单")
    if action == "append":
        if any(str(x["id"]) == song for x in p.get("entry") or []):
            raise ValueError("该歌曲已在歌单中")
        d.api.request("updatePlaylist", playlistId=playlist, songIdToAdd=song)
    else:
        if revision != stamp(p):
            raise Access("歌单有变化，请重新打开后确认")
        if action == "rename":
            d.api.request("updatePlaylist", playlistId=playlist, name=named(name))
        elif action == "drop":
            rows = p.get("entry") or []
            if type(index) is not int or not 0 <= index < len(rows) or str(rows[index]["id"]) != song:
                raise Access("歌单中的曲目位置有变化")
            d.api.request("updatePlaylist", playlistId=playlist, songIndexToRemove=index)
        else:
            d.api.request("deletePlaylist", id=playlist)
    return playlists(d)
