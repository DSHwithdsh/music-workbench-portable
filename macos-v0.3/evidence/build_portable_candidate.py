"""Build nested local DMG from trusted ZIP without launching any bundled executable."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import build_macos as build
from build_local_installer import inventory, sha


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT)


@contextmanager
def mounted(image, point):
    run('hdiutil', 'verify', image)
    point.mkdir()
    run('hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen', '-mountpoint', point, image)
    try:
        yield point / 'MusicWorkbench.app'
    finally:
        run('hdiutil', 'detach', point)


def check(app):
    run('codesign', '--verify', '--deep', '--strict', app)
    run('lipo', app / 'Contents/MacOS/MusicWorkbench', '-verify_arch', 'arm64')
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if info['CFBundleShortVersionString'] != build.VERSION:
        raise ValueError('Unexpected app version')
    return info


def main(archive, digest):
    if not re.fullmatch('[a-f0-9]{64}', digest) or sha(archive) != digest:
        raise ValueError('ZIP digest mismatch')
    inputs = json.loads((archive.parent / 'build-evidence.json').read_text())['sources']
    if not inputs or any(sha(BASE.parent / path) != value for path, value in inputs.items()):
        raise ValueError('Workspace differs from ZIP build')
    out = Path(tempfile.mkdtemp(prefix='portable-', dir=BASE / 'build/local-candidates'))
    print(out, flush=True)
    with tempfile.TemporaryDirectory(dir='/private/tmp', prefix='mwb-portable-') as tmp:
        work = Path(tmp).resolve()
        (work / 'build').mkdir()
        for name in ('launcher.m', 'native_update.m', 'native_update_record.h'):
            shutil.copyfile(BASE / name, work / name)
        stage = work / 'stage'
        stage.mkdir()
        run('ditto', '-x', '-k', archive, work / 'source')
        src = work / 'source/MusicWorkbench.app'
        check(src)
        expected = inventory(src)
        app = stage / src.name
        run('ditto', src, app)
        if app.resolve() != work / 'stage/MusicWorkbench.app' or inventory(app) != expected:
            raise ValueError('Unexpected staging copy')
        build.BASE = work
        try:
            build.package_portable_app(app)
        finally:
            build.BASE = BASE
        (stage / 'Applications').symlink_to('/Applications')
        docs = {'更新日志.md': build.mac_changelog(), **{n: BASE / n for n in ('Mac安装说明.txt','Mac使用说明.txt')}}
        for name, source in docs.items():
            shutil.copyfile(source, stage / name)
        disk = work / f'MusicWorkbench-{build.VERSION}-local-portable-arm64.dmg'
        run('hdiutil','create','-volname',f'MusicWorkbench v{build.VERSION}','-srcfolder',stage,'-format','UDZO',disk)
        with mounted(disk, work / 'outer') as outer:
            info = check(outer)
            if (outer.parent / 'Applications').readlink() != Path('/Applications') or any(sha(outer.parent / n) != sha(p) for n,p in docs.items()):
                raise ValueError('Distribution contents mismatch')
            runtime = outer / 'Contents/Resources/WorkbenchRuntime.dmg'
            with mounted(runtime, work / 'inner') as inner:
                check(inner)
                signing = run('codesign','--display','--verbose=4','--arch','arm64',inner)
                cdhash = re.search(r'^CDHash=([a-f0-9]{40})$', signing, re.M).group(1)
                if cdhash != info['MusicWorkbenchRuntimeCDHash'] or inventory(inner) != expected:
                    raise ValueError('Runtime differs from ZIP or launcher metadata')
        target = out / disk.name
        shutil.copyfile(disk, target)
        checksum = sha(target)
        if checksum != sha(disk):
            raise ValueError('DMG copy mismatch')
        target.with_suffix('.dmg.sha256').write_text(f'{checksum}  {target.name}\n')
        report = dict(dmg_sha256=checksum, zip_sha256=digest, runtime_cdhash=cdhash, entries=len(expected), launched=False)
        (out / 'portable-static.json').write_text(json.dumps(report, indent=2)+'\n')
        print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--sha256', required=True)
    args = parser.parse_args()
    try:
        main(args.archive, args.sha256)
    except subprocess.CalledProcessError as exc:
        print(exc.output, file=sys.stderr)
        raise
