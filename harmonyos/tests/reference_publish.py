"""Execute isolated Windows/macOS release functions for download folder and matching rules."""
import json
from pathlib import Path
import unicodedata
from urllib.parse import parse_qs, urlsplit
from reference_rules import RELEASES, extract


def sample(rev, src):
    _, layout = extract(rev, src, "music_organizer", ["_safe_name", "layout_relative"])
    layout.__globals__.update(Path=Path)
    _, _, duplicates = extract(rev, src, "music_core", ["download_item", "normalized", "find_library_duplicates"])
    duplicates.__globals__.update(Path=Path, parse_qs=parse_qs, urlsplit=urlsplit, unicodedata=unicodedata)
    folders = []
    for mode in ["artist_album", "flat_album", "flat"]:
        for values in [("首位", "合唱", "现场"), ("", "组合", "中文 & #1"), ("", "", ""),
                       ("", "CON", ".staging"), ("", "a/b", "A:BC?"), (".组", "副", "音乐..")]:
            album_artist, artist, album = values
            data = dict(album_artist=album_artist, artist=artist, album=album)
            folders.append([mode, *values, layout(Path("曲目.flac"), data, mode).as_posix()])
    found = []
    song = dict(url="https://music.apple.com/us/song/test/101", artist="Straße 合成", title="MUSIC Café")
    for identifier, artist, title in [
        ("101", "另一组", "其他"), ("", "Strasse 合成", "Ｍｕｓｉｃ Café"), ("", "其他", "同名"),
        ("202", "  STRASSE    合成 ", " music Cafe\u0301 "), ("", "", ""), ("101", "", ""),
    ]:
        rows = [dict(path="专辑/曲目.flac", artist=artist, title=title, adamId=identifier)]
        found.append([identifier, artist, title, bool(duplicates([song], rows))])
    return dict(folders=folders, found=found)


if __name__ == "__main__":
    print(json.dumps({key: sample(*RELEASES[key]) for key in ("windows-0.4.1", "macos-0.4.1")}, ensure_ascii=False))
