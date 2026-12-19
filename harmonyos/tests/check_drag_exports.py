"""Validate only exports from make_drag_source.py. Never pass an original music library."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("sender", type=Path, help="generated sender project")
    cli.add_argument("exports", type=Path, help="a clean export folder copied from the simulator")
    cli.add_argument("--ffmpeg", default="ffmpeg")
    cli.add_argument("--core-test", required=True)
    args = cli.parse_args()
    source = args.sender / "entry/src/main/resources/rawfile"

    def pcm(file):
        return subprocess.check_output([args.ffmpeg, "-v", "error", "-xerror", "-i", str(file),
                                        "-map", "0:a:0", "-c:a", "pcm_s16le", "-f", "s16le", "-"])

    first, second = pcm(source / "synthetic.wav"), pcm(source / "second.wav")
    part1, part2 = pcm(args.exports / "第一部分.flac"), pcm(args.exports / "第二部分.flac")
    copy = args.exports / "清晨的光.wav"
    if first != pcm(copy) or first != pcm(args.exports / "拖放样本 #1.flac"):
        raise ValueError("first track PCM changed")
    if second != pcm(args.exports / "秋日.flac"):
        raise ValueError("second track PCM changed")
    if part1 + part2 != first or len(part1) != 66444 * 4:
        raise ValueError("CUE boundaries changed")
    if (source / "cover.png").read_bytes() not in copy.read_bytes():
        raise ValueError("PNG missing or re-encoded")
    info = subprocess.check_output([args.core_test, "inspect", str(copy)]).decode()
    for text in ["TITLE=清晨的光", "ARTIST=测试乐团", "ALBUM=合成专辑",
                 "LYRICS=" + (source / "song.lrc").read_text(encoding="utf-8").strip()]:
        if text not in info:
            raise ValueError("tag verification failed")
    print("PASS WAV with original PNG and lyrics, FLAC x2, gapless CUE", len(part1) // 4, len(part2) // 4)
    for raw in first, second:
        print("frames", len(raw) // 4, "PCM SHA-256", sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
