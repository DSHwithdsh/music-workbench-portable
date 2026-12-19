"""Generate non-periodic 16-bit input that stays audible right up to EOF."""
import argparse
from array import array
import math
from pathlib import Path
import sys
import wave


def make(out):
    out.mkdir(parents=True, exist_ok=False)
    for rate in (44100, 48000):
        for channels in (1, 2):
            path = out / f"终点 {rate}-{channels}.wav"
            count = rate * 3 + (193 if channels == 1 else 613)
            data = array("h")
            for n in range(count):
                t = n / rate
                for channel in range(channels):
                    phase = 2 * math.pi * ((241 + 29 * channel) * t + 67 * t * t)
                    data.append(round(5500 * math.sin(phase) + 2100 * math.sin(3.02 * phase)))
            if sys.byteorder != "little":
                data.byteswap()
            with wave.open(str(path), "wb") as stream:
                stream.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
                stream.writeframes(data.tobytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    make(parser.parse_args().out)
