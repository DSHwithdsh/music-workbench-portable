"""Create an original 3:12 ALAC test track and check the files pulled back from the PC."""
from array import array
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

from check_aac_timeline import check as check_aac

RATE = 44100
FRAMES = RATE * 192
TITLE = "落日回旋"
ARTIST = "合成音源"
ALBUM = "整曲测试"
OBJECT = TITLE + " #1 & 100%.m4a"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def apple_double(path):
    # On exFAT macOS stores extended attributes next to the HDC copy.
    # Never ignore an extra track, a partial download or an unpaired file.
    if not path.name.startswith('._') or path.name[2:] in ('', '.', '..') or path.is_symlink():
        return False
    peer = path.with_name(path.name[2:])
    if not peer.exists() or peer.is_symlink():
        return False
    with path.open('rb') as f:
        return f.read(8) == bytes.fromhex('0005160700020000')


def compose(path):
    # 80 bars at 100 BPM. Different channel mixes and a distinct final cadence
    # make dropped, repeated or swapped data detectable near both ends.
    beat = RATE * 3 // 5

    @lru_cache(None)
    def note(key):
        step = math.tau * 440 * 2 ** ((key - 69) / 12) / RATE
        return array('h', (round(3050 * min(1, i / 220, (beat - i) / 500) *
                                math.exp(-2 * i / beat) *
                                (math.sin(i * step) + 0.22 * math.sin(2 * i * step)))
                           for i in range(beat)))

    with wave.open(str(path), 'wb') as out:
        out.setparams((2, 2, RATE, FRAMES, 'NONE', ''))
        for bar in range(80):
            root = (48, 55, 57, 52, 53, 50, 55, 48)[bar % 8]
            third = 3 if root in (57, 52, 50) else 4
            chord = (0, third, 7, 12, 12 + third, 19)
            for pulse in range(4):
                top = (pulse + bar + bar // 8) % 6
                if bar == 79:
                    top = (5, 4, 2, 3)[pulse]
                melody = note(root + 12 + chord[top])
                bass = note(root - 12 + (7 if pulse == 2 else 0))
                pad = note(root + chord[(pulse + bar // 4) % 4])
                block = array('h')
                for a, b, c in zip(melody, bass, pad):
                    block.append(3 * a + 2 * b + c)
                    block.append(2 * a + 2 * b + 3 * c)
                if sys.byteorder != 'little':
                    block.byteswap()
                out.writeframesraw(block.tobytes())


def create(directory, ffmpeg):
    music = directory / 'music'
    music.mkdir(parents=True, exist_ok=False)
    original = directory / 'reference.wav'
    compose(original)
    source = music / OBJECT
    subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-n', '-i', original, '-bitexact', '-c:a', 'alac',
                    '-metadata', 'artist=' + ARTIST, '-metadata', 'album=' + ALBUM, '-metadata', 'title=' + TITLE,
                    '-metadata', 'track=1', '-metadata', 'disc=1', source], check=True)
    # Synthetic IDs remain local to the test service. Never associate this audio with a real song.
    track = dict(id='9000000000000000312', attributes=dict(name=TITLE, albumName=ALBUM, artistName=ARTIST,
                 discNumber=1, trackNumber=1, durationInMillis=192000))
    event = dict(version=1, path=OBJECT, track=track, album=dict(id='9200000000000000312'), position=1)
    with (directory / 'events.jsonl').open('x', encoding='utf-8') as log:
        log.write('AMDL_ARTIFACT::' + json.dumps(event, ensure_ascii=False) + '\n')
    print(f'ALAC {source.stat().st_size} bytes SHA-256 {sha(source)}')


def sample(directory, ffmpeg):
    """Make the small, standalone public fixture using only synthesized audio."""
    directory.mkdir(parents=True, exist_ok=False)
    target = directory / 'rondo.flac'
    with tempfile.TemporaryDirectory(dir=directory) as work:
        original = Path(work) / 'reference.wav'
        compose(original)
        subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-n', '-i', original, '-map_metadata', '-1',
                        '-ac', '1', '-ar', '22050', '-bitexact', '-c:a', 'flac', '-compression_level', '10',
                        '-metadata', 'artist=' + ARTIST, '-metadata', 'album=' + ALBUM,
                        '-metadata', 'title=' + TITLE, target], check=True)
    record = dict(title=TITLE, artist=ARTIST, album=ALBUM, format='FLAC', bytes=target.stat().st_size,
                  durationMs=192000, sampleRate=22050, bitDepth=16, object=target.name,
                  allowExport=True, sha256=sha(target))
    with (directory / 'full.json').open('x', encoding='utf-8') as out:
        json.dump(dict(version=1, items=[record]), out, indent=2, ensure_ascii=False)
        out.write('\n')
    print(f'FLAC {target.stat().st_size} bytes SHA-256 {sha(target)}')


def controls(directory, target, ffmpeg):
    """Same thirty seconds of audio, once with an incorrect full work length, once accurate."""
    music = target / 'music'
    music.mkdir(parents=True, exist_ok=False)
    event = json.loads((directory / 'events.jsonl').read_text(encoding='utf-8').split('::', 1)[1])
    with (target / 'events.jsonl').open('x', encoding='utf-8') as log:
        for i, (name, title) in enumerate([(OBJECT, TITLE), ('短序.m4a', '短序')]):
            command = [ffmpeg, '-nostdin', '-v', 'error', '-n', '-i', directory / 'music' / OBJECT,
                       '-t', '30', '-c:a', 'alac']
            if i:
                event['path'] = name
                event['track']['id'] = '9000000000000000030'
                event['track']['attributes'].update(name=title, durationInMillis=30000, trackNumber=2)
                event['position'] = 2
                command += ['-metadata', 'title=' + title, '-metadata', 'track=2']
            subprocess.run(command + [music / name], check=True)
            log.write('AMDL_ARTIFACT::' + json.dumps(event, ensure_ascii=False) + '\n')


