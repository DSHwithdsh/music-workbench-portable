"""Interrupt only a child process and files in our own temporary fixture tree."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from test_core import tone


def stop_during_copy(child, directory, direct):
    end = time.monotonic() + 20
    while time.monotonic() < end:
        if child.poll() is not None:
            break
        try:
            names = [p for p in os.listdir(directory) if
                     (p == '成品.wav' if direct else p.startswith('.mwb-') and p.endswith('.partial'))]
        except FileNotFoundError:
            continue
        if names:
            child.send_signal(signal.SIGSTOP)
            _, status = os.waitpid(child.pid, os.WUNTRACED)
            if os.WIFSTOPPED(status):
                partial = directory / names[0]
                assert partial.is_file() and (directory / '成品.wav').exists() == direct
                return partial
            child.returncode = os.waitstatus_to_exitcode(status)
            break
    raise RuntimeError('failed to observe pending output, status ' + str(child.poll()))


def simulate(binary, source, directory, kind, direct=False):
    directory.mkdir()
    album = directory / '合成' / '专辑'
    args = [binary, 'archive', source, directory, '成品', '合成', '专辑']
    env = os.environ.copy()
    env.pop('MWB_TEST_DIRECT', None)
    if direct:
        env['MWB_TEST_DIRECT'] = '1'
    with subprocess.Popen(args, env=env, stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            partial = stop_during_copy(child, album, direct)
            result = album / '成品.wav'
            if kind == 'kill':
                child.kill()
                child.wait(timeout=5)
                assert not result.exists() and partial.is_file()
                return
            if kind == 'volume':
                moved = directory.with_name(directory.name + '-已移走')
                directory.rename(moved)
                directory.mkdir()
                (directory / '其他介质').write_text('保留')
            elif kind == 'subfolder':
                album.rename(album.with_name('旧专辑'))
                album.mkdir()
            elif kind == 'source' or kind == 'no-cleanup':
                if kind == 'no-cleanup':
                    album.chmod(0o555)
                previous = source.with_suffix('.original')
                source.rename(previous)
                source.write_bytes(b'replacement')
            elif kind == 'occupied':
                result.write_bytes(b'other writer')
            elif kind == 'swapped':
                partial.unlink()
                partial.write_bytes(b'untouched')
            child.send_signal(signal.SIGCONT)
            out, error = child.communicate(timeout=20)
            assert child.returncode and not out, (kind, out, error)
            if kind == 'volume':
                assert '输出目录已变化' in error and not list(moved.rglob('*.wav'))
                assert not list(moved.rglob('*.partial'))
                assert [p.name for p in directory.iterdir()] == ['其他介质']
            elif kind == 'subfolder':
                assert '归档目录已变化' in error and not list(directory.rglob('*.wav'))
            elif kind == 'source' or kind == 'no-cleanup':
                assert source.read_bytes() == b'replacement'
                if kind == 'no-cleanup':
                    album.chmod(0o755)
                    assert '无法自动清理' in error and result.exists()
                else:
                    assert '移走或替换' in error and not result.exists()
                source.unlink()
                previous.rename(source)
            elif kind == 'occupied':
                assert '目标已存在' in error and result.read_bytes() == b'other writer'
            else:
                assert '临时文件' in error and partial.read_bytes() == b'untouched' and result.exists() == direct
            if kind != 'swapped':
                assert not list(directory.rglob('*.partial'))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def run(binary, base):
    source = base / '合成 # % &.wav'
    tone(source, seconds=60, rate=96000, channels=2, width=3)
    # Exercise the capacity check without ever filling the volume.
    subprocess.run([binary, 'check-space', base, '1'], check=True)
    full = subprocess.run([binary, 'check-space', base, str(2**64 - 1)], capture_output=True, text=True)
    assert full.returncode == 1 and '暂存空间不足' in full.stderr
    for kind in ('kill', 'volume', 'subfolder', 'occupied', 'swapped', 'source'):
        simulate(binary, source, base / kind, kind)
    for kind in ('volume', 'subfolder', 'swapped', 'source'):
        simulate(binary, source, base / ('direct-' + kind), kind, True)
    if os.geteuid() != 0:
        simulate(binary, source, base / 'direct-no-cleanup', 'no-cleanup', True)
    short = base / '短音.wav'
    tone(short)
    output = base / '并发'
    output.mkdir()
    sentinel = output / '同名.flac'
    sentinel.write_bytes(b'preserve')
    def convert(index):
        env = os.environ.copy()
        if index % 2:
            env['MWB_TEST_DIRECT'] = '1'
        return subprocess.check_output([binary, 'flac', short, output, '同名'], text=True, env=env).strip()
    with ThreadPoolExecutor(max_workers=4) as pool:
        names = set(pool.map(convert, range(12)))
    assert names == {f'同名 ({i}).flac' for i in range(2, 14)}
    assert sentinel.read_bytes() == b'preserve'
    assert not list(output.glob('.mwb-*'))
    print('Storage: insufficient cache, kill, root/album/source replacement, racing destination and staging replacement, 12 concurrent exclusive copies (direct and renamed) passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        run(Path(sys.argv[1]).resolve(), Path(folder))
