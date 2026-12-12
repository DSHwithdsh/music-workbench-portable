"""Compile and run the Foundation-only task table fixtures on Apple Silicon."""
from pathlib import Path
import platform
import subprocess
import tempfile


def main():
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        raise SystemExit('Run on an Apple Silicon Mac with Apple command line tools.')
    sources = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='mwb-native-task-') as tmp:
        work = Path(tmp)
        fixture = work / '中文 fixture'
        fixture.mkdir()
        for name, args in [('test_task_order', []), ('test_task_drag', [fixture])]:
            exe = work / name
            subprocess.run(['/usr/bin/xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64',
                            '-fobjc-arc', '-Werror', '-mmacosx-version-min=13.0',
                            sources / f'{name}.m', '-framework', 'Foundation', '-o', exe],
                           check=True, timeout=60)
            subprocess.run([exe, *args], check=True, timeout=15, cwd=work)
            print(f'{name}: passed')


if __name__ == '__main__':
    main()