def decode(ffmpeg, path):
    return subprocess.check_output([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', path,
                                    '-map', '0:a:0', '-f', 's16le', '-'])


def check(directory, output, ffmpeg, ffprobe, direct=False):
    if direct:
        source = directory / 'rondo.flac'
        record, = json.loads((directory / 'full.json').read_text(encoding='utf-8'))['items']
        assert record['object'] == source.name and record['format'] == 'FLAC' and record['allowExport'] is True
        assert record['bytes'] == source.stat().st_size and record['sha256'] == sha(source)
        assert (record['durationMs'], record['sampleRate'], record['bitDepth']) == (192000, 22050, 16)
        rate, channels, original_codec = 22050, 1, 'flac'
        pcm = decode(ffmpeg, source)
    else:
        source = directory / 'music' / OBJECT
        rate, channels, original_codec = RATE, 2, 'alac'
        with wave.open(str(directory / 'reference.wav'), 'rb') as ref:
            assert ref.getparams()[:4] == (2, 2, RATE, FRAMES)
            pcm = ref.readframes(FRAMES)
    assert len(pcm) == rate * 192 * channels * 2
    files = sorted(p for p in output.rglob('*') if p.is_file() and not apple_double(p))
    parent = output / ARTIST / ALBUM
    assert len(files) == 3 and all(p.parent == parent for p in files), 'expected three products and no partials'
    seen = {}
    for path in files:
        info = json.loads(subprocess.check_output([ffprobe, '-v', 'error', '-select_streams', 'a',
                          '-show_streams', '-show_format', '-of', 'json', path]))
        stream, = info['streams']
        codec = stream['codec_name']
        assert codec not in seen and codec in ('alac', 'flac', 'aac')
        assert path.suffix == ('.flac' if codec == 'flac' else '.m4a')
        expected_rate = RATE if codec == 'aac' else rate
        assert stream['sample_rate'] == str(expected_rate) and stream['channels'] == channels
        assert stream['time_base'] == f'1/{expected_rate}' and stream['duration_ts'] == expected_rate * 192
        tags = {k.lower(): v for k, v in info['format']['tags'].items()}
        assert (tags['title'], tags['artist'], tags['album']) == (TITLE, ARTIST, ALBUM)
        if codec == original_codec:
            assert path.read_bytes() == source.read_bytes()
        if codec == 'aac':
            if direct:
                # The system encoder preset resamples the mono fixture to 44.1 kHz.
                with tempfile.TemporaryDirectory() as work:
                    ref = Path(work) / 'mono.wav'
                    subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-n', '-i', source,
                                    '-ar', str(RATE), '-c:a', 'pcm_s16le', ref], check=True)
                    check_aac(ffmpeg, ffprobe, ref, path, max_seconds=192)
            else:
                check_aac(ffmpeg, ffprobe, directory / 'reference.wav', path, max_seconds=192)
        else:
            assert stream['bits_per_raw_sample'] == '16'
            assert decode(ffmpeg, path) == pcm
        seen[codec] = dict(bytes=path.stat().st_size, sha256=sha(path), frames=stream['duration_ts'])
    print(json.dumps(dict(pcm_sha256=hashlib.sha256(pcm).hexdigest(), products=seen), indent=2))


def check_ranges(directory, log, online=False):
    # Exclude the 0-0 probe. Check actual requests, not the progress percentage.
    size = (directory / 'music' / OBJECT).stat().st_size
    block = 262144
    observed = [line.strip() for line in log.read_text(encoding='utf-8').splitlines()
                if line.startswith('FIXTURE ')]
    expected = [f'FIXTURE 192s {size} bytes SHA256 {sha(directory / "music" / OBJECT)}']
    if online:
        expected.extend(['FIXTURE no delivery without file service access', 'FIXTURE served synthetic catalog'])
    expected.append('FIXTURE full starts 1')
    for start in range(0, size, block):
        if start == 16 * block:
            expected.extend([f'FIXTURE one 503 at {start}', f'FIXTURE resumed at {start}'])
        expected.append(f'FIXTURE range bytes={start}-{min(start + block, size) - 1}')
    assert size > 16 * block and observed == expected, 'missing, repeated or unexpected range'
    print(f'{(size + block - 1) // block} ranges, one 503, resumed at {16 * block}, last byte {size - 1}')


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Run without -O so integrity checks are active')
    if len(sys.argv) == 4 and sys.argv[1] == 'create':
        create(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == 'sample':
        sample(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) == 5 and sys.argv[1] == 'controls':
        controls(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])
    elif len(sys.argv) == 4 and sys.argv[1] in ('ranges', 'online-ranges'):
        check_ranges(Path(sys.argv[2]), Path(sys.argv[3]), online=sys.argv[1] == 'online-ranges')
    elif len(sys.argv) == 6 and sys.argv[1] in ('check', 'check-sample'):
        check(Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:], direct=sys.argv[1] == 'check-sample')
    else:
        sys.exit('full_track.py create NEW_SOURCE FFMPEG | sample NEW_SAMPLE FFMPEG | '
                 'controls SOURCE NEW_CONTROLS FFMPEG | ranges|online-ranges SOURCE FIXTURE_LOG | '
                 'check SOURCE PULLED_DIRECTORY FFMPEG FFPROBE | check-sample SAMPLE PULLED_DIRECTORY FFMPEG FFPROBE')
