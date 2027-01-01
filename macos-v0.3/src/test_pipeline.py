"""Real local codec tests. No network, account access, or music-library changes."""
import dataclasses
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest.mock import patch

from music_core import FOLDER_LAYOUT_LABELS, Pipeline, Settings, download_command, parse_links, rename_new, scan_folder
from music_library import scan_music_library
from mac_files import remove_entry, remove_private_tree


class ProcessLifetimeTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch('music_core.ROOT', root))
        self.pipeline = Pipeline(Settings())

    def test_staged_failure_keeps_status_but_does_not_expose_path(self):
        from music_core import visible_result
        library = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for status, expected in (('完成', '待归档'), ('失败', '失败'), ('已取消', '已取消')):
            with self.subTest(status=status):
                staged = str(library / '.staging' / 'fixture.flac')
                original = dict(status=status, output=staged, detail='fixture detail')
                self.assertEqual(visible_result(original, library), dict(status=expected, output='', detail='fixture detail'))
                self.assertEqual(original['output'], staged)

    def test_receipt_hash_can_be_canceled_between_blocks(self):
        import hashlib
        from unittest.mock import Mock
        from music_core import TaskCanceled, file_hash
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'fixture.bin'
        data = b'x' * (2 * 1024 * 1024)
        path.write_bytes(data)
        cancel = Mock()
        cancel.is_set.side_effect = [False, False, True]
        with self.assertRaisesRegex(TaskCanceled, '已取消文件校验'):
            file_hash(path, cancel=cancel)
        self.assertEqual(file_hash(path), hashlib.sha256(data).hexdigest())

    def test_service_wait_stop_before_first_probe(self):
        self.pipeline.stop.set()
        with patch('music_core.service_status') as probe:
            self.assertFalse(self.pipeline.wait_for_service())
        probe.assert_not_called()

    def test_service_wait_stop_during_ready_probe_wins(self):
        def ready():
            self.pipeline.stop.set()
            return {10020: True, 20020: True}

        with patch('music_core.service_status', side_effect=ready) as probe:
            self.assertFalse(self.pipeline.wait_for_service())
        probe.assert_called_once_with()

    def test_service_wait_stop_during_partial_probe_wins_over_timeout(self):
        def partial():
            self.pipeline.stop.set()
            return {10020: True, 20020: False}

        with patch('music_core.service_status', side_effect=partial):
            self.assertFalse(self.pipeline.wait_for_service(timeout=0))

    def test_service_wait_stop_during_helper_check_wins_over_exit(self):
        def exited():
            self.pipeline.stop.set()
            return False

        with patch('music_core.service_status', return_value={10020: True, 20020: False}):
            self.assertFalse(self.pipeline.wait_for_service(timeout=0, service_alive=exited))

    def test_service_wait_distinguishes_exited_helper_and_timeout(self):
        for alive, failure, message in ((False, RuntimeError, '服务窗口已退出'),
                                        (True, TimeoutError, '等待解密服务超时')):
            with self.subTest(alive=alive), patch('music_core.service_status', return_value={10020: True, 20020: False}):
                with self.assertRaisesRegex(failure, message):
                    self.pipeline.wait_for_service(timeout=0, service_alive=lambda: alive)

    def test_unstarted_links_marked_canceled_in_report_and_queue(self):
        pipe = self.pipeline
        pipe.settings.output = self.enterContext(tempfile.TemporaryDirectory())
        items = [{'url': key} for key in ('first', 'second')]
        pipe.stop.set()
        with patch.object(pipe.settings, 'check') as check, patch('music_core.service_status') as service, \
                patch.object(pipe, 'run_process') as run, patch.object(pipe, 'emit') as emit:
            pipe.download(items, [], prepared=True)
        check.assert_not_called()
        service.assert_not_called()
        run.assert_not_called()
        self.assertFalse((Path(pipe.settings.output) / '.staging').exists())
        self.assertEqual([(r['url'], r['status']) for r in pipe.downloads], [('first', '已取消'), ('second', '已取消')])
        self.assertEqual([c.args[1]['status'] for c in emit.call_args_list if c.args[0] == 'queue_item'], ['已取消'] * 2)

    def test_unstarted_failure_is_persisted_without_raw_auth_detail(self):
        import json
        pipe = self.pipeline
        message = 'authorization: fixture-secret'
        with patch.object(pipe, 'emit') as emit:
            pipe.record_failed_download({'url': 'fixture', 'output': 'old.flac', 'progress': 90}, RuntimeError(message))
        report = pipe.finish(message)
        stored = pipe.report_path.read_text(encoding='utf-8')
        self.assertNotIn('fixture-secret', stored)
        self.assertEqual(json.loads(stored), report)
        row, = report['downloads']
        self.assertEqual((row['url'], row['status'], row['audio_files']), ('fixture', '失败', 0))
        kind, event = emit.call_args.args
        self.assertEqual(kind, 'queue_item')
        self.assertEqual((event['detail'], event['progress'], event['output']), (row['detail'], 0, ''))
        self.assertEqual(row['detail'], report['fatal'])

    def test_graceful_stop_preserves_downloaded_file_and_engine_error(self):
        pipe = self.pipeline
        for code, expected in ((0, '已取消'), (2, '失败')):
            pipe.settings.output = self.enterContext(tempfile.TemporaryDirectory())
            pipe.stop.clear()
            def finish(*args, **kwargs):
                pipe.stop.set()
                return code, ''
            def fixture(folder, root):
                track = folder / 'fixture.m4a'
                track.write_bytes(b'fixture')
                return [track]
            with self.subTest(code=code), patch.object(pipe.settings, 'check'), \
                    patch('music_core.service_status', return_value={1: True}), \
                    patch('music_core.scan_folder', side_effect=fixture), \
                    patch('music_core.download_command', return_value=[]), patch.object(pipe, 'run_process', side_effect=finish):
                pipe.download([{'url': 'fixture', 'kind': 'song'}], [], prepared=True)
                record = pipe.downloads[-1]
                self.assertEqual(record['status'], expected)
                self.assertEqual((Path(record['folder']) / 'fixture.m4a').read_bytes(), b'fixture')

    def test_stop_during_transcode_preserves_cancel_or_completed_outcome(self):
        from music_core import Result
        for status in ('完成', '已取消', '失败'):
            with self.subTest(status=status):
                output_root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
                pipe = Pipeline(Settings(output=str(output_root)))
                final = output_root / 'published.flac'
                final.write_bytes(b'fixture')
                def convert(files, *args, **kwargs):
                    pipe.stop.set()
                    pipe.results.append(Result(str(files[0]), 'flac', status,
                                               str(final) if status == '完成' else '', 'fixture detail'))
                with patch.object(pipe.settings, 'check'), patch('music_core.service_status', return_value={1: True}), \
                        patch('music_core.download_command', return_value=[]), \
                        patch('music_core.scan_folder', side_effect=lambda folder, root: [folder / 'fixture.m4a']), \
                        patch.object(pipe, 'run_process', return_value=(0, '')), \
                        patch.object(pipe, 'convert', side_effect=convert), patch.object(pipe, 'after_download'):
                    pipe.download([{'url': 'fixture', 'kind': 'song'}], ['flac'], prepared=True)
                self.assertEqual(pipe.downloads[-1]['status'], status)
                if status == '完成':
                    self.assertEqual(pipe.downloads[-1]['verified'][0]['path'], str(final))

    def test_active_download_distinguishes_force_stop_from_timeout(self):
        from music_core import TaskCanceled, ProcessInterrupted
        pipe = self.pipeline
        pipe.settings.output = self.enterContext(tempfile.TemporaryDirectory())
        for error, expected in ((TaskCanceled('手动停止'), '已取消'), (ProcessInterrupted('超时'), '失败')):
            with self.subTest(expected=expected), patch.object(pipe.settings, 'check'), \
                    patch('music_core.service_status', return_value={1: True}), \
                    patch('music_core.download_command', return_value=[]), \
                    patch.object(pipe, 'run_process', side_effect=error), patch.object(pipe, 'emit') as emit:
                pipe.download([{'url': 'fixture', 'kind': 'song'}], [], prepared=True)
                self.assertEqual(pipe.downloads[-1]['status'], expected)
                rows = [c.args[1] for c in emit.call_args_list if c.args[0] == 'queue_item']
                self.assertEqual((rows[-1]['status'], rows[-1]['detail']), (expected, str(error)))

    def test_stream_delimiters_and_final_line(self):
        with patch.object(self.pipeline, 'log') as log:
            code, output = self.pipeline.run_process(['/usr/bin/printf', '一\\r二\\n三'], stream=True)
        self.assertEqual((code, output), (0, '一\r二\n三'))
        self.assertEqual([c.args[0] for c in log.call_args_list], ['一', '二', '三'])

    def test_deadline_still_applies_after_eof_and_to_inherited_pipe(self):
        from music_core import ProcessInterrupted
        for script in ('exec 1>&- 2>&-; exec /bin/sleep 10', '/bin/sleep 10 & exit 0'):
            with self.subTest(script=script), self.assertRaisesRegex(ProcessInterrupted, '超时'):
                self.pipeline.run_process(['/bin/sh', '-c', script], timeout=0.15)

    def test_force_stop_reaches_all_workers(self):
        import concurrent.futures
        import threading
        from music_core import ProcessInterrupted
        started = threading.Barrier(3, timeout=5)
        with patch.object(self.pipeline, 'log', side_effect=lambda line: started.wait()), \
                concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
            command = ['/bin/sh', '-c', 'echo ready; exec /bin/sleep 10']
            tasks = [workers.submit(self.pipeline.run_process, command, stream=True) for _ in range(2)]
            started.wait()
            self.pipeline.force_stop()
            for task in tasks:
                with self.assertRaisesRegex(ProcessInterrupted, '强制终止'):
                    task.result(timeout=5)
        self.assertTrue(self.pipeline.stop.is_set())


class UnicodeFilesystemTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "APFS symlink safety")
    def test_private_cleanup_leaves_linked_library_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            private, library = base / "private-staging", base / "library"
            private.mkdir()
            library.mkdir()
            audio = library / "original.flac"
            audio.write_bytes(b"keep")
            (private / "linked-library").symlink_to(library, target_is_directory=True)
            remove_private_tree(private)
            self.assertFalse(private.exists())
            self.assertEqual(audio.read_bytes(), b"keep")

    def test_cleanup_handles_listed_spellings_of_accented_names(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT")) as tmp:
            root = Path(tmp) / "private-staging"
            root.mkdir()
            for form, name in (("NFC", "Été"), ("NFD", "Noël")):
                album = root / unicodedata.normalize(form, name)
                album.mkdir()
                (album / unicodedata.normalize(form, "Café.flac")).write_bytes(b"music")
                listed, = (p for p in album.iterdir() if not p.name.startswith("."))
                remove_entry(listed)
                self.assertFalse(any(not p.name.startswith(".") for p in album.iterdir()))
                (album / unicodedata.normalize(form, "Déjà.cue")).touch()
            remove_private_tree(root)
            self.assertFalse(root.exists())

    def test_spelling_retry_checks_identity_and_rejects_ambiguous_siblings(self):
        folder = Path("library")
        created = folder / "Café.flac"
        listed = created.with_name(unicodedata.normalize("NFD", created.name))
        first = os.stat_result((0, 11, 3, 1, 0, 0, 1, 0, 0, 0))
        other = os.stat_result((0, 12, 3, 1, 0, 0, 1, 0, 0, 0))
        for alternative, entries, owned, succeeds in (
                (first, [listed.name], first, True),
                (other, [listed.name, created.name], first, False),
                (first, [listed.name, listed.name], first, False),
                (first, [listed.name], other, False)):
            with self.subTest(entries=entries, inode=alternative.st_ino, expected=owned.st_ino):
                with (patch("mac_files.sys.platform", "darwin"),
                      patch("mac_files.os.stat", side_effect=[first, alternative]),
                      patch("mac_files.os.listdir", return_value=entries),
                      patch("mac_files.os.unlink", side_effect=[FileNotFoundError(), None]) as unlink):
                    if succeeds:
                        remove_entry(listed, expected=owned)
                        self.assertEqual([args[0][0] for args in unlink.call_args_list], [listed, created])
                    else:
                        with self.assertRaises(OSError):
                            remove_entry(listed, expected=owned)
                        unlink.assert_called_once_with(listed)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT")))).resolve()
        self.source = self.root / "待归档.wav"
        self.target = self.root / "输出.wav"
        self.source.write_bytes(b"new")

    def force_unsupported_rename(self):
        if sys.platform != "darwin":
            self.enterContext(patch("music_core._darwin_copy_file", side_effect=shutil.copyfileobj))
            self.enterContext(patch("music_core.sys.platform", "darwin"))
        self.enterContext(patch("music_core._darwin_rename_exclusive",
                                side_effect=OSError(errno.ENOTSUP, "exclusive rename unsupported")))

    def test_existing_destination_survives_exclusive_publication(self):
        self.target.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            rename_new(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b"original")
        self.assertEqual(self.source.read_bytes(), b"new")
        self.target.unlink()
        published = rename_new(self.source, self.target)
        self.assertTrue(os.path.samestat(published, self.target.stat()))
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertFalse(self.source.exists())

    def test_unsupported_rename_preserves_metadata_and_returns_target_identity(self):
        native_mac = sys.platform == "darwin"
        if native_mac:
            subprocess.run(["/usr/bin/xattr", "-w", "com.musicworkbench.test", "marker", self.source], check=True)
        os.utime(self.source, (1_700_000_000, 1_700_000_000))
        self.force_unsupported_rename()
        self.target.write_bytes(b"other")
        with self.assertRaises(FileExistsError):
            rename_new(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b"other")
        self.target.unlink()
        source_time = self.source.stat().st_mtime_ns
        published = rename_new(self.source, self.target)
        self.assertTrue(os.path.samestat(published, self.target.stat()))
        self.assertEqual(self.target.read_bytes(), b"new")
        self.assertFalse(self.source.exists())
        if native_mac:
            self.assertEqual(self.target.stat().st_mtime_ns, source_time)
            self.assertEqual(subprocess.check_output(["/usr/bin/xattr", "-p", "com.musicworkbench.test",
                                                      self.target]).strip(), b"marker")

    def test_unsupported_rename_removes_only_its_own_failed_copy(self):
        self.force_unsupported_rename()
        observations = []
        def identity(st):
            return st.st_dev, st.st_ino, st.st_size, st.st_nlink
        def fail(src, dst):
            observations.append(("empty", identity(os.fstat(dst.fileno())), identity(os.lstat(self.target))))
            dst.write(b"partial")
            observations.append(("written", identity(os.fstat(dst.fileno())), identity(os.lstat(self.target))))
            raise OSError(errno.ENOSPC, "disk full")
        with patch("music_core._darwin_copy_file", side_effect=fail), self.assertRaises(OSError) as raised:
            rename_new(self.source, self.target)
        self.assertEqual(raised.exception.errno, errno.ENOSPC, repr(raised.exception))
        if self.target.exists():
            observations.append(("closed", identity(os.lstat(self.target))))
            self.fail(f"Partial output remains: {observations}, {getattr(raised.exception, '__notes__', [])}")
        self.assertEqual(self.source.read_bytes(), b"new")

    @unittest.skipIf(os.name == "nt", "requires rename of an open file")
    def test_failed_copy_keeps_competing_replacement_while_descriptor_is_open(self):
        self.force_unsupported_rename()
        rival = self.root / "rival.wav"
        rival.write_bytes(b"other output")
        def replace_and_fail(src, dst):
            dst.write(b"partial")
            os.replace(rival, self.target)
            raise OSError(errno.ENOSPC, "disk full")
        with patch("music_core._darwin_copy_file", side_effect=replace_and_fail), self.assertRaises(OSError) as raised:
            rename_new(self.source, self.target)
        self.assertEqual(raised.exception.errno, errno.ENOSPC)
        self.assertEqual(self.target.read_bytes(), b"other output")
        self.assertEqual(self.source.read_bytes(), b"new")

    def test_unsupported_rename_detects_competing_replacement(self):
        self.force_unsupported_rename()
        rival = self.root / "rival.wav"
        rival.write_bytes(b"somebody else's file")
        original_lstat = os.lstat
        def replace_before_commit(path, *args, **kwargs):
            if path == self.target and rival.exists():
                os.replace(rival, self.target)
            return original_lstat(path, *args, **kwargs)
        with patch("music_core.os.lstat", side_effect=replace_before_commit), self.assertRaises(FileExistsError):
            rename_new(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), b"somebody else's file")
        self.assertEqual(self.source.read_bytes(), b"new")

    def test_unsupported_rename_rolls_back_if_source_cannot_be_removed(self):
        self.force_unsupported_rename()
        original_unlink = os.unlink
        def prevent_source_removal(path, *args, **kwargs):
            if path == self.source:
                raise PermissionError(errno.EACCES, "source in use")
            return original_unlink(path, *args, **kwargs)
        with patch("music_core.os.unlink", side_effect=prevent_source_removal), self.assertRaises(PermissionError):
            rename_new(self.source, self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), b"new")


