"""Bounded memory long-track test. Pass an empty folder to keep the generated files."""
import argparse
import json
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time

from test_core import digest, pcm, tone


def check(binary, root, seconds):
    root.mkdir(parents=True, exist_ok=True)
    if any(item for item in root.iterdir() if not item.name.startswith("._")):
        raise ValueError("use an empty directory")
    source = root / "长音频 #1.wav"
    tone(source, seconds, rate=96000, width=3, channels=2)
    before = digest(source)
    shape, sha = pcm(source)
    assert shape == (2, 3, 96000, 96000 * seconds)
    result = dict(seconds=seconds, source_bytes=source.stat().st_size, stereo_pcm_s24le_sha256=sha)
    current = source
    for mode in ("flac", "wav"):
        start = time.monotonic()
        output = subprocess.check_output([binary, mode, current, root, "校验"], text=True, timeout=1200)
        current = root / output.strip()
        result[mode] = dict(elapsed_seconds=round(time.monotonic() - start, 3), size_bytes=current.stat().st_size)
    assert pcm(current) == (shape, sha)
    assert before == digest(source)
    result["verified"] = True
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    result["peak_child_rss_bytes"] = rss if sys.platform == "darwin" else rss * 1024
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--keep", type=Path)
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 3600:
        parser.error("duration must be 1–3600 seconds")
    with tempfile.TemporaryDirectory(prefix="mwb-large-") as folder:
        check(args.binary.resolve(), args.keep or Path(folder), args.seconds)
