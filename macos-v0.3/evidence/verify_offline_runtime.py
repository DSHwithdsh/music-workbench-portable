"""Probe the native bridge and bundled FFmpeg from a trusted local runtime ZIP."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import struct
import subprocess
import tempfile
import wave


SYMBOLS = ('mw_glass_attach', 'mw_table_attach', 'mw_links_attach', 'mw_discover_attach',
           'mw_library_attach', 'mw_tags_attach', 'mw_forms_attach', 'mw_table_press', 'mw_table_snapshot')
LOADER = b'''#include <dlfcn.h>
#include <stdio.h>
int main(int argc, char **argv) {
    if (argc < 3) return 3;
    void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!lib) { fprintf(stderr, "%s\\n", dlerror()); return 1; }
    for (int i = 2; i < argc; ++i) {
        if (!dlsym(lib, argv[i])) { fprintf(stderr, "%s\\n", dlerror()); return 2; }
    }
    return 0;
}
'''


def roundtrip(run, ffmpeg, work, env, label, expected_channels, expected_rate, pcm):
    wav, flac = work / f'合成 {label}.wav', work / f'成品 {label}.flac'
    samples = len(pcm) // (expected_channels * 2)
    with wave.open(str(wav), 'wb') as audio:
        audio.setparams((expected_channels, 2, expected_rate, 0, 'NONE', 'not compressed'))
        audio.writeframes(pcm)
    run(ffmpeg, '-nostdin', '-v', 'error', '-i', wav, '-c:a', 'flac', flac, env=env)
    decoded = work / f'解码 {label}.wav'
    run(ffmpeg, '-nostdin', '-v', 'error', '-i', flac, '-c:a', 'pcm_s16le', decoded, env=env)
    try:
        with wave.open(str(decoded), 'rb') as audio:
            channels, width, rate, frames = audio.getparams()[:4]
            if (channels, width, rate, frames) != (expected_channels, 2, expected_rate, samples):
                raise ValueError('FFmpeg decoded WAV parameters differ from the synthetic source')
            actual = audio.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise ValueError('FFmpeg produced an invalid or incomplete decoded WAV') from exc
    if actual != pcm:
        raise ValueError('FFmpeg decoded PCM differs from the synthetic source')
    return {'channels': channels, 'sample_width_bytes': width, 'sample_rate_hz': rate, 'frames': frames}, actual


def verify(archive, expected):
    with archive.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != expected:
        raise ValueError('ZIP SHA-256 mismatch; nothing extracted or executed')
    with tempfile.TemporaryDirectory(prefix='mwb-runtime-', dir='/private/tmp') as tmp:
        work = Path(tmp)
        env = {'HOME': str(work), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin'}

        def run(*args, timeout=45, **kwargs):
            return subprocess.run(args, cwd=work, check=True, timeout=timeout, capture_output=True, **kwargs).stdout

        dest = work / 'APFS 中文 路径'
        run('/usr/bin/ditto', '-x', '-k', archive, dest, timeout=120)
        app = dest / 'MusicWorkbench.app'
        run('/usr/bin/codesign', '--verify', '--deep', '--strict', app)
        probe = work / 'probe'
        run('/usr/bin/xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64', '-Werror', '-x', 'c', '-', '-o', probe, input=LOADER)
        run(probe, app / 'Contents/Resources/native/libWorkbenchGlass.dylib', *SYMBOLS, env=env)
        ffmpeg = app / 'Contents/Frameworks/tools/bin/ffmpeg'
        samples = 12000
        pcm = b''.join(struct.pack('<h', (i * 271) % 65536 - 32768) for i in range(samples))
        mono, actual = roundtrip(run, ffmpeg, work, env, 'mono', 1, 48000, pcm)
        stereo_pcm = b''.join(struct.pack('<hh', (i * 271) % 65536 - 32768,
                                         (i * 571 + 1234) % 65536 - 32768) for i in range(11025))
        stereo, stereo_actual = roundtrip(run, ffmpeg, work, env, 'stereo', 2, 44100, stereo_pcm)
        return {'zip_sha256': digest, 'host': platform.platform(), 'resolved_symbols': SYMBOLS,
                'decoded_wav': mono,
                'stereo_roundtrip': {**stereo, 'pcm_bytes': len(stereo_actual),
                                     'pcm_sha256': hashlib.sha256(stereo_actual).hexdigest(), 'match': True},
                'native_entry_points_called': False, 'ffmpeg_roundtrip': {'codec': 'flac', 'samples': samples,
                'pcm_bytes': len(actual), 'pcm_sha256': hashlib.sha256(actual).hexdigest(), 'match': True},
                'not_run': ['application executable', 'GUI', 'fre:ac', 'FDK AAC', 'installer']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip', type=Path)
    parser.add_argument('--sha256', required=True, help='Expected digest from trusted build evidence')
    parser.add_argument('--report', type=Path, required=True, help='New output file (will not overwrite)')
    args = parser.parse_args()
    if args.report.exists():
        parser.error('Report already exists')
    try:
        result = verify(args.zip.resolve(strict=True), args.sha256)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        details = getattr(exc, 'stderr', None)
        parser.exit(1, f"{exc}\n{details.decode(errors='replace') if details else ''}")
    with args.report.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(f"Resolved {len(result['resolved_symbols'])} native symbols; {result['ffmpeg_roundtrip']['pcm_bytes']} PCM bytes match")


if __name__ == '__main__':
    main()
