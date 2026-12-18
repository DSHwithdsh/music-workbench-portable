"""Build a LOCAL CANDIDATE from current sources + the official, SHA-pinned 0.3.4 DMG.

Run on arm64 with a trusted CPython 3.11–3.15 with Tk, e.g.:
  python3 -IB build_local_candidate.py /path/to/MusicWorkbench-0.3.4-arm64.dmg
An isolated APFS temp tree holds Python, signed bundles and symlinks. The output
under build/local-candidates is always marked candidate. This is NOT the formal
release test suite. Nothing here launches a GUI, prepares Docker or logs in.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request

# Import only the local repository build recipe when launched with python -I.
SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(SOURCE))
import build_macos as recipe

BASELINE = 'f2f8a63fa77f2f46999726e25d21c067bcc82891d000d220b86442916628b37a'
SIGNED_DOWNLOADER = '9c5a30743b56c0ecbefe3a86b615d69b5be5dda9a85af7d6082819a748dc19b8'
WHEELS = {
    'cryptography-46.0.5-cp311-abi3-macosx_10_9_universal2.whl': '351695ada9ea9618b3500b490ad54c739860883df6c1f555e088eaf25b1bbaad',
    'pycparser-3.1-py3-none-any.whl': 'f09d358c840bd147b79e55f2bc494f18ea869dc897f5852a8f5766b74f787882',
    'altgraph-0.17.5-py2.py3-none-any.whl': 'f3a22400bce1b0c701683820ac4f3b159cd301acab067c51c653e06961600597',
    'macholib-1.16.4-py2.py3-none-any.whl': 'da1a3fa8266e30f0ce7e97c6a54eefaae8edd1e5f86f3eb8b95457cae90265ea',
    'mutagen-1.48.1-py3-none-any.whl': '4f077fe87d3fc7fba259aa63d8c026b18382ca6a42ef37c61e16f1b1b5b82fe7',
    'packaging-26.4-py3-none-any.whl': '81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2',
    'pyinstaller-6.22.3-py3-none-macosx_10_13_universal2.whl': '052f4a1cd4f81092ccb7a18fe8ebc9ecf832a5917317e39fb3775af4e959b253',
    'pyinstaller_hooks_contrib-2026.10-py3-none-any.whl': 'dfc3cde20a7ce6c92e803016e66eed4b7050467e2c5f886a3745d89b258c6d6d',
    'setuptools-84.2.1-py3-none-any.whl': 'ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2',
}


# cffi publishes separate binary wheels for each CPython ABI. Keep the
# local APFS candidate recipe checksum-pinned, including the Keychain dependency.
CFFI = {
    'cp311-cp311': '398aff33cee2767e3e781d2554c54bd0dff386bb437581e0d8011fde1a942ec1',
    'cp312-cp312': 'f81b3b8f3d4e343550fa4baa0e479bba9f2d29ce9c2e9b51d1ce1718d7442fcf',
    'cp313-cp313': '19ee6127ee34de7d83ce3d371ebc5ed91addbdcc39f9ab15ce4eb35a4e534971',
    'cp314-cp314': '661c298b4821edebead0c91edd2b00374d67ad7c5a1f7a91d4442633b79d6a72',
    'cp315-cp315': '2ae64be792b8966f2c69538199728b290e34726562896df1e5dc8ffd8d8188e8',
}


def pinned_wheels():
    tag = f'cp{sys.version_info.major}{sys.version_info.minor}'
    abi = f'{tag}-{tag}'
    if abi not in CFFI or 't' in sys.abiflags:
        raise RuntimeError('Use a standard arm64 CPython 3.11–3.15 with pinned macOS wheels')
    return {**WHEELS, f'cffi-2.1.1-{abi}-macosx_11_0_arm64.whl': CFFI[abi]}


def wheel_env(work, cache):
    cache.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, digest in pinned_wheels().items():
        p = cache / name
        if not p.exists():
            pkg, version = name.split('-')[:2]
            with urllib.request.urlopen(f'https://pypi.org/pypi/{pkg}/{version}/json', timeout=60) as r:
                matches = [f for f in json.load(r)['urls'] if f['filename'] == name and f['digests']['sha256'] == digest]
            if len(matches) != 1 or not matches[0]['url'].startswith('https://files.pythonhosted.org/'):
                raise ValueError('PyPI pin mismatch: ' + name)
            with urllib.request.urlopen(matches[0]['url'], timeout=90) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('Wheel download checksum mismatch: ' + name)
            p.write_bytes(data)
        if recipe.sha(p) != digest:
            raise ValueError('Wheel cache checksum mismatch: ' + name)
        paths.append(p)
    recipe.run([sys.executable, '-I', '-m', 'venv', work / 'venv'])
    python = work / 'venv/bin/python'
    recipe.run([python, '-I', '-m', 'pip', '--isolated', 'install', '--no-cache-dir', '--no-index', '--no-deps', *paths])
    recipe.run([python, '-I', '-m', 'pip', '--isolated', 'check'])
    return python


@contextmanager
def mounted(disk, point):
    point.mkdir(mode=0o700)
    recipe.run(['hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen', '-mountpoint', point, disk], stdin=subprocess.DEVNULL)
    try:
        app = point / 'MusicWorkbench.app'
        recipe.run(['codesign', '--verify', '--deep', '--strict', app])
        yield app
    finally:
        recipe.detach_test_image(point)


def copy_file(src, dst, ledger=None):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)  # no exFAT AppleDouble / download / Finder attributes
    if ledger is not None:
        ledger[str(src.relative_to(SOURCE.parent))] = recipe.sha(dst)


def snapshot(work):
    base = work / 'project/macos-v0.3'
    ledger = {}
    inputs = [*SOURCE.glob('native_*.m'), *SOURCE.glob('native_*.h'), SOURCE / 'launcher.m', *SOURCE.glob('src/*.py'),
              SOURCE / 'resources/service/Dockerfile', SOURCE / 'resources/service/login.sh',
              SOURCE / 'resources/tools/amdl/config.yaml', SOURCE / 'Mac安装说明.txt', SOURCE / 'Mac使用说明.txt',
              SOURCE / 'build_macos.py', SOURCE / 'build_extension.py', Path(__file__).resolve(), recipe.CHANGELOG,
              SOURCE / 'extensions/navidrome/manifest.json', *SOURCE.glob('extensions/navidrome/*.py')]
    for src in sorted(inputs):
        if not src.name.startswith('.'):
            copy_file(src, base.parent / src.relative_to(SOURCE.parent), ledger)
    return base, ledger


def tool_closure(frameworks):
    tools = {k: frameworks / 'tools/bin' / k for k in ('ffmpeg', 'MP4Box')}
    pending = list(tools.values())
    seen = set()
    # Follow only flat @rpath entries in the pinned runtime, not build-host libs.
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        if not path.resolve(strict=True).is_relative_to(frameworks):
            raise ValueError('Dependency escaped baseline tools: ' + str(path))
        seen.add(path)
        deps = subprocess.check_output(['otool', '-L', path], text=True).splitlines()[1:]
        for dep in deps:
            dep = dep.strip().split(' (compatibility version')[0]
            if dep.startswith(('/System/Library/', '/usr/lib/')):
                continue
            if not dep.startswith('@rpath/') or '/' in dep[len('@rpath/'):]:
                raise ValueError('Unexpected baseline dependency: ' + dep)
            pending.append(frameworks / dep[len('@rpath/'):])
    return tools, sorted(seen - set(tools.values()))


def verify_host_probe():
    docker = Path('/Applications/Docker.app/Contents/Resources/bin')
    helper = docker / 'docker-credential-desktop'
    if (docker / 'docker').is_file() and helper.is_file():
        recipe.run(['codesign', '--verify', '--strict', '-R=anchor apple generic and certificate leaf[subject.OU] = "9BNSXJN65R"', helper])


def diagnose(app, work, out, mode):
    verify_host_probe()
    entry = app / 'Contents/MacOS' / recipe.APP_NAME
    state = work / ('state-' + mode)
    env = dict(PATH='/usr/bin:/bin:/usr/sbin:/sbin', LC_ALL='C', HOME=str(work / 'home'),
               TMPDIR=str(work / 'tmp'), MUSIC_WORKBENCH_ROOT=str(state))
    report = out / (mode + '-doctor.json')
    recipe.run([entry, '--doctor', report], env=env, stdin=subprocess.DEVNULL, timeout=180)
    data = json.loads(report.read_text())
    if (data['status'], data['frozen'], data['machine']) != ('passed', True, 'arm64') or not entry.samefile(data['launch_executable']):
        raise RuntimeError('Unexpected doctor result: ' + mode)


def check_runtime(app):
    recipe.run(['codesign', '--verify', '--deep', '--strict', app])
    recipe.run(['lipo', app / 'Contents/MacOS/MusicWorkbench', '-verify_arch', 'arm64'])
    for name in ['_tcl_data/init.tcl', '_tk_data/tk.tcl', recipe.CHANGELOG.name]:
        if not (app / 'Contents/Resources' / name).is_file():
            raise RuntimeError('Missing runtime resource: ' + name)
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if (info['CFBundleShortVersionString'], info['MusicWorkbenchBuildChannel']) != (recipe.VERSION, 'local-candidate'):
        raise RuntimeError('Candidate version/channel mismatch')


def synthetic_audio(app, work):
    """Verify actual bundled codecs without involving any player or audio device."""
    ffmpeg = app / 'Contents/Frameworks/tools/bin/ffmpeg'
    freac = app / 'Contents/Helpers/freac.app/Contents/MacOS/freaccmd'
    wav, flac = work / 'synthetic fixture.wav', work / '候选检验.flac'
    opts = dict(stdin=subprocess.DEVNULL, cwd=work, timeout=60, capture_output=True)
    recipe.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=0.25', '-c:a', 'pcm_s16le', wav], **opts)
    recipe.run([freac, '--encoder=flac', '--threads=1', '-o', flac, '--', '-c', '6', wav], **opts)
    def pcm(path):
        return recipe.run([ffmpeg, '-nostdin', '-v', 'error', '-i', path, '-f', 's16le', 'pipe:1'], **opts).stdout
    before, after = pcm(wav), pcm(flac)
    if not before or before != after:
        raise RuntimeError('Decoded PCM mismatch')
    return dict(pcm_bytes=len(after), pcm_sha256=hashlib.sha256(after).hexdigest(), codec='FLAC')


def package_runtime_zip(app, work, out, *, static_only=False):
    # This intentionally does NOT make a disk image or exercise the portable launcher.
    # Preserve the inner bundle's symlinks in transit; extract on APFS, not exFAT.
    qualifier = '-static-only' if static_only else ''
    archive = out / f'MusicWorkbench-{recipe.VERSION}-local-candidate-inner-runtime{qualifier}-arm64.zip'
    recipe.run(['ditto', '-c', '-k', '--norsrc', '--keepParent', app, archive])
    restored = work / 'APFS 解压 验证'
    recipe.run(['ditto', '-x', '-k', archive, restored])
    installed = restored / app.name
    check_runtime(installed)
    if static_only:
        # Inspect the extracted bytes, never execute a Mach-O from the archive.
        frameworks = installed / 'Contents/Frameworks'
        tools, libs = tool_closure(frameworks)
        verify = [*tools.values(), *libs, frameworks / 'tools/amdl/downloader',
                  frameworks / 'native/libWorkbenchGlass.dylib',
                  installed / 'Contents/Helpers/freac.app/Contents/MacOS/freaccmd',
                  installed / 'Contents/Helpers/freac.app/Contents/Resources/codecs/fdk-aac.dylib']
        for path in verify:
            recipe.run(['lipo', path, '-verify_arch', 'arm64'])
        return archive, {'media_dependency_dylibs': [p.name for p in libs],
                         'arm64_members_checked': [str(p.relative_to(installed)) for p in verify],
                         'frozen_and_extracted_strict_deep_signature': 'passed'}
    diagnose(installed, work, out, 'extracted')
    proof = synthetic_audio(installed, work)
    return archive, proof


def build(work, out, cache, disk, baseline_hash, runtime_only, static_only=False):
    # A pinned, trusted host interpreter + isolated pinned wheels, not .venv or Homebrew tools.
    for key in list(os.environ):
        if key.startswith(('DYLD_', 'PYTHON', 'MUSIC_WORKBENCH_', 'PIP_')):
            del os.environ[key]
    for folder in ['tmp', 'home', 'pyi-cache', 'clang-cache']:
        (work / folder).mkdir()
    os.environ.update(PATH='/usr/bin:/bin:/usr/sbin:/sbin', HOME=str(work / 'home'), TMPDIR=str(work / 'tmp'),
                      PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1', PIP_CONFIG_FILE='/dev/null',
                      PYINSTALLER_CONFIG_DIR=str(work / 'pyi-cache'), CLANG_MODULE_CACHE_PATH=str(work / 'clang-cache'))
    device = subprocess.check_output(['df', '-P', work], text=True).splitlines()[-1].split()[0]
    fs = plistlib.loads(subprocess.check_output(['diskutil', 'info', '-plist', device]))['FilesystemType']
    if fs != 'apfs':
        raise RuntimeError('Require private APFS staging; got ' + fs)
    python = wheel_env(work, cache)
    base, sources = snapshot(work)
    recipe.BASE, recipe.RES, recipe.CHANGELOG = base, base / 'resources', base.parent / recipe.CHANGELOG.name
    (base / 'build').mkdir()
    recipe.run([python, '-IB', base / 'build_extension.py', '--output', out])
    manifest = dict(channel='local-candidate', baseline={'release': 'v0.3.4', 'sha256': baseline_hash}, wheels=pinned_wheels(),
                    sources=sources, staging_fs=fs, host=platform.platform(), python=sys.version,
                    python_sha256=recipe.sha(sys.executable), inputs={}, deferred=['full self-test (Tk)', 'GUI smoke', 'storage matrix', 'real account/service'])
    def save():
        (out / 'build-evidence.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    save()
    with mounted(disk, work / 'baseline') as outer, mounted(outer / 'Contents/Resources/WorkbenchRuntime.dmg', work / 'baseline-inner') as inner:
        f = inner / 'Contents/Frameworks'
        tools, libs = tool_closure(f)
        downloader = f / 'tools/amdl/downloader'
        if recipe.sha(downloader) != SIGNED_DOWNLOADER:
            raise ValueError('Signed baseline downloader mismatch')
        for path in [downloader, *tools.values(), *libs]:
            manifest['inputs'][str(path.relative_to(f))] = recipe.sha(path)
        signed = recipe.RES / 'tools/amdl/downloader'
        copy_file(downloader, signed)
        signed.chmod(0o755)
        for name in ('licenses', 'service'):
            for path in (inner / 'Contents/Resources' / name).iterdir():
                if name == 'service' and path.name != 'Wrapper.arm64.latest.zip':
                    continue  # service text inputs are the current checkout snapshot
                target = (base / 'licenses' if name == 'licenses' else recipe.RES / name) / path.name
                copy_file(path, target)
                manifest['inputs'][f'{name}/{path.name}'] = recipe.sha(target)
        freac = inner / 'Contents/Helpers/freac.app'
        for name in ('MacOS/freaccmd', 'Resources/codecs/fdk-aac.dylib'):
            manifest['inputs']['freac/' + name] = recipe.sha(freac / 'Contents' / name)
        save()
        glass = recipe.build_glass_bridge()
        extra = []
        for lib in libs:
            extra += ['--add-binary', str(lib) + ':.']
        app = recipe.freeze_app(glass, freac, tools, python=python, extra_args=extra, candidate=True)
    check_runtime(app)
    if static_only:
        # A distinct, terminating branch BEFORE every runtime probe, codec command
        # and disk-image creation. Never import any previous candidate report.
        archive, checks = package_runtime_zip(app, work, out, static_only=True)
        for rel, expected in sources.items():
            if recipe.sha(SOURCE.parent / rel) != expected or recipe.sha(base.parent / rel) != expected:
                raise RuntimeError('Source changed since static-only snapshot: ' + rel)
        digest = recipe.sha(archive)
        archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
        manifest['deferred'] += ['app launch', 'doctor (frozen/extracted)', 'media tool execution and PCM comparison',
                                 'outer launcher', 'runtime image creation', 'installed DMG/mounted doctor']
        manifest.update(validation_mode='static-only', runtime_validation='not run on this candidate',
                        candidate=archive.name, sha256=digest, bytes=archive.stat().st_size,
                        static_checks=checks, source_hashes_verified=len(sources), status='passed static checks only')
        save()
        print(archive, digest)
        return
    diagnose(app, work, out, 'frozen-inner')
    if runtime_only:
        archive, proof = package_runtime_zip(app, work, out)
        digest = recipe.sha(archive)
        archive.with_suffix('.zip.sha256').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
        manifest['deferred'] += ['outer launcher', 'runtime image creation', 'installed DMG/mounted doctor']
        manifest.update(candidate=archive.name, sha256=digest, bytes=archive.stat().st_size, synthetic_audio=proof,
                        status='inner runtime ZIP only: signed, APFS-extracted, doctor and PCM verified')
        save()
        print(archive, digest)
        return
    recipe.package_portable_app(app)
    diagnose(app, work, out, 'frozen-outer')
    stage = work / 'distribution'
    stage.mkdir()
    recipe.run(['ditto', app, stage / app.name])
    (stage / 'Applications').symlink_to('/Applications', target_is_directory=True)
    for name in ('Mac安装说明.txt', 'Mac使用说明.txt'):
        copy_file(base / name, stage / name)
    copy_file(recipe.mac_changelog(), stage / '更新日志.md')
    (stage / '本地候选.txt').write_text('本地候选包，仅供测试。\n')
    dmg = work / f'MusicWorkbench-{recipe.VERSION}-local-candidate-arm64.dmg'
    recipe.run(['hdiutil', 'create', '-fs', 'HFS+', '-volname', f'MusicWorkbench {recipe.VERSION} Candidate', '-srcfolder', stage, '-format', 'UDZO', dmg])
    # Verify the actual file delivered on the user's volume, not just the staging copy.
    final = out / dmg.name
    copy_file(dmg, final)
    digest = recipe.sha(final)
    if digest != recipe.sha(dmg):
        raise RuntimeError('Candidate copy mismatch')
    with mounted(final, work / 'candidate') as installed:
        info = plistlib.loads((installed / 'Contents/Info.plist').read_bytes())
        if (info['CFBundleShortVersionString'], info['MusicWorkbenchBuildChannel']) != (recipe.VERSION, 'local-candidate'):
            raise RuntimeError('Candidate version/channel mismatch')
        if (installed.parent / '更新日志.md').read_bytes() != recipe.mac_changelog().read_bytes():
            raise RuntimeError('Candidate changelog mismatch')
        recipe.run(['lipo', installed / 'Contents/MacOS/MusicWorkbench', '-verify_arch', 'arm64'])
        with mounted(installed / 'Contents/Resources/WorkbenchRuntime.dmg', work / 'candidate-inner') as runtime:
            for name in ['_tcl_data/init.tcl', '_tk_data/tk.tcl', recipe.CHANGELOG.name]:
                if not (runtime / 'Contents/Resources' / name).is_file():
                    raise RuntimeError('Missing runtime resource: ' + name)
        diagnose(installed, work, out, 'mounted')
    final.with_suffix('.dmg.sha256').write_text(f'{digest}  {final.name}\n', encoding='ascii')
    manifest.update(candidate=final.name, sha256=digest, bytes=final.stat().st_size, status='passed noninteractive only')
    save()
    print(final, digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--runtime-zip', action='store_true', help='test the signed inner app on APFS including doctor and media probes')
    modes.add_argument('--static-only', action='store_true', help='inner ZIP, static checks only: no app, doctor, media probe or image creation')
    args = parser.parse_args()
    if sys.platform != 'darwin' or platform.machine() != 'arm64' or sys.version_info < (3, 11):
        raise SystemExit('Use native macOS arm64 with trusted CPython 3.11–3.15')
    disk = args.baseline.resolve(strict=True)
    digest = recipe.sha(disk)
    if digest != BASELINE:
        raise SystemExit('Not the official v0.3.4 baseline DMG: ' + digest)
    root = SOURCE / 'build/local-candidates'
    root.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(dir=root, prefix='candidate-'))
    print('Evidence directory:', out, flush=True)
    with tempfile.TemporaryDirectory(prefix='mwb-candidate-', dir='/private/tmp') as temp:
        build(Path(temp), out, root / 'wheels', disk, digest, args.runtime_zip, args.static_only)


if __name__ == '__main__':
    main()
