"""Wrap a verified local runtime ZIP in an unsigned, static-only test PKG."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import tempfile
from xml.etree import ElementTree


def run(*args):
    return subprocess.check_output(args, text=True)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory(root):
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError(f'Expected a real application directory: {root}')
    root = root.resolve(strict=True)
    items = {}
    for path in root.rglob('*'):
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            if not path.resolve(strict=True).is_relative_to(root):
                raise ValueError(f'Link escapes bundle: {path}')
            entry = ('link', str(path.readlink()))
        elif stat.S_ISDIR(mode):
            entry = ('dir',)
        elif stat.S_ISREG(mode):
            entry = ('file', sha(path), bool(mode & stat.S_IXUSR))
        else:
            raise ValueError(f'Unexpected payload item: {path}')
        items[path.relative_to(root)] = entry
    return items


def verify_payload(package, expanded, name, version, source):
    entries = run('/usr/bin/xar', '-tf', package).splitlines()
    if sorted(entries) != ['Bom', 'PackageInfo', 'Payload']:
        raise ValueError(f'Unexpected installer members: {entries}')
    run('/usr/sbin/pkgutil', '--expand-full', package, expanded)
    xml = ElementTree.parse(expanded / 'PackageInfo').getroot()
    fields = {'identifier': 'local.musicworkbench.candidate', 'version': version,
              'install-location': '/Applications', 'relocatable': 'false', 'postinstall-action': 'none'}
    if (xml.tag != 'pkg-info' or any(xml.get(k) != v for k, v in fields.items())
            or xml.find('.//scripts') is not None or xml.findall('.//relocate/bundle')):
        raise ValueError('Package metadata disagrees with intended fixed, scriptless install')
    payload = expanded / 'Payload'
    if {x.name for x in payload.iterdir()} != {name} or inventory(payload / name) != source:
        raise ValueError('Payload differs from the input application')
    run('/usr/bin/codesign', '--verify', '--deep', '--strict', payload / name)
    run('/usr/bin/lipo', payload / name / 'Contents/MacOS/MusicWorkbench', '-verify_arch', 'arm64')


def build(archive, digest, output):
    if not re.fullmatch(r'[0-9a-f]{64}', digest) or sha(archive) != digest:
        raise ValueError('ZIP SHA-256 does not match the supplied trusted digest')
    with tempfile.TemporaryDirectory(prefix='mwb-local-installer-', dir='/private/tmp') as tmp:
        work = Path(tmp).resolve()
        run('/usr/bin/ditto', '-x', '-k', archive, work / 'unpacked')
        app = work / 'unpacked/MusicWorkbench.app'
        run('/usr/bin/codesign', '--verify', '--deep', '--strict', app)
        metadata = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
        version = metadata['CFBundleShortVersionString']
        if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
            raise ValueError('Unexpected version in runtime bundle')
        name = f'MusicWorkbench {version} Candidate.app'
        source = inventory(app)
        root = work / 'root'
        root.mkdir()
        run('/usr/bin/ditto', app, root / name)
        components = work / 'components.plist'
        run('/usr/bin/pkgbuild', '--analyze', '--root', root, components)
        rules = plistlib.loads(components.read_bytes())
        if len(rules) != 1 or rules[0].get('RootRelativeBundlePath') != name:
            raise ValueError('Unexpected top-level package component')
        rules[0]['BundleIsRelocatable'] = False  # pkgbuild may omit the default key.
        components.write_bytes(plistlib.dumps(rules))
        package = work / f'MusicWorkbench-{version}-local-candidate-arm64-unsigned.pkg'
        identifier = 'local.musicworkbench.candidate'
        run('/usr/bin/pkgbuild', '--root', root, '--component-plist', components,
            '--install-location', '/Applications', '--identifier', identifier, '--version', version, package)
        verify_payload(package, work / 'expanded', name, version, source)
        package_sha = sha(package)
        report = dict(source_zip=archive.name, source_zip_sha256=digest, package=package.name,
                      package_sha256=package_sha, package_signature='unsigned',
                      install_path='/Applications/' + name, installer_scripts=False,
                      bundle_id=metadata['CFBundleIdentifier'], validation='static only',
                      payload={kind: sum(e[0] == kind for e in source.values()) for kind in ('file', 'link', 'dir')},
                      deferred=['install and upgrade', 'app launch and GUI', 'media runtime', 'portable DMG'])
        result = Path(tempfile.mkdtemp(prefix='installer-', dir=output))
        shutil.copyfile(package, result / package.name)
        if sha(result / package.name) != package_sha:
            raise ValueError('Copied package failed SHA-256 verification')
        (result / (package.name + '.sha256')).write_text(f'{package_sha}  {package.name}\n')
        (result / 'pkg-evidence.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
        return result


def verify_existing(archive, digest, package, package_digest):
    for artifact, expected in ((archive, digest), (package, package_digest)):
        if not re.fullmatch(r'[0-9a-f]{64}', expected) or sha(artifact) != expected:
            raise ValueError(f'SHA-256 mismatch: {artifact.name}')
    with tempfile.TemporaryDirectory(prefix='mwb-verify-installer-', dir='/private/tmp') as tmp:
        work = Path(tmp).resolve()
        run('/usr/bin/ditto', '-x', '-k', archive, work / 'unpacked')
        app = work / 'unpacked/MusicWorkbench.app'
        run('/usr/bin/codesign', '--verify', '--deep', '--strict', app)
        version = plistlib.loads((app / 'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']
        if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
            raise ValueError('Unexpected version in runtime bundle')
        verify_payload(package, work / 'expanded', f'MusicWorkbench {version} Candidate.app', version, inventory(app))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, help='Verified local inner-runtime ZIP')
    parser.add_argument('--sha256', required=True, help='Expected SHA-256 from trusted build evidence')
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--output', type=Path, help='Existing staging directory for installer artifacts')
    modes.add_argument('--verify-pkg', type=Path, help='Verify an existing PKG without installing or rebuilding')
    parser.add_argument('--pkg-sha256', help='Expected PKG digest, required with --verify-pkg')
    args = parser.parse_args()
    if bool(args.verify_pkg) != bool(args.pkg_sha256):
        parser.error('--verify-pkg and --pkg-sha256 must be provided together')
    archive = args.archive.resolve(strict=True)
    if args.verify_pkg:
        verify_existing(archive, args.sha256, args.verify_pkg.resolve(strict=True), args.pkg_sha256)
        print('PKG payload, install metadata, application signature and arm64 verified')
    else:
        print(build(archive, args.sha256, args.output.resolve(strict=True)))


if __name__ == '__main__':
    main()
