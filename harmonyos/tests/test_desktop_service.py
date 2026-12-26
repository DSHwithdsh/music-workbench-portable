"""Offline smoke test for an unpacked development kit, in a disposable ARM64 Linux guest."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import queue
import re
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time


def check_text(kit, start, env, readonly):
    files = set(kit.iterdir())
    if readonly:
        kit.chmod(0o555)
    try:
        proc = subprocess.Popen(start + ([] if readonly else ['--text']), cwd=kit, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        lines = queue.Queue()

        def drain():
            for line in proc.stdout:
                lines.put(line.strip())
            lines.put(None)

        threading.Thread(target=drain, daemon=True).start()
        try:
            raw = digest = None
            while True:
                line = lines.get(timeout=10)
                assert line is not None and not line.startswith('公开连接文件 ')
                if line.startswith('MWB2.'):
                    raw = base64.b64decode(line[5:], validate=True)
                if line.startswith('公开文件指纹 '):
                    digest = line.split()[-1]
                if line.startswith('一次性配对码 '):
                    break
            assert raw and digest == hashlib.sha256(raw).hexdigest()[:20]
            pub = json.loads(raw)
            assert set(pub) == {'protocol', 'host', 'ca', 'pin'} and pub['host'] == '127.0.0.1'
            assert proc.poll() is None and files == set(kit.iterdir())
            proc.send_signal(signal.SIGTERM)
            assert proc.wait(timeout=6) == 130 and not list(kit.parent.glob('mwb-amdl.*'))
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=5)
    finally:
        if readonly:
            kit.chmod(0o700)


def smoke(source, origin=None, alac=None):
    assert os.geteuid() != 0 and platform.system() == 'Linux' and platform.machine() == 'aarch64'
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        kit = root / '工作台 #1 & 100%'
        for name in ('service/start.sh', 'service/mwb-amdl-linux-arm64', 'SHA256SUMS', 'sample/rondo.flac'):
            (kit / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(source / name, kit / name)
        env = dict(os.environ, HOME=str(root))
        start = ['/bin/bash', 'service/start.sh']

        def check(args, expected=True, stdin=b''):
            child = subprocess.run(start + ['--check'] + args, cwd=kit, env=env, capture_output=True,
                                   input=stdin, timeout=15)
            assert (child.returncode == 0) == expected, child.stderr.decode()[:250]
            assert not list(root.glob('mwb-amdl.*')) and not list(kit.glob('MWB-Link-*'))

        check([])
        check(['--host', '0.0.0.0'], False)
        check(['--share', 'missing'], False)
        check(['--share', 'sample', '--artifacts', 'missing'], False)
        check(['--share', './sample'])
        check(['--catalog-url', 'http://example.invalid/manifest.json'], False)
        check(['--online'], False)
        check(['--online'], False, b'https://example.invalid/test?query\n')
        check(['--online'], False, b'https://me@example.invalid/manifest.json\n')
        check(['--share', './sample', '--report', 'missing'], False)
        with (kit / 'sample/rondo.flac').open('ab') as out:
            out.write(b'!')
        check([], False)
        shutil.copyfile(source / 'sample/rondo.flac', kit / 'sample/rondo.flac')
        print('PASS offline preflight, user folder, source and checksum errors', flush=True)
        check_text(kit, start, env, True)
        check_text(kit, start, env, False)
        print('PASS read-only kit, explicit text mode, public fingerprint and shutdown by signal', flush=True)
        delivery(start, kit, env, kit / 'sample/rondo.flac')
        if origin:
            online_test(origin, alac, start, kit, env)


def online_test(origin, alac, start, kit, env):
    # Only the local synthetic fixture is used. Nothing is sent to an external music service.
    files = kit.parent / 'https'
    with alac.open('rb') as src, (kit.parent / 'requests.txt').open('w+') as log:
        server = subprocess.Popen([str(origin), str(files), '--full-track'], stdin=src, stdout=log)
        try:
            for _ in range(100):
                if (files / 'ready').exists():
                    break
                assert server.poll() is None
                time.sleep(.1)
            url = (files / 'address').read_text().strip() + 'catalog.json'
            assert re.fullmatch(r'https://127[.]0[.]0[.]1:[0-9]+/music/catalog[.]json', url)
            env = dict(env, SSL_CERT_FILE=str(files / 'test.pem'))
            denied = subprocess.run(start + ['--check', '--online'], cwd=kit, env=env, input=url + chr(10),
                                    capture_output=True, text=True, timeout=15)
            assert denied.returncode != 0 and '授权' in denied.stderr + denied.stdout
            delivery(start + ['--catalog-url', url, '--origin-token-file', str(files / 'access')],
                     kit, env, alac, network=True)
            log.seek(0)
            events = log.read().splitlines()
            assert events.count('FIXTURE no delivery without file service access') == 1
            assert events.count('FIXTURE served synthetic catalog') == 1
            assert events.count('FIXTURE full starts 1') == 1
            assert events.count('FIXTURE one 503 at 4194304') == events.count('FIXTURE resumed at 4194304') == 1
            size = alac.stat().st_size
            expected = [f'FIXTURE range bytes={i}-{min(i+262144, size)-1}' for i in range(0, size, 262144)]
            assert expected == [e for e in events if e.startswith('FIXTURE range ')]
            print('PASS private HTTPS catalog, one interruption and', len(expected), 'complete ranges', flush=True)
            output = kit.parent / '新建 #1 & 100%'
            song = 'https://music.apple.com/cn/album/9200000000000000312?i=9000000000000000312'
            args = start + ['--fetch-to', str(output), '--catalog-url', url,
                            '--origin-token-file', str(files / 'access'), '--apple-link', song]
            # An earlier SIGKILL deliberately leaves its expired public file.
            # One-shot mode must leave the entire existing set untouched.
            def links():
                return {p.name: p.read_bytes() for p in kit.glob('MWB-Link-*')}
            before = links()
            proc = subprocess.run(args, cwd=kit, env=env, capture_output=True, timeout=40)
            assert proc.returncode == 0, proc.stderr.decode()[-160:]
            assert links() == before and not list(kit.parent.glob('mwb-amdl.*'))
            manifest = output / 'catalog.json'
            row, = json.loads(manifest.read_bytes())['items']
            assert (output / row['path']).read_bytes() == alac.read_bytes()
            assert row['durationMs'] == 192000 and row['adamId'] == '9000000000000000312'
            assert subprocess.run(args, cwd=kit, env=env, capture_output=True, timeout=10).returncode != 0
            assert links() == before and not list(kit.parent.glob('mwb-amdl.*'))
            delivery(start + ['--share', str(output), '--catalog', str(manifest)], kit, env, alac)
            print('PASS fetch-to launcher, protected existing output and offline re-delivery', flush=True)
        finally:
            server.terminate()
            server.wait(timeout=5)


def delivery(start, kit, env, source_track, network=False):
    root = kit.parent
    proc = subprocess.Popen(start, cwd=kit, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, start_new_session=True)
    lines = queue.Queue()

    def read_output():
        for line in proc.stdout:
            lines.put(line.strip())
        lines.put(None)

    threading.Thread(target=read_output, daemon=True).start()

    def wait_link():
        name = digest = None
        while True:
            line = lines.get(timeout=12)
            assert line is not None, 'launcher stopped before pairing'
            if line.startswith('公开连接文件 '):
                name = Path(line.split(' ', 1)[1])
            if line.startswith('公开文件指纹 '):
                digest = line.split(' ')[-1]
            pin = re.fullmatch(r'一次性配对码 \(120 s\) (\d{6})', line)
            if pin:
                assert name.parent == kit and hashlib.sha256(name.read_bytes()).hexdigest()[:20] == digest
                obj = json.loads(name.read_bytes())
                assert obj['host'] == '127.0.0.1' and set(obj) == {'protocol', 'host', 'ca', 'pin'}
                return name, obj, pin[1]

    def interrupt_worker():
        # Kill only the disposable child launched by this test, never a process found by name.
        children = Path(f'/proc/{proc.pid}/task/{proc.pid}/children').read_text().split()
        worker, = [int(pid) for pid in children if Path(f'/proc/{pid}/exe').resolve().name == 'engine']
        exe = Path(f'/proc/{worker}/exe').resolve()
        assert exe.parent.parent == root and exe.parent.name.startswith('mwb-amdl.')
        os.kill(worker, signal.SIGKILL)

    try:
        name, info, code = wait_link()
        if not network:
            first = info
            interrupt_worker()
            name, info, code = wait_link()
            assert info['pin'] != first['pin'] and info['ca'] != first['ca']
            print('PASS worker crash recovery and new identity', flush=True)
        ctx = ssl.create_default_context(cadata=info['ca'])
        conn = http.client.HTTPSConnection(info['host'], 17890, timeout=5, context=ctx)
        owner = {}

        def request(action, data=None, headers=None, status=200, post=True):
            fields = dict(owner)
            if data is not None:
                fields['Content-Type'] = 'application/json'
            fields.update(headers or {})
            conn.request('POST' if post else 'GET', '/api/v1/' + action,
                         json.dumps(data) if data is not None else None, fields)
            reply = conn.getresponse()
            body = reply.read()
            assert reply.status == status, (action, reply.status)
            return body if status == 206 else json.loads(body)

        assert request('health', post=False)['desktop_session'] is True
        owner['Authorization'] = 'Bearer ' + request('pair', {'pairing_code': code})['token']
        caps = request('capabilities', post=False)
        assert not caps['subscription_export'] and caps['assets'] == 1
        song, = request('search', {})['items']
        assert song['title'] == '落日回旋'
        job = request('tasks', {'asset_id': song['asset_id']}, {'Idempotency-Key': 'disposable-test-01'}, 201)
        path = 'tasks/' + job['task_id'] + '/'
        for _ in range(50):
            if job['state'] != 'preparing':
                break
            time.sleep(.05)
            job = request(path + 'progress', post=False)
        assert job['state'] == 'ready'
        size = job['size_bytes']
        digest = hashlib.sha256()
        for start_at in range(0, size, 262144):
            last = min(start_at + 262144, size) - 1
            parts = {'Range': f'bytes={start_at}-{last}', 'If-Match': '"' + job['sha256'] + '"'}
            if network and start_at == 4194304:
                request(path + 'artifacts', headers=parts, status=502, post=False)
                progress = request(path + 'progress', post=False)
                assert progress['state'] == 'failed' and progress['sent'] == start_at
                request(path + 'retry')
            block = request(path + 'artifacts', headers=parts, status=206, post=False)
            assert len(block) == last - start_at + 1
            digest.update(block)
        assert digest.hexdigest() == hashlib.sha256(source_track.read_bytes()).hexdigest()
        ack = request(path + 'verify', {'received_bytes': size, 'verified_sha256': digest.hexdigest()})
        assert ack['state'] == 'completed'
        assert request('disconnect')['closed']
        conn.close()
        assert proc.wait(timeout=5) == 0 and not name.exists() and not list(root.glob('mwb-amdl.*'))
        print('PASS paired, verified all', size, 'bytes and stopped on disconnect', flush=True)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=5)


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) not in (2, 4):
        sys.exit('python3 -B test_desktop_service.py EXTRACTED_KIT [SYNTHETIC_HTTPS_FIXTURE SYNTHETIC_ALAC]')
    smoke(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:]))
