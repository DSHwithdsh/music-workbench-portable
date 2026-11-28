"""Offline tests for the public Apple Music catalogue and metadata matcher."""
import io
import json
import unittest
from unittest.mock import Mock, call, patch

import music_catalog as catalog
from music_matching import MatchCancelled, Matcher, PublicClient


def lockup(kind, identifier, title, **fields):
    return dict(contentDescriptor={"kind": kind, "identifiers": {"storeAdamID": str(identifier)}},
                title=title, **fields)


def section(kind, *items, **fields):
    return dict(itemKind=kind, items=list(items), **fields)


def ssr_html(payload, *ld):
    html = '<script type="application/json" id="serialized-server-data">' + json.dumps(payload) + '</script>'
    for entry in ld:
        html += '<script type="application/ld+json">' + json.dumps(entry) + '</script>'
    return io.BytesIO(html.encode())


class QueryTests(unittest.TestCase):
    def test_share_urls(self):
        url = "https://music.apple.com/cn/album/title/12?i=34"
        for query in [url, f"[歌曲]({url})", f"分享给你：[标题]({url})。", f"快听 {url}》，好听",
                      f"分享给你 {url}！", f"{url}!?！？~～",
                      url.replace("https://music", "http://BETA.MUSIC")]:
            with self.subTest(query=query):
                self.assertEqual(catalog.extract_apple_music_url(query), url)
        with self.assertRaisesRegex(ValueError, "music.apple.com"):
            catalog.extract_apple_music_url("https://music.apple.com.example.org/cn/album/12")
        self.assertEqual(catalog.extract_apple_music_url("青花瓷"), "")

    def test_variants(self):
        self.assertEqual(catalog.query_variants("\ufeff《夜\u200b曲》\u3000—\xa0「Jay-Z」 (Live)"),
                         ["夜曲 Jay-Z (Live)", "《夜曲》 — 「Jay-Z」 (Live)", "夜曲 Jay-Z"])
        self.assertEqual(catalog.query_variants("J-Pop (feat. A)"), ["J-Pop (feat. A)", "J-Pop"])
        self.assertEqual(catalog.query_variants("星·月（现场版）"), ["星 月（现场版）", "星·月（现场版）", "星 月"])
        self.assertEqual(catalog.query_variants("  one  "), ["one"])

    def test_empty_and_item_urls(self):
        with patch.object(catalog, "search_storefront") as search:
            self.assertEqual(catalog.lookup("\ufeff \u3000", " CN "), dict(mode="search", items=[], country="cn",
                             url="", from_url=False, fallback_from=""))
            search.assert_not_called()
        for track in [False, True]:
            self.assertEqual(catalog.item_url({"trackId": 2}, track=track), "https://music.apple.com/us/song/id/2")
        with self.assertRaises(ValueError):
            catalog.item_url({"collectionId": 12}, track=True)
        with self.assertRaises(ValueError):
            catalog.item_url({})


