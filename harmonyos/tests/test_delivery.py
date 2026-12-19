"""Exercise the same exclusive staging and original-file commit used by the ArkUI queue."""
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import os
import sys
from test_core import tagged_flac, tone


def check(binary, root):
    identifier = "1234567890abcdef" * 2
    part = "MWB-" + identifier + ".part"

    def execute(*args, ok=True, direct=False):
        env = os.environ.copy()
        env.pop("MWB_TEST_DIRECT", None)
        if direct:
            env["MWB_TEST_DIRECT"] = "yes"
        result = run([binary, *args], capture_output=True, text=True, env=env)
        assert result.returncode == (0 if ok else 1), (args, result.stderr)
        return result.stdout.strip()

    for case in ["normal", "large", "swapped", "hardlink", "volume", "collision", "wrong-size",
                 "private", "private-size", "private-volume", "named-private"]:
        folder = root / case
        folder.mkdir()
        execute("test-part", folder, identifier, case, ok=case in {"normal", "private"})
        if case in {"normal", "large", "volume"} or case.startswith("private"):
            assert not list(folder.iterdir())
        else:
            assert (folder / part).read_bytes() == b"t" * 44
    assert not list((root / "private-volume-old").iterdir())
    assert (root / "volume-old" / part).is_file()
    assert (root / "hardlink" / "link").is_file()
    assert (root / "swapped" / "saved").is_file()
    folder = root / "中文 & # 100%"
    folder.mkdir()
    for bad in ["", "../example", "X" * 32, "a" * 33, "A" * 32]:
        execute("test-part", folder, bad, "normal", ok=False)
    assert not list(folder.iterdir())
    source = root / "源.wav"
    tone(source)
    (folder / part).symlink_to(source)
    execute("test-part", folder, identifier, "normal", ok=False)
    assert (folder / part).is_symlink()
    original = source.read_bytes()
    for mode, suffix in [("wav", ".wav"), ("flac", ".flac"), ("alac", ".m4a")]:
        audio = source if mode == "wav" else root / execute(mode, source, root, "test-" + mode)
        for direct in [False, True]:
            stem = "晨光 #1" + (" (2)" if direct else "")
            name = execute("receive", audio, folder, "晨光 #1", direct=direct)
            assert name == stem + suffix
            assert (folder / name).read_bytes() == audio.read_bytes()
        execute("receive", audio, folder, "../invalid", ok=False)
    enriched = folder / execute("deliver", source, folder, "空标签", "flac")
    tags = execute("inspect", enriched)
    assert "TITLE=来自服务" in tags and "ARTIST=合成组合" in tags and "ALBUM=下载测试" in tags
    tagged_flac(enriched, title="手动标题", artist="歌手甲", multi=True, art=True)
    result = folder / execute("deliver", enriched, folder, "保留多值", "wav")
    original_tags = execute("inspect", enriched)
    after_tags = execute("inspect", result)
    assert "TITLE=手动标题" in after_tags and "TITLE=来自服务" not in after_tags
    assert "ARTIST=合成组合" not in after_tags and after_tags.count("ARTIST=") >= 2
    assert original_tags.splitlines()[1:] == after_tags.splitlines()[1:]
    assert original_tags.splitlines()[0].split()[-2:] == after_tags.splitlines()[0].split()[-2:]
    print("PASS download transcode fills blanks and keeps existing multi-values, title and cover")
    assert source.read_bytes() == original
    print("PASS download staging (anonymous and selected folder), identity, length, collision, replacement and byte-identical WAV/FLAC/ALAC")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check(Path(sys.argv[1]).resolve(), Path(temp))
