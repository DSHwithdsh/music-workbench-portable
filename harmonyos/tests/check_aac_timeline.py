"""Compare short synthetic PCM and AAC playback after applying MP4 edits."""
from array import array
import json
from pathlib import Path
import subprocess
import sys


def run(*args):
    return subprocess.check_output([str(v) for v in args])


def check(ffmpeg, ffprobe, reference, output, *, max_seconds=60):
    def decoded(path, *args):
        pcm = array('h', run(ffmpeg, '-nostdin', '-v', 'error', '-xerror', *args, '-i', path,
                             '-map', '0:a:0', '-acodec', 'pcm_s16le', '-f', 's16le', '-'))
        if sys.byteorder != 'little':
            pcm.byteswap()
        return pcm

    source = decoded(reference)
    info = json.loads(run(ffprobe, '-v', 'error', '-select_streams', 'a', '-show_streams',
                          '-show_packets', '-of', 'json', output))
    stream, = info['streams']
    rate, channels = int(stream['sample_rate']), stream['channels']
    assert stream['codec_name'] == 'aac' and stream['profile'] == 'LC'
    frames = len(source) // channels
    assert rate // 2 <= frames <= max_seconds * rate and frames * channels == len(source)
    packages = info['packets']
    assert stream['time_base'] == f'1/{rate}' and stream['duration_ts'] == frames and stream['start_pts'] == 0
    assert len(packages) == (frames + 1023) // 1024 + 1
    assert any(d.get('skip_samples') == 1024 for d in packages[0]['side_data_list'])
    for i, packet in enumerate(packages):
        assert packet['pts'] == packet['dts'] == (i-1)*1024
        assert packet['duration'] == min(1024, frames - packet['pts'])
    normal = decoded(output)
    raw = decoded(output, '-ignore_editlist', '1')
    assert len(raw) == len(packages) * 1024 * channels
    assert len(source) <= len(normal) < len(source) + channels * 1024
    assert normal == raw[1024*channels:1024*channels+len(normal)]
    # Compare the timeline at offset zero, without any post-hoc adjustment.
    ratios = []
    for ch in range(channels):
        for start, end in [(0, rate // 2), (0, frames), (frames - rate // 2, frames)]:
            section = range(start * channels + ch, end * channels, 13 * channels)
            power = sum(source[j] ** 2 for j in section)
            error = sum((source[j] - normal[j]) ** 2 for j in section)
            assert power > 30 * error, (output.name, ch, start, power, error)
            ratios.append(round(power / max(1, error), 2))
    print(f"{output.name} {rate}Hz {channels}ch, timeline={frames}, packets={len(packages)}, "
          f"decoded={len(normal)//channels}, extra={len(normal)//channels-frames}, min power ratio={min(ratios)}")


if __name__ == '__main__':
    if len(sys.argv) != 5:
        sys.exit('check_aac_timeline.py FFMPEG FFPROBE SHORT_SYNTHETIC_SOURCE M4A')
    check(*(Path(arg) for arg in sys.argv[1:]))
