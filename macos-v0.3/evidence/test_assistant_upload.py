"""Exercise the standalone Mac assistant's upload path without a server or user data."""
import base64
import errno
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.navidrome_assistant import server


class Upload(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = temp / "state"
        self.device = "a" * 64
        (self.home / "devices").mkdir(parents=True)
        (self.home / "devices" / self.device).touch()
        self.music = temp / "测试 曲库"
        self.music.mkdir()
        st = self.music.stat()
        self.cfg = dict(root=str(self.music), device=st.st_dev, inode=st.st_ino)
        self.target = self.music / "专辑" / "测试.flac"
        self.audio = b"fLaC" + b"x" * server.MAX_BLOCK

    def send(self):
        data = io.BytesIO()
        for pos in range(0, len(self.audio), server.MAX_BLOCK):
            chunk = self.audio[pos:pos + server.MAX_BLOCK]
            data.write(hashlib.sha256(chunk).digest() + chunk)
        relative = self.target.relative_to(self.music).as_posix()
        headers = {"X-Path64": base64.b64encode(relative.encode()).decode(),
                   "X-Size": str(len(self.audio)), "X-SHA256": hashlib.sha256(self.audio).hexdigest(),
                   "Content-Length": str(data.tell())}
        data.seek(0)
        return server.upload(self.home, self.cfg, headers, data, self.device)

    def unsupported(self):
        self.enterContext(patch.object(server, "rename_exclusive", side_effect=OSError(errno.ENOTSUP, "exFAT")))

    def tearDown(self):
        self.assertFalse(list(self.music.rglob("*.part")))

    def test_fallback_checks_contents_and_refuses_duplicate(self):
        self.unsupported()
        self.assertEqual(self.send()["sha256"], hashlib.sha256(self.audio).hexdigest())
        self.assertEqual(self.target.read_bytes(), self.audio)
        self.audio = b"fLaCchanged"
        with self.assertRaises(server.Denied):
            self.send()
        self.assertEqual(self.target.read_bytes(), b"fLaC" + b"x" * server.MAX_BLOCK)

    def test_copy_is_not_used_for_permission_errors(self):
        with patch.object(server, "rename_exclusive", side_effect=PermissionError()), self.assertRaises(PermissionError):
            self.send()
        self.assertFalse(self.target.exists())

    def test_concurrent_creation_cannot_be_overwritten(self):
        def race(source, target):
            target.write_bytes(b"other")
            raise OSError(errno.ENOTSUP, "exFAT")

        with patch.object(server, "rename_exclusive", side_effect=race), self.assertRaises(FileExistsError):
            self.send()
        self.assertEqual(self.target.read_bytes(), b"other")

    def test_failed_copy_removes_only_its_partial_file(self):
        self.unsupported()

        def full(src, dst, size):
            dst.write(b"partial")
            dst.flush()
            raise OSError(errno.ENOSPC, "disk full")

        with patch.object(server.shutil, "copyfileobj", side_effect=full), self.assertRaises(OSError) as error:
            self.send()
        self.assertEqual(error.exception.errno, errno.ENOSPC)
        self.assertFalse(self.target.exists())

    def test_corrupt_copy_is_not_reported_or_kept(self):
        self.unsupported()
        with patch.object(server.shutil, "copyfileobj", side_effect=lambda src, dst, n: dst.write(b"fLaCbad")):
            with self.assertRaises(server.Denied):
                self.send()
        self.assertFalse(self.target.exists())

    def test_replaced_target_is_kept_on_failure(self):
        self.unsupported()

        def replace(src, dst, size):
            dst.write(src.read())
            dst.flush()
            self.target.rename(self.target.with_suffix(".moved"))
            self.target.write_bytes(b"other")

        with patch.object(server.shutil, "copyfileobj", side_effect=replace), self.assertRaises(server.Denied):
            self.send()
        self.assertEqual(self.target.read_bytes(), b"other")


if __name__ == "__main__":
    unittest.main()
