"""Evaluate only parse_links + download_item from the two release trees on synthetic input."""
import json
from urllib.parse import parse_qs, urlsplit
from reference_rules import RELEASES, extract


def cases(rev, src):
    parse, item = extract(rev, src, "music_core", ["parse_links", "download_item"])
    parse.__globals__.update(urlsplit=urlsplit, parse_qs=parse_qs)
    results = []
    for region in ("us", "cn", "jp"):
        root = "https://music.apple.com/" + region
        song = root + "/song/test/500"
        album = root + "/album/test/601"
        playlist = root + "/playlist/example/pl.test-11"
        for raw in [
            song, album, album + "?i=902", album + "?l=en&i=903&x=4", song + "/?l=zh",
            playlist, "[" + region + "](" + album + ")", "\ufeff<" + song + ">，",
            song + "\n" + song, song + " " + playlist + "\n" + album, playlist + " " + album + "?i=905",
        ]:
            rows = []
            for url in parse(raw):
                result = item(url)
                reference = result["adamId"] or urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
                rows.append(dict(kind=result["kind"], country=region, id=reference))
            results.append([raw, rows])
    return results


if __name__ == "__main__":
    print(json.dumps({k: cases(*RELEASES[k]) for k in ("windows-0.4.1", "macos-0.4.1")}, ensure_ascii=False))
