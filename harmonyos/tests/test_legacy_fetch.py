"""Loopback-only integration test for the optional Go metadata port, on ARM64 Linux."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

SONG = '9000000000000000312'
ALBUM = '9200000000000000312'
LINK = f'https://music.apple.com/cn/album/{ALBUM}?i={SONG}'
SHA = '99409ad4d1564736b578b8ef944ca1e71ccedd391433748b974d8e8b1d704717'


def run(engine, worker, fixture, source):
    assert os.geteuid() != 0 and platform.system() == 'Linux' and platform.machine() == 'aarch64'
    assert hashlib.sha256(source.read_bytes()).hexdigest() == SHA, 'use the 192 s synthetic ALAC only'
    with tempfile.TemporaryDirectory() as work, source.open('rb') as audio:
        base = Path(work)
        files = base / 'fixture'
        with (base / 'requests.log').open('w+') as log:
            p = subprocess.Popen([fixture, files, '--full-track'], stdin=audio, stdout=log, stderr=subprocess.STDOUT)
            try:
                for _ in range(200):
                    if (files / 'ready').exists():
                        break
                    assert p.poll() is None
                    time.sleep(.05)
                assert (files / 'ready').is_file()
                address = (files / 'address').read_text()
                assert address.startswith('https://127.0.0.1:')
                env = dict(os.environ, SSL_CERT_FILE=str(files / 'test.pem'))
                args = ['--catalog-url', address + 'catalog.json']
                auth = ['--origin-token-file', files / 'access']
                dest = base / '结果 #1 & 100%'

                def invoke(command, success):
                    child = subprocess.run(command, cwd=base, env=env, capture_output=True, timeout=40)
                    assert (child.returncode == 0) == success, (child.returncode, child.stderr.decode()[-250:])
                    assert (files / 'access').read_bytes() not in child.stdout + child.stderr
                    assert not list(base.glob('.mwb-incoming-*'))
                    if not success:
                        assert b'AMDL_ARTIFACT::' not in child.stdout and b'AMDL_SUMMARY::' not in child.stdout
                    return child.stdout.decode()

                take = [engine, '--fetch-to', dest, *args]
                invoke([*take, '--apple-link', LINK], False)
                for link in [LINK.replace('/cn/', '/us/'), LINK.replace(SONG, '1234'),
                             LINK.replace('music.apple.com', 'example.invalid')]:
                    invoke([*take, *auth, '--apple-link', link], False)
                invoke([*take, *auth, '--apple-link', LINK, '--fetch-format', 'AAC'], False)
                assert not dest.exists()
                log.seek(0)
                assert 'FIXTURE range' not in log.read()
                print('PASS no audio for absent access, wrong storefront, song, host or format', flush=True)

                events = invoke([*take, *auth, '--apple-link', LINK, '--fetch-format', 'ALAC'], True)
                assert str(base) not in events and address not in events
                records = [line.split('::', 1) for line in events.splitlines()]
                progress = [json.loads(s) for k, s in records if k == 'AMDL_PROGRESS']
                artifact, = [json.loads(s) for k, s in records if k == 'AMDL_ARTIFACT']
                summary, = [json.loads(s) for k, s in records if k == 'AMDL_SUMMARY']
                assert [k for k, _ in records][-2:] == ['AMDL_ARTIFACT', 'AMDL_SUMMARY']
                counts = [v['downloaded_bytes'] for v in progress]
                assert counts[0] == 0 and counts[-1] == source.stat().st_size and sorted(set(counts)) == counts
                assert progress[-1]['phase_percent'] == 100 and summary['saved'] == summary['artifacts'] == 1
                assert artifact['track']['id'] == SONG and artifact['album']['id'] == ALBUM
                assert artifact['track']['attributes']['durationInMillis'] == 192000
                result = dest / artifact['path']
                assert result.parent == dest and result.read_bytes() == source.read_bytes()
                catalog = dest / 'catalog.json'
                row, = json.loads(catalog.read_bytes())['items']
                assert row['sha256'] == SHA and row['adamId'] == SONG
                assert row['path'] == result.name and row['durationMs'] == 192000 and row['country'] == 'cn'
                assert not row.get('object') and address not in catalog.read_text()
                history = base / 'events.jsonl'
                history.write_text(events)
                for flag, path in [('--artifacts', history), ('--catalog', catalog)]:
                    invoke([worker, '--share', dest, flag, path, '--check'], True)
                invoke([*take, *auth, '--apple-link', LINK], False)
                assert result.read_bytes() == source.read_bytes()
                log.seek(0)
                trace = log.read()
                assert trace.count('FIXTURE full starts') == 1
                assert trace.count('FIXTURE one 503 at 4194304') == trace.count('FIXTURE resumed at 4194304') == 1
                assert trace.count('FIXTURE range ') == (source.stat().st_size + 262143) // 262144
                print('PASS loops=1 retry_offset=4194304 ranges=38 original_progress_events=%d bytes=%d sha256=%s' %
                      (len(progress), counts[-1], SHA), flush=True)
                print('PASS upstream artifact, digest-bound catalog accepted by standalone worker, no overwrite', flush=True)
            finally:
                p.terminate()
                p.wait(timeout=5)


if __name__ == '__main__':
    run(*(Path(p).resolve() for p in sys.argv[1:]))
