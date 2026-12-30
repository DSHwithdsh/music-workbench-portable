"""Read-only post-install comparison on a dedicated test Mac. Never launches the app."""
import argparse
import json
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_local_installer import inventory, run, sha

APP = Path('/Applications/MusicWorkbench 0.4.1 Candidate.app')
RECEIPT = 'local.musicworkbench.candidate'


def check_receipt(data):
    expected = {'pkgid': RECEIPT, 'pkg-version': '0.4.1', 'volume': '/'}
    for key, value in expected.items():
        if data.get(key) != value:
            raise ValueError(f'Unexpected receipt field: {key}')
    if data.get('install-location') not in ('Applications', '/Applications'):
        raise ValueError('Unexpected install location')


def compare_bundle(reference, installed):
    expected = inventory(reference)
    actual = inventory(installed)
    if actual != expected:
        raise ValueError('Installed app differs from trusted ZIP')
    info = plistlib.loads((installed / 'Contents/Info.plist').read_bytes())
    if (info.get('CFBundleShortVersionString') != '0.4.1' or
            info.get('CFBundleIdentifier') != 'io.github.dshwithdsh.musicworkbench'):
        raise ValueError('Unexpected application identity')
    run('/usr/bin/codesign', '--verify', '--deep', '--strict', installed)
    run('/usr/bin/lipo', installed / 'Contents/MacOS/MusicWorkbench', '-verify_arch', 'arm64')
    return len(actual)


def check_install_time(receipt, started, now):
    stamp = receipt.get('install-time')
    if type(stamp) is not int or not 0 < started <= stamp <= now:
        raise ValueError('Receipt timestamp outside current installation window')
    return stamp


def verify(archive, digest, started):
    import time
    if not re.fullmatch('[0-9a-f]{64}', digest) or sha(archive) != digest:
        raise ValueError('ZIP SHA-256 mismatch')
    receipt = plistlib.loads(subprocess.check_output(['/usr/sbin/pkgutil', '--pkg-info-plist', RECEIPT]))
    check_receipt(receipt)
    installed_at = check_install_time(receipt, started, int(time.time()))
    with tempfile.TemporaryDirectory(prefix='mwb-install-check-', dir='/private/tmp') as tmp:
        run('/usr/bin/ditto', '-x', '-k', archive, tmp)
        count = compare_bundle(Path(tmp) / 'MusicWorkbench.app', APP)
    return dict(zip_sha256=digest, app=str(APP), inventory_entries=count, receipt=RECEIPT,
                started=started, installed_at=installed_at,
                version='0.4.1', macos=run('/usr/bin/sw_vers', '-productVersion').strip())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--started', required=True, type=int, help='Unix timestamp recorded before installation')
    args = parser.parse_args()
    print(json.dumps(verify(args.archive, args.sha256, args.started), indent=2))
