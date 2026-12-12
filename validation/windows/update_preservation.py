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


def check(source, target):
    with tempfile.TemporaryDirectory(prefix="更新验证 ") as tmp, patch.dict(
            os.environ, MUSIC_WORKBENCH_CRED_DIR=str(Path(tmp) / "profile")):
        root = Path(tmp) / "工作台 & [本地]"
        shutil.copytree(source, root)
        user = ("test@example.invalid", os.urandom(16).hex())
        creds.save_credentials(root, *user)
        paths = list(creds.credential_paths(root))
        for name in ("Music/测试.wav", "settings.json", "service-runtime/service.json"):
            path = root / name
            path.parent.mkdir(exist_ok=True)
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
        verify()
        updater.apply(root, target, updater.probe)
        assert updater.version(root) == updater.version(target)
        verify()
        print("OK: rollback and upgrade preserve DPAPI local/profile, WSL record, library, settings and config")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    args = parser.parse_args()
    check(args.old.resolve(), args.new.resolve())
