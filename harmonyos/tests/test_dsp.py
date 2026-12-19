"""Check the shared PCM conversion path without any HarmonyOS or user files."""
from pathlib import Path
import math
import subprocess
import sys
import tempfile
import wave

from test_core import tone, tagged_flac


def read_pcm(path):
    with wave.open(str(path), 'rb') as stream:
        params = (stream.getnchannels(), stream.getsampwidth(), stream.getframerate(), stream.getnframes())
        return params, stream.readframes(params[3])


def check_tone(path, rate, bits, channels, frames):
    (count, width, hz, length), pcm = read_pcm(path)
    assert (count, width, hz) == (channels, bits // 8, rate)
    assert abs(length - frames) <= 1, (length, frames)
    assert len(pcm) == count * width * length
    for channel in range(count):
        # Independent time-domain reference, including the final 10 ms before the filter tail.
        scale = 1 << (bits - 1)
        frequency = 440 + channel * 55
        for part in (range(100, length - 100, 7), range(length - rate // 100, length - 32)):
            error = 0
            for n in part:
                i = (n * count + channel) * width
                value = int.from_bytes(pcm[i:i + width], 'little', signed=width != 1)
                if width == 1:
                    value -= 128
                expected = math.sin(2 * math.pi * frequency * n / rate) / 7
                error += (value / scale - expected) ** 2
            rms = math.sqrt(error / len(part))
            assert rms < (0.012 if width == 1 else 0.0004), (path, channel, rms)


def run_tests(binary, root):
    def run(op, source, *args, fail=''):
        cmd = [str(binary), op, str(source)]
        if op != "inspect":
            cmd += [str(root)] + [str(x) for x in args]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if fail:
            assert result.returncode != 0 and fail in result.stderr, (cmd, result)
        else:
            assert result.returncode == 0, (cmd, result.stderr)
            if op == "inspect":
                return result.stdout
            return root / result.stdout.strip()

    conversions = 0
    for rate, bits, channels, target, depth in [
        (96000, 24, 2, 44100, 16), (192000, 32, 1, 48000, 24),
        (48000, 16, 2, 44100, 24), (44100, 24, 1, 48000, 24),
        (8000, 16, 1, 48000, 16), (22050, 8, 1, 44100, 8),
        (32000, 32, 2, 44100, 32), (48000, 24, 1, 48000, 16)
    ]:
        source = root / f'test {rate} {bits} {channels}.wav'
        tone(source, seconds=0.73145, rate=rate, width=bits // 8, channels=channels)
        length = read_pcm(source)[0][3] * target / rate
        flac = run("flac", source, "测试")
        tagged_flac(flac)
        sources = [source, flac]
        if bits in (16, 24):
            sources.append(run("alac", flac, "合成"))
        reference = None
        for item in sources:
            for output in (["wav", "flac", "alac"] if depth in (16, 24) else ["wav", "flac"]):
                path = run("convert", item, "音频 #1", output, target, depth if bits != depth else 0)
                if item != source:
                    info = run("inspect", path)
                    assert 'TITLE=潮汐' in info and info.count('ARTIST=') >= 2
                    assert info.splitlines()[0].split()[5] == '1'
                decoded = path if output == "wav" else run("wav", path, "还原")
                check_tone(decoded, target, depth, channels, length)
                data = read_pcm(decoded)
                if reference is None:
                    reference = data
                assert data == reference, (item, output)
                conversions += 1
    source = root / "位深.wav"
    tone(source, seconds=0.1)
    promoted = run("convert", source, "升级", "wav", 0, 24)
    old = read_pcm(source)[1]
    assert read_pcm(promoted)[1] == b''.join(b'\0' + old[i:i + 2] for i in range(0, len(old), 2))
    for rate, depth, error in [(0, 16, '无损转码'), (1234, 16, '采样率'), (44100, -1, '位深')]:
        run('convert', source, '拒绝', 'wav', rate, depth, fail=error)
    assert not list(root.glob('拒绝*'))
    assert not list(root.glob('.mwb-*'))
    print(f'DSP: {conversions} conversions, timing, channel tones, tails, metadata and artwork, exact promotion and invalid settings passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        run_tests(Path(sys.argv[1]).resolve(), Path(folder))