class SearchTests(unittest.TestCase):
    def test_html_search_batch(self):
        top = lockup("song", 21, "Top", subtitle="歌曲 • Band")
        top["contentDescriptor"]["url"] = "https://music.apple.com/cn/album/12?i=21"
        other = lockup("song", 22, "Streaming", artists="Other", duration=5000)
        art = {"dictionary": {"url": "http://a.mzstatic.com/{w}x{h}bb.{f}"}}
        shelf = lockup("album", 12, "Shelf", titleLinks=[{"title": "Record"}], trackCount=4, artwork=art)
        top_album = lockup("album", 12, "Top album", artwork=art, subtitleLinks=[{"title": "A"}, {"title": "B"}])
        sections = [section("trackLockup", other, lockup("song", 21, "Duplicate")),
                    section("squareLockup", shelf), section("topSearchLockup", top, top_album)]
        rows = [{"wrapperType": "collection", "collectionId": 12, "trackCount": 8, "releaseDate": "2020"},
                {"wrapperType": "track", "kind": "song", "trackId": 21, "trackTimeMillis": 8765},
                {"wrapperType": "track", "kind": "song", "trackId": 22, "collectionName": "Another album"}]
        pages = [{"data": {"sections": sections}}]
        for payload in [pages, {"data": pages}]:
            with self.subTest(wrapper=type(payload).__name__), patch.object(catalog, "urlopen", return_value=ssr_html(payload)), \
                    patch.object(catalog, "request_json", return_value={"results": rows}) as batch:
                first, second, album = catalog.search_storefront("歌曲", "cn")
                batch.assert_called_once_with("lookup", {"id": "21,22,12", "country": "cn"}, timeout=12)
                self.assertEqual((first["trackName"], first["collectionName"], first["trackTimeMillis"],
                                  first["artistName"]), ("Top", "Record", 8765, "Band"))
                self.assertEqual((second["trackId"], second["collectionName"]), (22, "Another album"))
                self.assertEqual((album["collectionName"], album["artistName"], album["releaseDate"],
                                  album["trackCount"]), ("Top album", "A, B", "2020", 4))
                self.assertEqual(album["artworkUrl100"], "https://a.mzstatic.com/100x100bb.jpg")

    def test_missing_data_and_ssr_host_validation(self):
        for html in [b"<html/>", b'<script id="serialized-server-data">bad</script>']:
            with patch.object(catalog, "urlopen", return_value=io.BytesIO(html)), self.assertRaisesRegex(ValueError, "目录数据"):
                catalog.request_ssr("https://music.apple.com/cn/search")
        with patch.object(catalog, "urlopen") as network:
            for url in ["http://music.apple.com/", "https://example.org/"]:
                with self.assertRaises(ValueError):
                    catalog.request_ssr(url)
            network.assert_not_called()

    def test_collection_id_sources(self):
        album = {"kind": "album", "identifiers": {"storeAdamID": "42"}}
        for fields in [{"playAction": {"items": [{"contentDescriptor": {"albumID": "42"}}]}},
                       {"playAction": {"containerContentDescriptor": album}},
                       {"segue": {"destination": {"contentDescriptor": album}}}]:
            song = lockup("song", 10, "Song", **fields)
            songs, _ = catalog.parse_ssr_search([section("trackLockup", song)], "gb")
            self.assertEqual(songs[0]["collectionId"], 42)

    def test_streaming_only_and_batch_limit(self):
        rows = [dict(kind="song", wrapperType="track", trackId=i) for i in range(1, 55)]
        for response in [{"results": []}, OSError("offline")]:
            with patch.object(catalog, "request_json", side_effect=[response]) as batch:
                self.assertEqual(catalog.enrich_with_itunes(rows, "cn"), rows)
                batch.assert_called_once_with("lookup", {"id": ",".join(map(str, range(1, 51))), "country": "cn"},
                                              timeout=12)
                self.assertEqual(len(rows), 54)

    def test_sparse_results_and_merge(self):
        song = lockup("song", 1, "First", duration=4000)
        rows = [dict(kind="song", trackId=i) for i in (1, 2)]
        for country, expected in [("cn", [1]), ("us", [1, 2])]:
            with patch.object(catalog, "request_ssr", return_value=([section("trackLockup", song)], [])), \
                    patch.object(catalog, "request_json", return_value={"results": rows}) as get:
                items = catalog.search_storefront("First", country, "song")
                self.assertEqual([item["trackId"] for item in items], expected)
                self.assertTrue(all(item["country"] == country for item in items))
                self.assertEqual(get.call_count, len(expected))

    def test_itunes_fallback_and_errors(self):
        with patch.object(catalog, "request_ssr", side_effect=ValueError("SSR")), \
                patch.object(catalog, "request_json", side_effect=[OSError(), {"results": [
                    {"wrapperType": "collection", "collectionId": 7}]}]) as get:
            self.assertEqual(catalog.search_storefront("x", "gb")[0]["collectionId"], 7)
            self.assertEqual([(args[1]["entity"], args[1]["limit"]) for args, _ in get.call_args_list],
                             [("song", 40), ("album", 15)])
        with patch.object(catalog, "request_ssr", side_effect=ValueError("SSR")), \
                patch.object(catalog, "request_json", side_effect=OSError("iTunes")), self.assertRaises(RuntimeError):
            catalog.search_storefront("x", "cn", "song")
        with patch.object(catalog, "request_ssr", return_value=([], [])), \
                patch.object(catalog, "request_json", side_effect=OSError("iTunes")):
            self.assertEqual(catalog.search_storefront("x", "gb"), [])

    def test_regional_priorities_and_result_url(self):
        for term, start, expected in [("さくら", "cn", "jp"), ("中文", "cn", "tw"),
                                      ("한글", "us", "kr"), ("Rock", "us", "gb")]:
            row = dict(kind="song", country=expected, trackId=31, collectionId=4)
            with patch.object(catalog, "search_storefront", side_effect=[[], [row]]) as search:
                result = catalog.lookup(term, start, "song")
                self.assertEqual(search.call_args_list, [call(term, start, "song"), call(term, expected, "song")])
                self.assertEqual((result["fallback_from"], result["country"], result["from_url"]), (start, expected, False))
                self.assertEqual(catalog.item_url(result["items"][0], start, track=True),
                                 f"https://music.apple.com/{expected}/album/id/4?i=31")

    def test_variant_retry_and_partial_outage(self):
        with patch.object(catalog, "search_storefront", side_effect=[[], [], [], [], [{}]]) as search:
            self.assertEqual(catalog.lookup("《そら》 (Live)", "cn")["country"], "jp")
            self.assertEqual(search.call_args_list, [call(term, region, "all") for region, term in [
                ("cn", "そら (Live)"), ("cn", "《そら》 (Live)"), ("cn", "そら"),
                ("jp", "そら (Live)"), ("jp", "《そら》 (Live)")]])
        for replies, raises in [([OSError(), []], False), ([OSError(), OSError()], True)]:
            with patch.object(catalog, "search_storefront", side_effect=replies):
                if raises:
                    with self.assertRaises(OSError):
                        catalog.lookup("《x》", allow_fallback=False)
                else:
                    self.assertEqual(catalog.lookup("《x》", allow_fallback=False)["items"], [])


