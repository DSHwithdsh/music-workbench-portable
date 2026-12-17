"""Exercise a real Windows package pair in disposable roots with synthetic DPAPI data."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import credentials_store as creds
import windows_update as updater


def check(source, target, prior=None):
    with tempfile.TemporaryDirectory(prefix="更新验证 ") as tmp, patch.dict(
            os.environ, MUSIC_WORKBENCH_CRED_DIR=str(Path(tmp) / "profile")):
        root = Path(tmp) / "工作台 & [本地]"
        shutil.copytree(prior or source, root)
        legacy = root/".mw-update-backup"
        if prior:
            updater.apply(root, source, updater.probe)
            (backup,) = list(root.glob(".mw-previous-*"))
            backup.rename(legacy)
            assert updater.version(root)==updater.version(source)
            assert updater.version(legacy)==updater.version(prior)
        user = ("test@example.invalid", os.urandom(16).hex())
        creds.save_credentials(root, *user)
        paths = list(creds.credential_paths(root))
        for name in ("Music/测试.wav", "settings.json", "service-runtime/service.json",
                     "data/extensions/navidrome/state/retained-test.json"):
            path = root / name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(b"{}")
            paths.append(path)
        config = root / updater.CONFIG
        config.write_bytes(config.read_bytes() + b"\n# custom\n")
        paths.append(config)
        original = [updater.digest(p) for p in paths]

        def verify():
            assert original == [updater.digest(p) for p in paths]
            assert creds.load_credentials(root) == user

        def failed_probe(*_):
            raise RuntimeError("injected failure")

        try:
            updater.apply(root, target, failed_probe)
        except RuntimeError as exc:
            assert str(exc) == "injected failure"
        else:
            raise AssertionError("probe must fail")
        assert updater.version(root) == updater.version(source)
        if prior:
            assert updater.version(legacy)==updater.version(prior)
        verify()
        updater.apply(root, target, updater.probe)
        assert updater.version(root) == updater.version(target)
        if prior:
            assert not legacy.exists()
            (retained,) = list(root.glob(".mw-previous-*"))
            assert updater.version(retained)==updater.version(source)
            print("Legacy backup pruned, retained",updater.version(retained))
        verify()
        print("OK: rollback and upgrade preserve DPAPI local/profile, WSL record, library, settings, extension data and config")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--prior", type=Path, help="Older clean payload for a legacy .mw-update-backup")
    args = parser.parse_args()
    check(args.old.resolve(), args.new.resolve(), args.prior.resolve() if args.prior else None)
