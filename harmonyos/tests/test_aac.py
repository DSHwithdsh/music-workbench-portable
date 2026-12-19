"""Check exact AAC packet/timeline preservation with an independent host FFmpeg CLI."""
import math
from array import array
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave


def exercise(root, binary, ffmpeg, rate, channels, frames):
    base = root / f"{rate}-{channels}-{frames}"
    source, packet, result = [base.with_suffix(ext) for ext in (".wav", ".aac", ".m4a")]
    data = array("h", (int(4900 * math.sin(2 * math.pi * (300 * i / rate + 29 * (i / rate) ** 2)))
                       for i in range(frames) for _ in range(channels)))
    if sys.byteorder != 'little':
        data.byteswap()
    with wave.open(str(source), 'wb') as out:
        out.setparams((channels, 2, rate, 0, 'NONE', 'not compressed'))
        out.writeframes(data.tobytes())
    subprocess.run([ffmpeg, '-v', 'error', '-i', source, '-map', '0:a:0', '-c:a', 'aac', '-b:a', '128000',
                    '-f', 'adts', packet], check=True)
    cmd = [binary, 'aac-m4a', packet, str(rate), str(channels), str(frames)]
    result.write_bytes(subprocess.check_output(cmd))

    def decode(path, *opts):
        return subprocess.check_output([ffmpeg, '-v', 'error', '-xerror', *opts, '-i', path, '-map', '0:a:0',
                                        '-c:a', 'pcm_s16le', '-f', 's16le', '-'])
    raw = decode(packet, '-f', 'aac')
    assert len(raw) == ((frames + 1023) // 1024 + 1) * 1024 * 2 * channels
    # Every packet must be recoverable, while a normal decode skips the
    # encoder delay. Some players still render unused samples at the end of
    # the final packet. Check the exact timeline inside the container too.
    assert raw == decode(result, '-ignore_editlist', '1')
    if frames >= 1023:
        fields = subprocess.check_output([binary, 'inspect', result], text=True).splitlines()[0].split()
        assert fields[0] == 'AAC' and int(fields[4]) == round(frames * 1000 / rate), fields
    normal = decode(result)
    assert 0 <= len(normal) // (2 * channels) - frames < 1024
    assert normal == raw[1024 * channels * 2:1024 * channels * 2 + len(normal)]
    # The last frame, the ADTS header and the advertised length must all be checked.
    def reject(args):
        failed = subprocess.run(args, capture_output=True)
        assert failed.returncode == 1 and not failed.stdout
    reject([binary, 'check-aac', result, str(rate), str(channels), str(frames + 1024)])
    reject([binary, 'check-aac', result, str(rate), str(channels), str(frames - 1)])
    encoded = packet.read_bytes()
    packet.write_bytes(encoded[:-1])
    reject(cmd)
    packet.write_bytes(b'\0' + encoded[1:])
    reject(cmd)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        cases = [(rate, channels, count) for rate in (44100, 48000) for channels in (1, 2)
                 for count in (1, 1023, 1024, 1025, 1024 * 13 - 1, 1024 * 13, 1024 * 13 + 1)]
        cases.append((48000, 2, 1152000))
        for params in cases:
            exercise(Path(folder), Path(sys.argv[1]).resolve(), sys.argv[2], *params)
        print("AAC playback timeline, full ADTS payload, decoder pre-roll and truncated frame checks passed")
