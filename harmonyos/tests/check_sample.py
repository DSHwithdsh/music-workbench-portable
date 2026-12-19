"""Offline check of a copy of one complete public sample download directory."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def run(*args):
    return subprocess.check_output([str(v) for v in args])


def validate(source_dir, output_dir, ffmpeg, ffprobe):
    src = json.loads((source_dir / 'sample.json').read_text(encoding='utf-8'))['items'][0]
    source = source_dir / src['object']
    assert source.stat().st_size == src['bytes']
    assert hashlib.sha256(source.read_bytes()).hexdigest() == src['sha256']
    stem = Path(src['artist']) / src['album'] / src['title']
    files = [p.relative_to(output_dir) for p in output_dir.rglob('*') if p.is_file()]
    assert set(files) == {stem.with_suffix(x) for x in ('.wav', '.flac', '.m4a')}, files
    result = []
    for name in sorted(files):
        path = output_dir / name
        info = json.loads(run(ffprobe, '-v', 'error', '-select_streams', 'a', '-show_streams',
                              '-show_format', '-of', 'json', path))
        stream, = info['streams']
        codec = {'.flac': 'flac', '.m4a': 'aac', '.wav': 'pcm_s16le'}[name.suffix]
        assert stream['codec_name'] == codec and stream['sample_rate'] == '44100' and stream['channels'] == 2
        pcm = run(ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', path, '-map', '0:a:0', '-f', 's16le', '-')
        if name.suffix == '.wav':
            assert path.read_bytes() == source.read_bytes()
        else:
            tags = {k.lower(): v for k, v in info['format']['tags'].items()}
            for field in ('title', 'album', 'artist'):
                assert tags[field] == src[field]
        if codec == 'aac':
            assert stream['profile'] == 'LC'
            assert abs(len(pcm) // 4 - 88200) <= 2 * 1024
        else:
            assert pcm == source.read_bytes()[44:]
        result.append(dict(codec=codec, size=path.stat().st_size, duration=stream['duration'],
                           sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                           frames=len(pcm) // 4, pcm_sha256=hashlib.sha256(pcm).hexdigest()))
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    if len(sys.argv) != 5:
        sys.exit('check_sample.py SOURCE_FIXTURE OUTPUT_COPY FFMPEG FFPROBE')
    validate(*(Path(arg) for arg in sys.argv[1:]))
