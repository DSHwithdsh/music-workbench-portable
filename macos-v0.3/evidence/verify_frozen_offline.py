"""Verify a trusted local runtime ZIP without opening the app's GUI."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def verify(archive, expected):
    with archive.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != expected:
        raise ValueError('ZIP SHA-256 mismatch; nothing extracted or executed')
    with tempfile.TemporaryDirectory(prefix='mwb-offline-', dir='/private/tmp') as tmp:
        root = Path(tmp).resolve()
        dest, state, report = root / 'APFS 中文 路径', root / 'state', root / 'report.json'
        subprocess.run(['/usr/bin/ditto', '-x', '-k', archive, dest], check=True, timeout=120)
        app = dest / 'MusicWorkbench.app'
        exe = app / 'Contents/MacOS/MusicWorkbench'
        subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', app], check=True, timeout=60)
        subprocess.run(['/usr/bin/lipo', exe, '-verify_arch', 'arm64'], check=True, timeout=30)
        return dict(run_offline(exe, root, state, report), zip_sha256=digest)


def run_offline(exe, root, state, report):
    timeout = 120
    try:
        process = subprocess.run([exe, '--offline-self-test', report], cwd=root, timeout=timeout,
                                 capture_output=True, text=True, errors='replace',
                                 env={'HOME': str(root), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin',
                                      'MUSIC_WORKBENCH_ROOT': str(state)})
    except subprocess.TimeoutExpired as error:
        # TimeoutExpired carries raw bytes even when subprocess is in text mode.
        def decode(data):
            return data.decode('utf-8', errors='replace') if isinstance(data, bytes) else (data or '')

        return dict(success=False, exit_code=None, timeout_seconds=timeout,
                    downloader_initialized=(state / 'tools').exists(),
                    stdout=decode(error.stdout), stderr=decode(error.stderr))
    try:
        result = json.loads(report.read_text(encoding='utf-8'))
        if not isinstance(result, dict):
            raise ValueError('Expected an object')
    except (ValueError, OSError) as error:
        result = {'report_error': str(error)}
    initialized = (state / 'tools').exists()
    count = result.get('tests')
    passed = (process.returncode == 0 and result.get('offline') is True and result.get('success') is True
              and result.get('machine') == 'arm64' and type(count) is int and count > 0 and not initialized)
    result.update(success=passed, exit_code=process.returncode, downloader_initialized=initialized)
    if not passed:
        result.update(stdout=process.stdout, stderr=process.stderr)
    return result


def check_coverage(result, expected_tests, require_no_skips):
    problems = []
    if expected_tests is not None and result.get('tests') != expected_tests:
        problems.append(f"Expected {expected_tests} tests, got {result.get('tests')!r}")
    if require_no_skips and (result.get('skipped') != [] or result.get('expected_failures') != []):
        problems.append('Report must explicitly show zero skipped tests and zero expected failures')
    if problems:
        result.update(success=False, coverage_errors=problems)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip', type=Path)
    parser.add_argument('--sha256', required=True, help='Expected digest from trusted build evidence')
    parser.add_argument('--report', type=Path, required=True, help='New output file (will not overwrite)')
    parser.add_argument('--expect-tests', type=int, help='Require this exact test count')
    parser.add_argument('--require-no-skips', action='store_true', help='Require explicit zero skips and expected failures')
    args = parser.parse_args()
    if args.expect_tests is not None and args.expect_tests <= 0:
        parser.error('--expect-tests must be positive')
    if args.report.exists():
        parser.error('Report already exists')
    result = verify(args.zip.resolve(strict=True), args.sha256)
    check_coverage(result, args.expect_tests, args.require_no_skips)
    with args.report.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    if not result['success']:
        parser.exit(1, f'Frozen offline self-test failed; details saved to {args.report}\n')
    print(f"{result['tests']} frozen offline tests passed")


if __name__ == '__main__':
    main()