class SidecarRetryTests(unittest.TestCase):
    def test_late_arrival_and_redirected_source_are_never_copied_over(self):
        import music_core as core
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        source, target = root / "原曲.wav", root / "成品.flac"
        lyric, output = source.with_suffix(".lrc"), target.with_suffix(".lrc")
        lyric.write_bytes(b"full lyrics")
        expected = core._sidecar_digests(source, target)
        output.write_bytes(b"full")
        self.assertIn("已保留", core._verify_sidecars(source, target, expected))
        self.assertEqual(output.read_bytes(), b"full")
        output.unlink()
        original = lyric.rename(root / "other")
        lyric.symlink_to(original)
        self.assertEqual(core._sidecar_digests(source, target), {})
        with self.assertRaisesRegex(ValueError, "源文件已变化"):
            core._verify_sidecars(source, target, expected, retry=True)
        self.assertFalse(output.exists())

    def test_disk_full_retry_repairs_sidecars_without_encoding(self):
        import music_core as core
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(core, "ROOT", root))
        pipe = Pipeline(Settings(output=str(root)))
        source, target = root / "input.wav", root / "output.wav"
        source.write_bytes(b"synthetic audio")
        source.with_suffix(".lrc").write_bytes(b"[00:01]lyrics")
        source.with_suffix(".txt").write_bytes(b"plain text")
        info = core.AudioInfo("pcm_s16le", 44100, "stereo", 1)
        self.enterContext(patch.object(pipe, "probe", return_value=info))
        self.enterContext(patch.object(pipe, "validate_audio"))
        self.enterContext(patch.object(core.engine, "write_metadata", return_value=""))

        def render(pipe, src, staged, *args, **kwargs):
            staged.write_bytes(src.read_bytes())
            return {}

        def disk_full(reader, writer):
            writer.write(reader.read(3))
            raise OSError(28, "disk full")

        def encode():
            return pipe.encode(source, target, core.engine.resolve_profile("wav"), core.engine.DspOptions(),
                               (info, core.source_identity(source)), metadata=({}, []))

        renderer = self.enterContext(patch.object(core.engine, "render", side_effect=render))
        with patch.object(shutil, "copyfileobj", side_effect=disk_full), self.assertRaisesRegex(OSError, "disk full"):
            encode()
        self.assertTrue(target.is_file())
        self.assertFalse(target.with_suffix(".lrc").exists())
        self.assertFalse(list(root.glob(".amdl-sidecar-*")))
        record = json.loads(target.with_suffix(".wav.amdl.json").read_text(encoding="utf-8"))
        self.assertEqual(encode().status, "已验证并跳过")
        target.with_suffix(".lrc").write_bytes(b"[00")
        target.with_suffix(".txt").unlink()
        self.assertEqual(encode().status, "已验证并跳过")
        for ext in (".lrc", ".txt"):
            self.assertEqual(target.with_suffix(ext).read_bytes(), source.with_suffix(ext).read_bytes())
            self.assertEqual(record["sidecars"][ext], core.file_hash(source.with_suffix(ext)))
        for text in (b"custom", b"[00:00]a longer translation"):
            target.with_suffix(".lrc").write_bytes(text)
            result = encode()
            self.assertEqual(result.status, "已验证并跳过")
            self.assertIn("已保留改动", result.detail)
            self.assertEqual(target.with_suffix(".lrc").read_bytes(), text)
        # A previous release could leave a partial copy without any sidecar entries.
        record.pop("sidecars")
        target.with_suffix(".wav.amdl.json").write_text(json.dumps(record), encoding="utf-8")
        target.with_suffix(".lrc").write_bytes(b"[00")
        target.with_suffix(".txt").write_bytes(b"unrelated")
        self.assertEqual(encode().status, "已验证并跳过")
        self.assertEqual(target.with_suffix(".lrc").read_bytes(), source.with_suffix(".lrc").read_bytes())
        self.assertEqual(target.with_suffix(".txt").read_bytes(), b"unrelated")
        renderer.assert_called_once()


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(cls.enterClassContext(tempfile.TemporaryDirectory(
            dir=os.environ.get("MUSIC_WORKBENCH_TEST_OUTPUT")))).resolve()
        cls.enterClassContext(patch("music_core.ROOT", cls.base))
        cls.source = cls.base / "inputs" / "测试艺人" / "测试专辑"
        cls.source.mkdir(parents=True, exist_ok=True)
        cls.settings = Settings(output=str(cls.base / "output"), workers=2)
        cls.settings.check(True)

        def ff(*args):
            result = subprocess.run([str(cls.settings.ffmpeg), "-y", "-v", "error", *map(str, args)],
                                    capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise RuntimeError(result.stderr.decode("utf-8", "replace"))

        cls.ff = staticmethod(ff)
        cover = cls.base / "cover.jpg"
        ff("-f", "lavfi", "-i", "color=c=teal:s=64x64", "-frames:v", "1", cover)
        cls.track = cls.source / "01. 中文 曲目.m4a"
        ff("-f", "lavfi", "-i", "sine=frequency=997:sample_rate=96000:duration=2.5",
           "-i", cover, "-map", "0:a", "-map", "1:v", "-ac", "2", "-c:a", "alac",
           "-sample_fmt", "s32p", "-c:v", "copy", "-disposition:v", "attached_pic",
           "-metadata", "title=测试标题", "-metadata", "artist=测试艺人",
           "-metadata", "album=测试专辑", "-metadata", "lyrics=测试歌词", cls.track)
        cls.track.with_suffix(".lrc").write_text("[00:00.00]测试歌词\n", encoding="utf-8")

    def pipeline(self, name):
        output = self.base / name
        # All tests use their own output; don't erase anything from prior runs.
        suffix = 1
        while output.exists():
            output = self.base / f"{name}-{suffix}"
            suffix += 1
        return Pipeline(dataclasses.replace(self.settings, output=str(output)))

    def test_staging_receipt_does_not_skip_a_download(self):
        from music_core import file_hash
        pipe = self.pipeline("staging-history")
        url = "https://music.apple.com/cn/song/test/190035"
        path = Path(pipe.settings.output) / ".staging" / "pending.m4a"
        path.parent.mkdir(parents=True)
        shutil.copy2(self.track, path)
        old = {"url": url, "verified": [{"path": str(path), "sha256": file_hash(path)}]}
        pipe.report_path.write_text(json.dumps({"downloads": [dict(old, status="完成"), old]}), encoding="utf8")
        self.assertEqual([i["url"] for i in pipe.prepare_downloads([url])], [url])
        self.assertFalse(pipe.downloads)

    def test_legacy_mono_aac_is_not_a_256k_receipt(self):
        pipe = self.pipeline("legacy")
        mono = self.base / "单声道.wav"
        self.ff("-f", "lavfi", "-i", "sine=frequency=720:duration=2", "-ac", "1", mono)
        # Check recognition without depending on encoder support for 256k mono.
        from music_core import source_identity, file_hash
        import freac_engine as engine
        target = self.base / "legacy.m4a"
        target.write_bytes(b"unchanged")
        receipt = target.with_name(target.name + ".amdl.json")
        identity = source_identity(mono)
        receipt.write_text(json.dumps({"source": identity, "sha256": file_hash(target),
                            "spec": {"version": 1, "encoder": "aac", "profile": "AAC-LC 128kbps/channel"}}))
        with self.assertRaises(FileExistsError):
            pipe.encode(mono, target, engine.resolve_profile("aac"), engine.DspOptions(),
                        (pipe.probe(mono), identity), result_id="aac")
        self.assertEqual(target.read_bytes(), b"unchanged")

    def test_coreaudio_mono_256_uses_supported_encoder_without_downrating(self):
        from music_tags import mutagen
        pipe = self.pipeline("mono-coreaudio")
        pipe.settings.aac_encoder = "coreaudio"
        mono = self.base / "单声道 CoreAudio.wav"
        self.ff("-f", "lavfi", "-i", "anoisesrc=seed=421:r=48000:d=4:a=0.12", "-ac", "1", mono)
        with patch.object(pipe, "run_process", wraps=pipe.run_process) as run:
            result = pipe.transcode(mono, "aac_256")
        self.assertEqual(result.status, "完成", result.detail)
        self.assertTrue(any("256k" in call.args[0] and call.args[0][0] == pipe.settings.ffmpeg
                            for call in run.call_args_list))
        out = Path(result.output)
        info = pipe.probe(out)
        self.assertIn(info.layout, ("mono", "1 channels"))
        self.assertEqual((info.codec, info.profile, info.rate), ("aac", "LC", 48000))
        self.assertGreater(mutagen.File(out).info.bitrate, 200000)

    def test_mono_aac_does_not_publish_clamped_320k_as_requested(self):
        pipe = self.pipeline("mono-limit")
        mono = self.base / "单声道 48k.wav"
        self.ff("-f", "lavfi", "-i", "sine=sample_rate=48000:duration=1", "-ac", "1", mono)
        result = pipe.transcode(mono, "aac_320")
        self.assertIn("无法达到 AAC 320", result.detail)
        self.assertFalse(list(Path(pipe.settings.output).rglob("*.m4a*")))

    def test_silent_child_times_out_and_next_command_runs(self):
        pipe = self.pipeline("deadline")
        pipe.process_timeout = 1
        from music_core import ProcessInterrupted
        with self.assertRaisesRegex(ProcessInterrupted, "超时"):
            pipe.run_process([pipe.settings.ffmpeg, "-nostdin", "-v", "error", "-re", "-f", "lavfi",
                              "-i", "anullsrc", "-t", "15", "-f", "null", "-"], stream=True)
        pipe.process_timeout = 30
        self.assertEqual(pipe.run_process([pipe.settings.ffmpeg, "-version"])[0], 0)

    def test_orphan_receipt_and_exclusive_publication(self):
        import music_core
        pipe = self.pipeline("receipt race")
        dest = Path(pipe.settings.output) / "FLAC" / "测试标题.flac"
        dest.parent.mkdir(parents=True)
        receipt = dest.with_name(dest.name + ".amdl.json")
        receipt.write_bytes(b"external")
        self.assertEqual(pipe.transcode(self.track, "flac").status, "失败")
        self.assertEqual(receipt.read_bytes(), b"external")
        self.assertFalse(dest.exists())
        receipt.unlink()
        publish = music_core.rename_new
        def competing_write(source, target):
            if target == receipt:
                receipt.write_bytes(b"other writer")
            return publish(source, target)
        with patch("music_core.rename_new", side_effect=competing_write):
            self.assertEqual(pipe.transcode(self.track, "flac").status, "失败")
        self.assertFalse(dest.exists())
        self.assertEqual(receipt.read_bytes(), b"other writer")
        receipt.unlink()
        def edit_in_place(source, target):
            if target == receipt:
                dest.write_bytes(b"external replacement")
                raise FileExistsError("conflict")
            return publish(source, target)
        with patch("music_core.rename_new", side_effect=edit_in_place):
            self.assertEqual(pipe.transcode(self.track, "flac").status, "失败")
        self.assertEqual(dest.read_bytes(), b"external replacement")

    def test_scan_skips_hidden_staging_and_preserves_special_names(self):
        tmp = self.base / "中文 & [卷] #"
        tmp.mkdir()
        visible = tmp / "题目 & [01] #.flac"
        visible.touch()
        (tmp / "._bad.flac").touch()
        (tmp / ".cache").mkdir()
        (tmp / ".cache/test.flac").touch()
        self.assertEqual(scan_folder(tmp, self.base / "out"), [visible])

    def test_real_alac_to_flac_and_aac_metadata_and_resume(self):
        pipe = self.pipeline("roundtrip")
        pipe.convert([self.track], self.source.parent.parent, ("flac", "aac"))
        self.assertEqual([r.status for r in pipe.results], ["完成", "完成"], [r.detail for r in pipe.results])
        for result in pipe.results:
            output = Path(result.output)
            self.assertEqual(output.stem, "测试标题")
            self.assertTrue(output.with_suffix(".lrc").is_file())
            _, info = pipe.run_process([pipe.settings.ffmpeg, "-hide_banner", "-i", output])
            for text in ("测试标题", "测试艺人", "测试专辑", "测试歌词", "attached pic"):
                self.assertIn(text, info)
        flac = Path(pipe.results[0].output)
        self.assertEqual(pipe.pcm_hash(self.track), pipe.pcm_hash(flac))
        aac = pipe.probe(Path(pipe.results[1].output))
        self.assertEqual((aac.codec, aac.profile, aac.rate), ("aac", "LC", 96000))
        pipe.convert([self.track], self.source.parent.parent, ("flac", "aac"))
        self.assertEqual([r.status for r in pipe.results[-2:]], ["已验证并跳过", "已验证并跳过"])
        report = pipe.finish()
        self.assertEqual(len(report["results"]), 4)
        self.assertTrue(pipe.report_path.is_file())

    def test_corrupt_owned_target_is_not_overwritten(self):
        pipe = self.pipeline("corrupt")
        pipe.convert([self.track], self.source, ("flac",))
        self.assertEqual(pipe.results[0].status, "完成", pipe.results[0].detail)
        target = Path(pipe.results[0].output)
        target.write_bytes(b"broken file")
        pipe.convert([self.track], self.source, ("flac",))
        self.assertEqual(pipe.results[-1].status, "失败")
        self.assertEqual(target.read_bytes(), b"broken file")

    def test_encoder_failure_does_not_publish_partial_output(self):
        pipe = self.pipeline("encoder-failure")
        real_run = pipe.run_process

        def fail_encoder(args, **kwargs):
            if str(args[0]) == pipe.settings.freac:
                path = Path(args[args.index("-o") + 1])
                path.write_bytes(b"partial")
                return 1, "simulated encoder failure"
            return real_run(args, **kwargs)

        with patch.object(pipe, "run_process", side_effect=fail_encoder):
            pipe.convert([self.track], self.source, ("flac",))
        self.assertEqual(pipe.results[0].status, "失败")
        self.assertFalse(list(Path(pipe.settings.output).rglob("*.flac")))
        self.assertFalse(list(Path(pipe.settings.output).rglob(".amdl-stage-*")))

    def test_cancel_does_not_start_encoder(self):
        pipe = self.pipeline("canceled")
        pipe.stop.set()
        pipe.convert([self.track], self.source, ("flac", "aac"))
        self.assertEqual([r.status for r in pipe.results], ["已取消", "已取消"])
        self.assertFalse(Path(pipe.settings.output).exists())

    def test_lossy_input_is_rejected(self):
        source = self.source / "有损.mp3"
        self.ff("-f", "lavfi", "-i", "sine=duration=1", "-c:a", "libmp3lame", source)
        pipe = self.pipeline("lossy")
        pipe.convert([source], self.source, ("flac", "aac"))
        self.assertTrue(all(r.status == "失败" and "有损" in r.detail for r in pipe.results))

    def test_192k_aac_and_corrupt_source(self):
        source = self.source / "192k.wav"
        self.ff("-f", "lavfi", "-i", "sine=sample_rate=192000:duration=1", "-ac", "2", "-c:a", "pcm_s24le", source)
        pipe = self.pipeline("highrate")
        pipe.convert([source], self.source, ("aac",))
        self.assertEqual(pipe.results[0].status, "完成", pipe.results[0].detail)
        self.assertEqual(pipe.probe(pipe.results[0].output).rate, 96000)
        broken = self.source / "broken.m4a"
        broken.write_bytes(b"broken")
        pipe.convert([broken], self.source, ("flac",))
        self.assertEqual(pipe.results[-1].status, "失败")

    def test_shared_title_keeps_both_tracks(self):
        first = self.base / "01. 前奏.m4a"
        second = self.base / "02. 前奏.m4a"
        for path in (first, second):
            shutil.copyfile(self.track, path)
        pipe = self.pipeline("shared-title")
        pipe.convert([first, second], self.base, ("flac",))
        self.assertEqual({Path(r.output).name for r in pipe.results}, {"测试标题.flac", "测试标题 (2).flac"})
        again = Pipeline(pipe.settings)
        again.convert([second, first], self.base, ("flac",))
        self.assertEqual([r.status for r in again.results], ["已验证并跳过"] * 2)

    def test_036_filename_is_reused_only_with_a_matching_verified_receipt(self):
        pipe = self.pipeline("legacy-names")
        result = pipe.transcode(self.track, "flac")
        self.assertEqual(result.status, "完成", result.detail)
        current = Path(result.output)
        old = current.with_name(self.track.with_suffix(".flac").name)
        current.rename(old)
        current.with_name(current.name+".amdl.json").rename(old.with_name(old.name+".amdl.json"))
        repeat = Pipeline(pipe.settings).transcode(self.track, "flac")
        self.assertEqual((repeat.status, Path(repeat.output)), ("已验证并跳过", old))
        self.assertFalse(current.exists())
        old.write_bytes(b"changed")
        self.assertEqual(Pipeline(pipe.settings).transcode(self.track, "flac").status, "失败")
        self.assertEqual(old.read_bytes(), b"changed")
        self.assertFalse(current.exists())
        another = self.base / self.track.name
        shutil.copyfile(self.track, another)
        other = Pipeline(pipe.settings).transcode(another, "flac")
        self.assertEqual((other.status, Path(other.output)), ("完成", current))
        self.assertEqual(old.read_bytes(), b"changed")

    def test_long_unicode_title_and_receipt_fit_on_disk(self):
        from mutagen.mp4 import MP4
        path = self.base / "长标题.m4a"
        shutil.copyfile(self.track, path)
        original = "钢琴🎹" * 70
        track = MP4(path)
        track["©nam"] = [original]
        track.save()
        pipe = self.pipeline("long-title")
        result = pipe.transcode(path, "flac")
        self.assertEqual(result.status, "完成", result.detail)
        target = Path(result.output)
        self.assertTrue(target.stem and original.startswith(target.stem))
        self.assertTrue(target.with_name(target.name+".amdl.json").is_file())
        self.assertEqual(Pipeline(pipe.settings).transcode(path, "flac").status, "已验证并跳过")

    def test_collision_detected_before_encoding(self):
        other = self.track.with_suffix(".flac")
        shutil.copyfile(self.track, other)
        pipe = self.pipeline("collision")
        with self.assertRaisesRegex(ValueError, "同名"):
            pipe.convert([self.track, other], self.source, ("flac",))
        self.assertFalse(pipe.results)

    def test_download_command_and_missing_service(self):
        album = "https://music.apple.com/us/album/example/123"
        song = album + "?i=456"
        links = parse_links(album + "\n" + song + "\n" + song)
        self.assertEqual(len(links), 2)
        self.assertNotIn("-song", download_command(self.settings, album, self.base))
        self.assertIn("-song", download_command(self.settings, song, self.base))
        with self.assertRaises(ValueError):
            parse_links("https://music.apple.com.evil.example/album/123")
        pipe = self.pipeline("service")
        with patch("music_core.service_status", return_value={10020: False, 20020: False}):
            with self.assertRaisesRegex(ValueError, "尚未就绪"):
                pipe.download(links, ("flac",))

    def test_scan_excludes_generated_outputs(self):
        pipe = self.pipeline("scan")
        output = Path(pipe.settings.output)
        (output / "FLAC").mkdir(parents=True)
        (output / "FLAC" / "generated.flac").write_bytes(b"x")
        (output / "._Track.flac").touch()
        (output / ".Trashes").mkdir()
        (output / ".Trashes" / "Track.flac").touch()
        self.assertFalse(scan_folder(output, output))

    def staged_download(self, pipe, presets, source=None, observe=None):
        run = pipe.run_process
        def downloader(args, **kwargs):
            if str(args[0]) != str(pipe.settings.downloader):
                return run(args, **kwargs)
            folder = Path(args[args.index("-alac-save-folder") + 1])
            self.assertTrue(folder.is_relative_to(Path(pipe.settings.output) / ".staging" / pipe.id))
            dest = folder / "Disc 1" / self.track.name
            dest.parent.mkdir()
            shutil.copyfile(source or self.track, dest)
            dest.with_name("._" + dest.name).write_bytes(b"AppleDouble")
            shutil.copyfile(self.track.with_suffix(".lrc"), dest.with_suffix(".lrc"))
            if observe:
                observe()
            return 0, ""
        with patch.object(pipe, "run_process", side_effect=downloader), patch("music_core.service_status", return_value={10020: True, 20020: True}):
            pipe.download([{"url": "https://music.apple.com/us/song/id/41", "kind": "song"}], presets, prepared=True)

    def test_download_layout_matrix_and_verified_publication(self):
        for layout in FOLDER_LAYOUT_LABELS:
            for presets in ((), ("flac",), ("flac", "aac")):
                with self.subTest(layout=layout, presets=presets):
                    pipe = self.pipeline(layout)
                    pipe.settings.folder_layout = layout
                    root = Path(pipe.settings.output)
                    self.staged_download(pipe, presets, observe=lambda: self.assertEqual(scan_music_library(root), []))
                    self.assertEqual(pipe.downloads[0]["status"], "完成", pipe.downloads)
                    self.assertFalse((root / ".staging").exists())
                    self.assertEqual(len(pipe.results), max(1, len(presets)))
                    for result in pipe.results:
                        profile = {"alac": "ALAC", "flac": "FLAC", "aac": "AAC-LC 256k"}[result.preset]
                        base = root / profile if layout == "legacy_task" or len(presets) > 1 else root
                        album = {"artist_album": Path("测试艺人/测试专辑"), "flat_album": Path("测试艺人 - 测试专辑"),
                                 "flat": Path(), "legacy_task": Path(pipe.id, "001", "Disc 1")}[layout]
                        name = "测试标题" + Path(result.output).suffix if presets else self.track.name
                        target = base / album / name
                        self.assertEqual(Path(result.output), target)
                        self.assertTrue(target.is_file())
                        self.assertEqual(target.with_suffix(".lrc").read_bytes(), self.track.with_suffix(".lrc").read_bytes())
                    self.assertEqual(len(scan_music_library(root)), len(pipe.results))

    def test_download_preserves_collision_and_rejects_invalid_alac(self):
        pipe = self.pipeline("flat-conflict")
        pipe.settings.folder_layout = "flat"
        root = Path(pipe.settings.output)
        root.mkdir()
        existing = root / self.track.name
        existing.write_bytes(b"original")
        existing.with_suffix(".lrc").write_bytes(b"keep")
        self.staged_download(pipe, ())
        self.assertEqual(pipe.downloads[0]["status"], "完成")
        self.assertNotEqual(Path(pipe.results[0].output), existing)
        self.assertEqual(existing.read_bytes(), b"original")
        self.assertEqual(existing.with_suffix(".lrc").read_bytes(), b"keep")
        corrupt = self.base / "incomplete.m4a"
        corrupt.write_bytes(b"partial")
        for presets in ((), ("flac",)):
            failed = self.pipeline("invalid-download")
            self.staged_download(failed, presets, source=corrupt)
            self.assertEqual(failed.downloads[0]["status"], "失败")
            self.assertEqual(scan_music_library(failed.settings.output), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
