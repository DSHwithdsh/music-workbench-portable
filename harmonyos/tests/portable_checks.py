"""Executed from the generated offline rules directory. Requires only Python 3.9+."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest


def offline(event, args):
    if event.startswith(("socket.connect", "socket.getaddrinfo", "urllib.Request",
                         "subprocess.Popen", "os.system", "os.posix_spawn")):
        raise RuntimeError("Offline test: I/O was requested")


def check():
    root = Path(__file__).resolve().parent
    manifest = json.loads((root / "origins.json").read_text(encoding="utf-8"))
    for path, expected in manifest["sha256"].items():
        if hashlib.sha256((root / path).read_bytes()).hexdigest() != expected:
            raise ValueError("Files changed. Regenerate from the two pinned sources.")
    sys.addaudithook(offline)
    sys.path.insert(0, str(root))
    import test_queue
    from mwb_rules import music_catalog as catalog, music_core as core
    from mwb_rules import music_matching as matching, music_library as library, nd_manage

    class Rules(unittest.TestCase):
        def test_link_to_song(self):
            url = catalog.item_url({"country": "cn", "collectionId": 33, "trackId": 44}, track=True)
            self.assertEqual(catalog.extract_apple_music_url(f"分享《潮汐》 [听歌]({url})。"), url)
            self.assertEqual(core.parse_links(f"[听歌]({url})\n{url}"), [url])
            item = core.download_item(url)
            self.assertEqual((item["kind"], item["adamId"]), ("song", "44"))
            self.assertEqual(core.download_item("https://music.apple.com/cn/playlist/test/pl.x")["kind"],
                             "playlist")
            with self.assertRaises(ValueError):
                core.parse_links("https://music.apple.com.invalid/cn/album/55")

        def test_candidates(self):
            source = dict(title="潮汐", artist="SＵN", album="海", duration=100)
            exact = dict(source, artist="sun", duration=100.2)
            self.assertTrue(matching.ranked(source, [exact])[0]["ready"])
            self.assertFalse(matching.candidate_score(source, dict(exact, duration=104))[1])
            mixed = matching.ranked(source, [dict(exact, album="A"), dict(exact, album="B")])
            self.assertFalse(mixed[0]["ready"])
            self.assertIn("review_reason", mixed[0])

        def test_catalogue(self):
            self.assertIn("潮汐", catalog.query_variants("《潮汐》 (Live)"))
            song = dict(title="潮汐", contentDescriptor=dict(kind="song", url="https://music.apple.com/cn/album/id/33?i=44"))
            album = dict(title="海", contentDescriptor=dict(kind="album", identifiers={"storeAdamID": "33"}))
            results, _ = catalog.parse_ssr_search([
                dict(itemKind="squareLockup", items=[album]), dict(itemKind="trackLockup", items=[song, song])], "cn")
            self.assertEqual(len(results), 1)
            self.assertEqual((results[0]["trackId"], results[0]["collectionName"]), (44, "海"))
            self.assertEqual(catalog._item_key(catalog._itunes_rows({"results": results})[0]), ("track", 44))

        def test_lyrics(self):
            song = matching.apple_ttml('<tt><p begin="01:03.25">海</p></tt>')
            self.assertEqual(matching.lyric_text(song), ("[01:03.25]海", "同步 LRC"))
            self.assertEqual(matching.apple_ttml("<!DOCTYPE tt><tt/>"), {})
            self.assertEqual(matching.lyric_text({"instrumental": True}), ("", "纯音乐"))

        def test_library(self):
            tracks = [dict(album_artist="SUN", album="海", track=i, title="潮汐", artist="合成", format="FLAC")
                      for i in (12, 2)]
            filtered = library.filter_tracks(tracks, "sun 潮汐", fmt="FLAC")
            album = library.group_by_album(filtered)["SUN", "海"]
            self.assertEqual([x["track"] for x in album], [2, 12])
            self.assertEqual(library.quality_badge("FLAC", 96000, 24), "Hi-Res Lossless")

        def test_navidrome_rows_only(self):
            d = SimpleNamespace(profile={"library": "1", "user": "tester"}, key="s")
            engine = SimpleNamespace()
            items = nd_manage.tracks(engine, d, [dict(id="a", musicFolderId=1, title=" 歌   名 ", suffix="flac"),
                                                 dict(id="b", musicFolderId=2)])
            self.assertEqual([(r["title"], r["format"]) for r in items], [("歌 名", "FLAC")])
            self.assertTrue(nd_manage.modifiable(d, {"owner": "tester"}))
            self.assertFalse(nd_manage.modifiable(d, {"owner": "tester", "readOnly": True}))
            with self.assertRaises(ValueError):
                nd_manage.named("  ")

    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(cls)
                               for cls in (test_queue.QueueTests, Rules))
    return unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()


if __name__ == "__main__":
    sys.exit(0 if check() else 1)
