"""Independently check only the two deterministic WAVs created by this lab."""
import argparse
import hashlib
from pathlib import Path
import struct
import wave


CHECKSUMS = {
    40: "181cbd13fd9b81a812549fd49105952664c51432681294fda18a1590c6fdaed1",
    180: "a455807ccf8c5cac5ab6a45b218b38bdd2b15c39406afaa460945635c69d4c24",
}
RATE = 44100


def check(path):
    size = path.stat().st_size
    seconds, remainder = divmod(size - 44, RATE * 4)
    if remainder or seconds not in CHECKSUMS:
        raise ValueError("unexpected file size")
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(262144), b""):
            sha.update(block)
        stream.seek(0)
        with wave.open(stream, "rb") as audio:
            if audio.getparams()[:5] != (2, 2, RATE, RATE * seconds, "NONE"):
                raise ValueError("unexpected WAV format")
            # Both integer triangle periods divide 44100 exactly.
            pcm = b"".join(struct.pack("<hh", *(
                (2 * abs(i % (2 * n) - n) - n) * 48 for n in (50, 35)
            )) for i in range(RATE))
            for second in range(seconds):
                if audio.readframes(RATE) != pcm:
                    raise ValueError(f"PCM mismatch at second {second}")
            if audio.readframes(1):
                raise ValueError("extra audio")
    if sha.hexdigest() != CHECKSUMS[seconds]:
        raise ValueError("unexpected file digest")
    return f"PASS {seconds} s  {size} bytes  {seconds * RATE} frames  {sha.hexdigest()}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", metavar="WAV", type=Path, nargs="+")
    for index, file in enumerate(parser.parse_args().files, 1):
        try:
            print(check(file))
        except (OSError, ValueError, wave.Error, EOFError) as error:
            parser.error(f"input {index}: {error}")