class DetailTests(unittest.TestCase):
    def test_album_and_single(self):
        url = "https://music.apple.com/cn/album/12"
        header = lockup("album", 12, "Album", artists="Artist", quaternaryTitle="流行 • 2003",
                        artwork={"url": "https://a.mzstatic.com/{w}x{h}{c}.{f}"})
        sections = [section("containerDetailHeaderLockup", header),
                    section("trackLockup", lockup("song", 21, "First", trackNumber=1),
                            lockup("song", 22, "Second", trackNumber=2, duration=7200), id="track-list")]
        for suffix, expected, mode in [("", [21, 22], "album"), ("?i=22", [22], "song")]:
            itunes = {"results": [{"wrapperType": "collection", "collectionId": 12, "copyright": "Publisher"}]}
            with patch.object(catalog, "request_json", return_value=itunes), \
                    patch.object(catalog, "request_ssr", return_value=(sections, [])) as ssr:
                result = catalog.lookup(url + suffix, "us")
                ssr.assert_called_once_with("https://music.apple.com/cn/album/id/12")
                self.assertEqual((result["mode"], result["country"], result["from_url"]), (mode, "cn", True))
                album, *tracks = result["items"]
                self.assertEqual([track["trackId"] for track in tracks], expected)
                self.assertEqual((album["releaseDate"], album["primaryGenreName"], album["trackCount"],
                                  album["copyright"]), ("2003", "流行", 2, "Publisher"))
                self.assertEqual((tracks[-1]["artistName"], tracks[-1]["artworkUrl100"], tracks[-1]["trackTimeMillis"]),
                                 ("Artist", "https://a.mzstatic.com/100x100bb.jpg", 7200))
        with patch.object(catalog, "request_json", side_effect=[OSError(), {"results": [{"kind": "song", "trackId": 99}]}]), \
                patch.object(catalog, "request_ssr", return_value=(sections, [])):
            self.assertEqual(catalog.lookup(url + "?i=99")["items"][-1]["trackId"], 99)

    def test_partial_album_lookup_during_ssr_outage(self):
        album = {"wrapperType": "collection", "collectionId": 12}
        url = "https://music.apple.com/cn/album/12"
        with patch.object(catalog, "request_ssr", side_effect=OSError("page unavailable")), \
                patch.object(catalog, "request_json", return_value={"results": [album]}):
            self.assertEqual(catalog.lookup(url)["items"], [dict(album, country="cn")])
        with patch.object(catalog, "request_ssr", side_effect=OSError("page unavailable")), \
                patch.object(catalog, "request_json", side_effect=[OSError(), {"results": [{"kind": "song", "trackId": 7}]}]):
            self.assertEqual(catalog.lookup(url + "?i=7")["items"], [{"kind": "song", "trackId": 7, "country": "cn"}])

    def test_song_json_ld_and_plain_lookup(self):
        url = "https://music.apple.com/jp/song/id/32"
        sections = [section("songDetailHeader", lockup("song", 32, "Song", artistName="Band"))]
        html = ssr_html([{"data": {"sections": sections}}], {"timeRequired": "PT1H2M3.5S", "datePublished": "2023-03-15"})
        with patch.object(catalog, "request_json", side_effect=[OSError(), {"results": []}]) as get, \
                patch.object(catalog, "urlopen", return_value=html):
            row, = catalog.lookup(url)["items"]
            self.assertEqual(get.call_args_list[-1], call("lookup", {"id": "32", "country": "jp"}))
            self.assertEqual((row["trackName"], row["trackTimeMillis"], row["releaseDate"], row["country"]),
                             ("Song", 3723500, "2023-03-15", "jp"))
        with patch.object(catalog, "request_ssr") as ssr, patch.object(catalog, "request_json",
                side_effect=[{"results": []}, {"results": [{"kind": "song", "trackId": 32}]}]):
            self.assertEqual(catalog.lookup(url)["items"][0]["trackId"], 32)
            ssr.assert_not_called()

    def test_playlist_and_bad_path(self):
        url = "https://music.apple.com/hk/playlist/example/pl.abc"
        with patch.object(catalog, "urlopen") as network:
            self.assertEqual(catalog.lookup(url), dict(mode="playlist", country="hk", items=[], from_url=True,
                                                       url=url, fallback_from=""))
            with self.assertRaises(ValueError):
                catalog.lookup("https://music.apple.com/us/browse")
            network.assert_not_called()


