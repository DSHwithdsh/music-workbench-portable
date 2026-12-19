"""Only synthetic inputs. No user directories, media, logins or network requests."""
import argparse
import hashlib
import io
import math
from pathlib import Path
import struct
import subprocess
import tempfile
import wave
import zlib


def tone(path, seconds=1, rate=44100, width=2, channels=2, frequency=440):
    limit = (1 << (width * 8 - 1)) - 1
    frames = bytearray()
    for n in range(min(rate, int(rate * seconds))):
        for ch in range(channels):
            value = int(math.sin(2 * math.pi * (frequency + 55 * ch) * n / rate) * limit / 7)
            if n < 2:
                value = -limit - 1 if n == 0 else limit
            if width == 1:
                value += 128
            frames.extend(value.to_bytes(width, "little", signed=width != 1))
    with wave.open(str(path), "wb") as stream:
        stream.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        for _ in range(max(1, int(seconds))):
            stream.writeframesraw(frames)


def png():
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    side = 192
    rows = bytearray()
    for y in range(side):
        rows.append(0)
        for x in range(side):
            edge = 126 + 24 * math.sin(x / 37)
            if (x - 121) ** 2 + (y - 67) ** 2 < 27 ** 2:
                rows.extend((255, 230, 182))
            elif y >= edge + 14 * math.sin(x / 18):
                rows.extend((16, 98 + y // 7, 115))
            elif y >= 101 + 18 * math.cos(x / 30):
                rows.extend((42, 150, 146))
            else:
                rows.extend((75 + y, 151 + y // 3, 175 + y // 4))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def tagged_flac(path, title="潮汐", artist="合成音源", album="声学校验", track=2, multi=True, art=True):
    raw = path.read_bytes()
    assert raw[:4] == b"fLaC"
    end = 4
    while True:
        flag = raw[end]
        end += 4 + int.from_bytes(raw[end + 1:end + 4], "big")
        if flag & 128:
            break

    def block(kind, content):
        return bytes([kind]) + len(content).to_bytes(3, "big") + content

    def piece(value):
        data = value.encode("utf-8")
        return struct.pack("<I", len(data)) + data

    lyrics = "[00:00.00]合成音频\n[00:03.50]第一段\n[00:08.00]第二段"
    fields = ["TITLE=" + title, "ARTIST=" + artist, "ALBUM=" + album, "ALBUMARTIST=工作台实验室",
              "TRACKNUMBER=" + str(track), "DISCNUMBER=1", "DATE=2026", "GENRE=Instrumental",
              "LYRICS=" + lyrics, "CUSTOM=keep me"]
    if multi:
        fields.append("ARTIST=第二艺人")
    comment = piece("MusicWorkbench test") + struct.pack("<I", len(fields)) + b"".join(map(piece, fields))
    cover = png()
    picture = struct.pack(">II", 3, 9) + b"image/png" + struct.pack(">IIIIII", 0, 192, 192, 24, 0, len(cover)) + cover
    result = b"fLaC" + block(0, raw[8:42]) + block(4 if art else 132, comment)
    path.write_bytes(result + (block(134, picture) if art else b"") + raw[end:])


def digest(path):
    data = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 18), b""):
            data.update(block)
    return data.hexdigest()


def pcm(path):
    with wave.open(path if isinstance(path, io.BytesIO) else str(path), "rb") as stream:
        shape = stream.getparams()[:4]
        samples = hashlib.sha256()
        for data in iter(lambda: stream.readframes(65536), b""):
            samples.update(data)
        return shape, samples.hexdigest()


def suite(binary, directory):
    def run(*args, reject=None):
        p = subprocess.run([binary, *map(str, args)], text=True, capture_output=True, timeout=120)
        if reject:
            assert p.returncode == 1 and reject in p.stderr, (args, p.returncode, p.stderr)
        else:
            assert p.returncode == 0, (args, p.returncode, p.stderr)
        return p.stdout.strip()

    print(run())
    root = directory / "外置 测试 # 100% [A&B] 🎼"
    root.mkdir()
    dest = root / "成品"
    dest.mkdir()
    packet = root / "合成帧.bin"
    for rate in (44100, 48000):
        for channels in (1, 2):
            def frame(index):
                pad = index & 1 if rate == 44100 else 0
                extra = 4 if rate == 48000 else 0
                header = bytes([255, 251, 224 + extra + 2 * pad, 192 if channels == 1 else 68])
                return header + bytes(144 * 320000 // rate + pad - 4)
            data = b"".join(frame(i) for i in range(85))
            count = 83 * 1152 - 15
            case = ("mp3-frames", packet, rate, channels, count)
            packet.write_bytes(data + frame(85)[:327])
            assert int(run(*case)) == len(data)
            packet.write_bytes(data[:-2])
            run(*case, reject="不完整")
            packet.write_bytes(data[:len(frame(0))])
            run(*case, reject="提前结束")
            packet.write_bytes(data + b"0" * 7000)
            run(*case, reject="尾部长度异常")
            packet.write_bytes(data[:len(frame(0))] + b"X" + data[len(frame(0)) + 1:])
            run(*case, reject="帧格式")
    print("MP3 framing: mono/stereo, 44.1/48 kHz, partial padding and damaged headers passed")
    for width, channels, rate in [(1, 1, 22051), (2, 2, 44100), (3, 1, 96000), (4, 2, 48000)]:
        name = f"原声 {width * 8} 位"
        source = root / (name + ".wav")
        tone(source, 1, rate, width, channels)
        original = digest(source)
        encoded = dest / run("flac", source, dest, name, 5)
        assert run("inspect", encoded).startswith(f"FLAC {rate} {width * 8} {channels} ")
        decoded = dest / run("wav", encoded, dest, name)
        assert pcm(source) == pcm(decoded)
        assert original == digest(source)
        print("PCM roundtrip", *pcm(source))
        with wave.open(str(source), "rb") as stream:
            full = stream.readframes(stream.getnframes())
        for original_stream in (source, encoded):
            for mode in ("cue-wav", "cue-flac"):
                joined = bytearray()
                for n, (start, end) in enumerate(((0, 1), (1, 19), (19, 22), (22, 74), (74, -1))):
                    name = f"分轨 {width}-{original_stream.suffix[1:]}-{mode}-{n}"
                    part = dest / run(mode, original_stream, dest, name, start, end)
                    assert "TITLE=" + name in run("inspect", part)
                    if mode == "cue-flac":
                        part = dest / run("wav", part, dest, name + " decoded")
                    with wave.open(str(part), "rb") as chunk:
                        data = chunk.readframes(chunk.getnframes())
                    a = (start * rate + 37) // 75
                    b = rate if end == -1 else (end * rate + 37) // 75
                    assert data == full[a * width * channels:b * width * channels], name
                    joined.extend(data)
                assert joined == full
        assert digest(source) == original
    print("80 CUE segments, both input and output formats, 16 sample-exact reassemblies passed")
    for width, channels, rate in [(2, 1, 8000), (2, 2, 44100), (2, 1, 48000),
                                  (3, 1, 44100), (3, 2, 96000), (3, 2, 192000)]:
        stem = f"苹果无损 {width}-{channels}-{rate}"
        raw = root / (stem + ".wav")
        tone(raw, 0.831, rate, width, channels)
        original = pcm(raw)
        apple = dest / run("alac", raw, dest, stem)
        assert run("inspect", apple).startswith(f"ALAC {rate} {width * 8} {channels} ")
        before = set(dest.iterdir())
        buffer = subprocess.check_output([binary, "preview", apple, dest, "test"])
        assert pcm(io.BytesIO(buffer)) == original
        run("preview-cancel", apple, dest, "test", reject="任务已取消")
        run("preview-stale", apple, dest, "test", reject="重新确认")
        assert set(dest.iterdir()) == before
        assert original == pcm(dest / run("wav", apple, dest, stem))
        intermediate = dest / run("flac", apple, dest, stem)
        assert original == pcm(dest / run("wav", intermediate, dest, stem))
        second = dest / run("alac", intermediate, dest, stem)
        assert original == pcm(dest / run("wav", second, dest, stem))
    for bits in (8, 32):
        run("alac", root / f"原声 {bits} 位.wav", dest, "不可降位", reject="16 位和 24 位")
    print("ALAC: 6 anonymous PCM previews, cancellation and stale inputs, 18 exact round trips, 8/32-bit rejection passed")
    source = root / "原声 16 位.wav"
    collision = dest / "保留.flac"
    collision.write_bytes(b"untouched")
    result = run("flac", source, dest, "保留")
    assert result == "保留 (2).flac" and collision.read_bytes() == b"untouched"
    tagged = dest / result
    tagged_flac(tagged)
    original = digest(tagged)
    info = run("inspect", tagged)
    assert info.startswith(f"FLAC 44100 16 2 1000 1 {len(png())}") and "TITLE=潮汐" in info
    assert info.count("\nARTIST=") == 2 and "LYRICS=[00:00.00]" in info and "DISCNUMBER=1" in info
    apple = dest / run("alac", tagged, dest, "带封面")
    assert run("inspect", apple) == info.replace("FLAC ", "ALAC ", 1)
    assert png() in apple.read_bytes() and original == digest(tagged)
    after_apple = dest / run("tags", apple, dest, "新曲", 0, "新曲名")
    assert run("inspect", after_apple) == run("inspect", apple).replace("TITLE=潮汐", "TITLE=新曲名")
    assert png() in after_apple.read_bytes()
    run("tags", apple, dest, "多值", 1, "单值", reject="多值字段")
    archive = dest / run("archive", tagged, dest, "02 - 潮汐", "工作台实验室", "海岸线 #1")
    assert archive.relative_to(dest).as_posix() == "工作台实验室/海岸线 #1/02 - 潮汐.flac"
    assert archive.read_bytes() == tagged.read_bytes()
    run("archive", tagged, dest, "02 - 潮汐", "工作台实验室", "海岸线 #1", reject="目标已存在")
    run("archive", tagged, dest, "02 - 潮汐", "..", "海岸线", reject="文件名无效")
    run("archive", tagged, dest, "02 - 潮汐", "外置", "a/b", reject="文件名无效")
    (archive.parent / "03 - 第三首.lrc").write_bytes(b"keep")
    run("archive", tagged, dest, "03 - 第三首", "工作台实验室", "海岸线 #1", reject="同名歌词")
    outside = root / "另一目录"
    outside.mkdir()
    (dest / "目录链接").symlink_to(outside, target_is_directory=True)
    run("archive", tagged, dest, "目标", "目录链接", "专辑", reject="符号链接")
    (archive.parent.parent / "专辑链接").symlink_to(outside, target_is_directory=True)
    run("archive", tagged, dest, "目标", "工作台实验室", "专辑链接", reject="符号链接")
    assert not list(outside.iterdir()) and archive.read_bytes() == tagged.read_bytes()
    print("Archive: exact copy, occupied and lyric collisions, invalid names and both symlink levels passed")
    picture = root / "合成图 #1.png"
    picture.write_bytes(png())
    clean_flac = dest / run("flac", source, dest, "无图")
    clean_apple = dest / run("alac", source, dest, "无图")
    for clean in (source, clean_flac, clean_apple):
        initial = digest(clean)
        decorated = dest / run("picture", clean, dest, "新封面", picture)
        assert png() in decorated.read_bytes()
        assert run("inspect", decorated).splitlines()[0].endswith(f"1 {len(png())}")
        run("picture", decorated, dest, "已有图", picture, reject="已有封面")
        run("stale-picture", clean, dest, "过期图片", picture, reject="封面文件已变化")
        run("picture", clean, dest, "伪图片", source, reject="完整的 PNG")
        assert digest(clean) == initial
    print("WAV, FLAC, ALAC pictures: byte preservation, stale / invalid / existing cover checks passed")
    invalid = root / "坏音轨.m4a"
    invalid.write_bytes(apple.read_bytes()[:64] + b"broken")
    run("wav", invalid, dest, "损坏音轨", reject="无法识别")
    edited = dest / run("tags", tagged, dest, "副本", 0, "新标题")
    updated = run("inspect", edited)
    assert updated == info.replace("TITLE=潮汐", "TITLE=新标题")
    assert b"CUSTOM=keep me" in edited.read_bytes() and png() in edited.read_bytes()
    assert original == digest(tagged)
    run("tags", tagged, dest, "受保护", 1, "单个艺人", reject="多值字段")
    lyric = "[00:01.20]中文歌词 #1\n[00:04.15]新一行"
    copy = dest / run("tags", source, dest, "有歌词", 8, lyric)
    assert "LYRICS=" + lyric in run("inspect", copy) and pcm(source) == pcm(copy)
    external = dest / run("lrc", tagged, dest, "歌词", 8, lyric)
    assert external.read_text() == lyric
    decoded = dest / run("wav", tagged, dest, "带标签")
    assert pcm(decoded) == pcm(source)
    assert "TITLE=潮汐" in run("inspect", decoded) and png() in decoded.read_bytes()
    print("TagLib multi-value, title, artwork, lyrics, PCM preservation and no-clobber passed")
    resumed = dest / run("resume", source, dest, "恢复")
    assert resumed.exists()
    broken = root / "截断.wav"
    broken.write_bytes(source.read_bytes()[:-123])
    damaged = root / "损坏.flac"
    damaged.write_bytes(tagged.read_bytes()[:-250])
    bad = root / "非音乐.wav"
    bad.write_bytes(b"This is not a wave file.")
    before = sorted(dest.iterdir())
    run("cue-flac", source, dest, "负数", -1, 55, reject="分轨区间无效")
    run("cue-wav", tagged, dest, "倒序", 40, 38, reject="分轨区间无效")
    run("cue-flac", source, dest, "越界", 40, 76, reject="超出音频长度")
    run("cue-wav", tagged, dest, "越界", 75, -1, reject="超出音频长度")
    run("changed", source, dest, "旧内容", reject="源文件已变化")
    run("cancel", source, dest, "取消", reject="取消")
    run("flac", source, dest, "../跳出", reject="文件名无效")
    run("flac", source, dest, ".hidden", reject="文件名无效")
    run("flac", source, dest, "等级", 9, reject="压缩等级")
    run("flac", tagged, dest, "错误格式", reject="无损转码")
    run("flac", broken, dest, "截断", reject="WAV")
    run("wav", damaged, dest, "截断", reject="FLAC")
    run("inspect", bad, reject="无法识别")
    assert before == sorted(dest.iterdir()) and not (root / "跳出.flac").exists()
    print("Pause, resume, cancel, stale input, invalid paths, bad parameters, damaged data passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mwb-test-") as folder:
        suite(args.binary.resolve(), Path(folder))
