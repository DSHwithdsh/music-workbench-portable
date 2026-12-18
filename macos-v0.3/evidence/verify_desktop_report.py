"""Check an existing GUI smoke evidence directory without opening any windows."""
import argparse
import hashlib
import json
from pathlib import Path
import re

PAGES = {'discover', 'library', 'tags', 'queue', 'convert', 'extensions', 'settings'}
STRIP_PAGES = {'tags', 'library', 'extensions', 'settings'}


def validate(directory, digest, *, fallback=False):
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    require(re.fullmatch(r'[0-9a-f]{64}', digest), 'Expected a trusted ZIP SHA-256')
    require((directory / 'zip-sha256.txt').read_text().strip() == digest, 'ZIP digest does not match')
    require((directory / 'gui-smoke.exit-code.txt').read_text().strip() == '0', 'GUI smoke exit status was not zero')
    version_text = (directory / 'macos-version.txt').read_text(encoding='utf-8')
    versions = re.findall(r'^ProductVersion:[ \t]+([0-9]+(?:\.[0-9]+){1,2})[ \t]*$', version_text, re.M)
    require(len(versions) == 1, 'Expected one macOS ProductVersion in sw_vers output')
    major = int(versions[0].split('.')[0])
    require((major < 26) == fallback, f'macOS {versions[0]} does not match the requested material mode')
    report = json.loads((directory / 'gui-smoke.json').read_text(encoding='utf-8'))
    require(report['callback_errors'] == [], 'GUI smoke reported callback errors')
    require(set(report['pages']) == PAGES, 'Expected all seven pages')
    require(report['download_environment_dialog'] == 'passed', 'Missing download dialog evidence')
    quit_result = report['normal_quit']
    require(quit_result['route'] == 'WM_DELETE_WINDOW' and quit_result['window_destroyed'] is True,
            'Missing normal window close evidence')
    native = report['native_glass']
    require(native['service_operations'] == 0, 'Unexpected service operations')
    strip = native['compact_task_strip']
    size = strip['window_points']
    require(isinstance(size, list) and len(size) == 2 and all(type(n) is int and n > 0 for n in size),
            'Invalid compact window size')
    progress = strip['determinate']
    require(progress['maximum'] == 8 and progress['value'] == 3 and progress['stop_disabled'] is True,
            'Missing determinate progress evidence')
    for page in sorted(STRIP_PAGES):
        width = strip[page]['strip_width']
        require(type(width) is int and 0 < width <= size[0], f'Invalid task strip width on {page}')
        for label in ('stop', 'view', 'progress'):
            bounds = strip[page]['controls'][label]
            require(isinstance(bounds, list) and len(bounds) == 2 and all(type(n) is int for n in bounds),
                    f'Invalid {page}/{label} bounds')
            x, length = bounds
            require(x >= 0 and length > 0 and x + length <= width, f'{page}/{label} outside the task strip')
    if fallback:
        require(native['status'] == 'fallback' and native['material'] != 'NSGlassEffectView',
                'Expected a fallback-material run')
    else:
        require(native['status'] == 'passed' and native['material'] == 'NSGlassEffectView', 'Expected a Liquid Glass run')
        require(native['task_tables']['downloads']['progress_sort_delegate'] is True, 'Missing native progress sorting evidence')
        seen = set()
        for mode in ('light', 'dark'):
            frame = native['task_screenshots'][mode]
            name = frame['file']
            require(isinstance(name, str) and Path(name).name == name and name.endswith('.png') and name not in seen,
                    f'Invalid or duplicate {mode} task screenshot filename')
            image = directory / name
            require(not image.is_symlink() and image.is_file(), f'Missing {mode} task screenshot: {name}')
            with image.open('rb') as stream:
                require(stream.read(8) == b'\x89PNG\r\n\x1a\n', f'Invalid PNG header: {name}')
                stream.seek(0)
                require(hashlib.file_digest(stream, 'sha256').hexdigest() == frame['sha256'],
                        f'Task screenshot SHA-256 mismatch: {name}')
            seen.add(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence_directory', type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--fallback', action='store_true', help='Check a reported older-system fallback run instead of Liquid Glass')
    args = parser.parse_args()
    try:
        validate(args.evidence_directory, args.sha256, fallback=args.fallback)
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        parser.exit(1, f'Desktop smoke evidence incomplete or failed: {error}\n')
    print('Desktop smoke report checks passed; manual and visual checks are separate.')


if __name__ == '__main__':
    main()