class MatcherTests(unittest.TestCase):
    local = dict(title="Title", artist="Artist", album="Album", duration=12)
    song = dict(kind="song", trackName="Title", trackId=7, artistName="Artist",
                collectionName="Album", trackTimeMillis=12000, discNumber=1, trackNumber=2)

    def test_public_fallback(self):
        for region in ("cn", "us"):
            with patch.object(PublicClient, "get", return_value={"results": []}) as get, \
                    patch.object(catalog, "lookup", return_value={"items": [{}, self.song]}) as lookup:
                candidate, = Matcher(region).metadata(self.local)
                lookup.assert_called_once_with("Title Artist", country=region, entity="song", allow_fallback=True)
                self.assertEqual(get.call_count, int(region == "us"))
                self.assertEqual(candidate, dict(provider="Apple 目录", id="7", title="Title", artist="Artist",
                    album="Album", albumartist="Artist", date="", genre="", tracknumber="2", discnumber="1",
                    duration=12, artworkUrl100="", url="", score=1.0, ready=True))

    def test_public_hit_and_cancel_before_fallback(self):
        matcher = Matcher("gb")
        def cancel(*args):
            matcher.stop.set()
            return {"results": []}

        with patch.object(catalog, "lookup") as lookup:
            with patch.object(PublicClient, "get", return_value={"results": [self.song]}):
                self.assertEqual(matcher.metadata(self.local)[0]["id"], "7")
            with patch.object(PublicClient, "get", side_effect=cancel), self.assertRaises(MatchCancelled):
                matcher.metadata(self.local)
            lookup.assert_not_called()

    def test_custom_client_and_cancellation(self):
        client = Mock()
        client.get.side_effect = [{"results": [self.song]}, {"results": []}]
        matcher = Matcher("cn", client=client)
        with patch.object(catalog, "lookup") as lookup:
            self.assertTrue(matcher.metadata(self.local, "override")[0]["ready"])
            self.assertEqual(client.get.call_args.args[2]["term"], "override")
            self.assertEqual(matcher.metadata(self.local), [])
            matcher.stop.set()
            with self.assertRaises(MatchCancelled):
                matcher.metadata(self.local)
            self.assertEqual(client.get.call_count, 2)
            lookup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
