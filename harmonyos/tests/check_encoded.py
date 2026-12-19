"""Independent full decode of a short synthetic PC output. No Python media bindings."""
import argparse
from array import array
import json
from pathlib import Path
import subprocess
import sys


def decode(path, ffmpeg):
    raw = subprocess.check_output([ffmpeg, "-xerror", "-v", "error", "-i", path,
                                   "-map", "0:a:0", "-f", "s16le", "-c:a", "pcm_s16le", "-"])
    samples = array("h", raw)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def inspect(binary, path):
    text = subprocess.check_output([binary, "inspect", path], text=True)
    header, _, tags = text.partition("\n")
    return header.split(), tags


def check(binary, ffmpeg, ffprobe, source, output):
    before, old_tags = inspect(binary, source)
    after, new_tags = inspect(binary, output)
    assert before[1:4:2] == after[1:4:2] and before[5:] == after[5:], (before, after)
    assert old_tags == new_tags
    stream = json.loads(subprocess.check_output([
        ffprobe, "-v", "error", "-select_streams", "a:0", "-show_streams", "-of", "json", output
    ]))["streams"][0]
    assert stream["codec_name"] == after[0].lower()
    if after[0] == "AAC":
        assert stream["profile"] == "LC" and output.suffix == ".m4a"
    else:
        assert after[0] == "MP3" and output.suffix == ".mp3" and int(stream["bit_rate"]) == 320000
    rate, channels = int(before[1]), int(before[3])
    assert int(stream["sample_rate"]) == rate and stream["channels"] == channels
    assert 500 <= int(before[4]) <= 60000, "Use the short synthetic fixtures"
    reference = decode(source, ffmpeg)
    result = decode(output, ffmpeg)
    frames = len(reference) // channels
    # Find the encoder delay by minimising absolute error over a non-silent passage.
    positions = [i * channels for i in range(frames // 4, frames // 4 + rate // 5, 83)]
    def error(offset):
        return sum(abs(reference[i] - result[i + channels * offset]) for i in positions)
    lag = min(range(0, 4097), key=error)
    tail = len(result) // channels - lag - frames
    assert 0 <= tail < 2304, (output.name, lag, tail)
    for channel in range(channels):
        for start in (0, frames - rate // 2):
            indices = range(start * channels + channel, len(reference), channels * 13)
            power = sum(reference[i] ** 2 for i in indices)
            noise = sum((reference[i] - result[lag * channels + i]) ** 2 for i in indices)
            assert power and power > 30 * noise, (output.name, channel, start, lag, power, noise)
    print(f"PASS {output.name} {rate} Hz {channels}ch {int(stream['bit_rate'])} b/s "
          f"delay={lag} tail={tail} frames, tags and artwork size match")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("outputs", type=Path, nargs="+")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    for file in args.outputs:
        check(args.binary.resolve(), args.ffmpeg, args.ffprobe, args.source, file)
