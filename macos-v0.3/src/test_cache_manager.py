import json
import os
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import cache_manager as cache
from cache_ui import StorageCard


class StorageCardTests(unittest.TestCase):
    def setUp(self):
        self.root = Mock()
        self.button = Mock()
        self.card = Mock(app=Mock(root=self.root, closing=False, current_page="settings"),
                         busy=False, buttons={"refreshCache": self.button})

    def test_startup_refresh_after_destroy(self):
        with patch.object(cache, "auto_prune_caches"):
            StorageCard.startup(self.card)
        delay, refresh = self.root.after.call_args.args
        self.assertEqual(delay, 250)
        self.root.winfo_exists.side_effect = [False, tk.TclError(), True]
        self.root.after.side_effect = tk.TclError()
        refresh()
        refresh()
        self.root.after.assert_called_once()
        refresh()
        self.card.run.assert_not_called()

    def test_run_with_destroyed_widgets(self):
        self.root.winfo_exists.side_effect = [False, tk.TclError(), True, True]
        StorageCard.run(self.card)
        StorageCard.run(self.card)
        self.card.note.set.assert_not_called()
        self.card.note.set.side_effect = [tk.TclError(), None]
        self.button.state.side_effect = tk.TclError()
        StorageCard.run(self.card)
        StorageCard.run(self.card)
        self.card.app.start_ui_worker.assert_not_called()
        self.assertFalse(self.card.busy)

    def test_thread_failure_enables_retry(self):
        self.card.app.start_ui_worker.side_effect = RuntimeError("thread limit")
        StorageCard.run(self.card)
        self.assertFalse(self.card.busy)
        self.button.state.assert_called_with(["!disabled"])
        self.assertIn("重试", self.card.note.set.call_args.args[0])

    def test_finish_after_destroy(self):
        StorageCard.run(self.card)
        delay, finish = self.root.after.call_args.args
        self.assertEqual(delay, 80)
        self.root.winfo_exists.side_effect = [False, tk.TclError(), True]
        self.root.after.side_effect = tk.TclError()
        finish()
        finish()
        self.root.after.assert_called_once()
        finish()
        self.card.note.set.assert_called_once()
        self.button.state.assert_called_once_with(["disabled"])
        self.assertFalse(self.card.busy)

    def test_cleanup_tracked_and_controls_return_after_exit_failed(self):
        StorageCard.run(self.card, "clearCache")
        self.card.app.start_ui_worker.assert_called_once()
        work, = self.card.app.start_ui_worker.call_args.args
        _, finish = self.root.after.call_args.args
        self.card.app.closing = True
        totals = {key: dict(bytes=0, protected=0) for key in cache.CATEGORIES}
        with (patch.object(cache, "prune_caches", return_value=dict(freed_bytes=cache.MB)) as prune,
              patch.object(cache, "inspect_caches", return_value=dict(by_category=totals))):
            work()
            prune.assert_called_once()
        finish()
        self.assertTrue(self.card.busy)
        self.root.after.assert_called_with(80, finish)
        self.card.app.closing = False
        finish()
        self.assertFalse(self.card.busy)
        self.assertIn("已释放 1.00 MB", self.card.note.set.call_args.args[0])
        self.button.state.assert_called_with(["!disabled"])


class CacheTests(unittest.TestCase):
    def setUp(self):
        # Match mac_runtime.ROOT and the physical path used by Finder.
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / "中文 工作台"
        self.temp = self.base / "temp"
        self.temp.mkdir()
        self.enterContext(patch.object(tempfile, "gettempdir", return_value=str(self.temp)))
        self.now = time.time()

    def write(self, name, data=b"data", days=0):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
        self.age(path, days)
        return path

    def age(self, path, days):
        stamp = self.now - days * cache.DAY
        os.utime(path, (stamp, stamp))

    def transaction(self, name, status, days=0):
        path = self.write(f"tag-backups/{name}/000-song.flac", b"track", days).parent
        if status:
            self.write(path / "manifest.json", json.dumps({
                "status": status, "originals": {"song.flac": {"backup": str(path / "000-song.flac")}}
            }).encode(), days)
        return path

    def prune(self, **kwargs):
        return cache.prune_caches(self.root, now=self.now, **kwargs)

    def test_exact_accounting(self):
        self.write(".cache/x", b"1")
        self.write("cache/sub/item", b"22")
        self.write("thumb-cache/a", b"333")
        self.write("service-runtime/cache/x", b"4444")
        self.write("logs/report.json", b"123")
        self.transaction("missing", None)
        self.write("Music/track.flac")
        result = cache.inspect_caches(self.root)
        self.assertEqual(result["total_bytes"], 18)
        self.assertEqual(result["by_category"], {
            "caches": {"bytes": 10, "files": 4, "protected": 0},
            "logs": {"bytes": 3, "files": 1, "protected": 0},
            "tag_backups": {"bytes": 5, "files": 1, "protected": 1}})

    def test_age_and_oldest_first(self):
        expired = self.write(".cache/expired", b"x", 31)
        older = self.write("cache/b", b"x" * cache.MB, 2)
        latest = self.write("thumb-cache/a", b"x" * cache.MB, 1)
        old_log = self.write("logs/job.log", b"old", 4)
        report = self.write("logs/job.json", b"x" * cache.MB, 1)
        result = self.prune(cache_max_mb=1, log_max_mb=1)
        self.assertEqual(result["freed_bytes"], cache.MB + 4)
        self.assertEqual(result["removed_files"], 3)
        self.assertEqual(result["remaining_bytes"], 2 * cache.MB)
        self.assertFalse(any(p.exists() for p in (expired, older, old_log)))
        self.assertTrue(latest.exists() and report.exists())

    def test_age_alone_and_exact_boundary(self):
        self.write("cache/old", days=31)
        self.write("cache/boundary", days=30)
        self.assertEqual(self.prune()["removed_files"], 1)
        self.assertTrue((self.root / "cache/boundary").exists())

    def test_force_respects_reserved_and_custom_outputs(self):
        keep = [self.write(p) for p in (
            "Music/x.flac", "settings.json", "config.yaml", "account-cred.json",
            "service-runtime/distro/disk", "service-runtime/service.json",
            ".mw-previous-123/x", "cache/.mw-previous-old/data", ".cache/settings.json",
            "cache/config.yaml", "cache/account-cred.json", "cache/Music/s.flac",
            "cache/图书馆/a.m4a", ".cache/导出/a.flac", "logs/job.json", "logs/song.flac")]
        item = self.write("thumb-cache/nested/x")
        result = self.prune(force_clear_caches=True, output_dir=self.root / "cache/图书馆",
                            transcode_output=".cache/导出")
        self.assertEqual(result["removed_files"], 1)
        self.assertFalse(item.parent.exists())
        self.assertTrue(all(p.read_bytes() == b"data" for p in keep))

    def test_backup_status_and_transaction_scope(self):
        task = "20260101-010101-aaaaaa/"
        keep = [self.transaction(task + "00000000000" + str(i) + "-x", status, 60)
                for i, status in enumerate(("pending", "rollback_incomplete", None, "unknown"))]
        keep.append(self.write("tag-backups/malformed/manifest.json", b"{", 60).parent)
        committed = self.transaction(task + "abc123abc123-ok", "committed", 60)
        rolled = self.transaction("old", "rolled_back", 60)
        recent = self.transaction("recent", "committed")
        self.assertEqual(self.prune(force_clear_caches=True)["removed_files"], 0)
        cache_file = self.write("cache/item", days=40)
        log = self.write("logs/job.log", days=35)
        result = self.prune(include_backups=True, backups_only=True)
        self.assertEqual((result["removed_files"], result["skipped_protected"]), (4, 5))
        self.assertFalse(committed.exists() or rolled.exists())
        self.assertTrue(all(p.exists() for p in [*keep, recent, cache_file, log]))
        self.prune(include_backups=True, backups_only=True, tag_backup_max_mb=0)
        self.assertFalse(recent.exists())
        self.assertTrue(all(p.exists() for p in keep))

    def test_status_change_after_scan(self):
        path = self.transaction("changed", "committed", 60)
        remove = cache._remove

        def change(unit, stats):
            self.write(path / "manifest.json", b'{"status":"pending"}')
            return remove(unit, stats)

        with patch.object(cache, "_remove", change):
            self.assertEqual(self.prune(include_backups=True)["removed_files"], 0)
        self.assertTrue((path / "000-song.flac").exists())

    def test_staging_and_previews(self):
        old = self.write("Music/.staging/20260101-010101-abcdef/001/download/song", days=3)
        live = self.write("Music/.staging/20260101-010102-abcdef/x", days=3)
        self.write(live.parent / ".mw-owner.pid", str(os.getpid()).encode(), 3)
        recent = self.write("Music/.staging/20260101-010103-abcdef/x")
        foreign = self.write("Music/.staging/my-album/song.flac", days=3)
        stale = self.write(self.temp / "mw-preview-orphan01/preview.wav", days=2)
        playing = self.write(self.temp / f"mw-preview-{os.getpid()}-abcdefgh/preview.wav", days=3)
        for folder in (old.parent, old.parents[1], old.parents[2], live.parent, stale.parent, playing.parent):
            self.age(folder, 2)
        self.write("logs/20260101-010101-abcdef.json", json.dumps({
            "id": old.parents[2].name, "stopped": False, "fatal": "",
            "downloads": [{"status": "完成", "folder": str(old.parent)}]
        }).encode())
        result = self.prune(force_clear_caches=True)
        self.assertEqual(result["removed_files"], 2)
        self.assertFalse(stale.exists() or old.exists())
        self.assertTrue(all(p.exists() for p in (recent, live, foreign, playing)))

    @patch.object(cache, "process_exited", new=lambda pid: pid == 12345)
    def test_only_manual_clear_can_remove_a_recent_abandoned_preview(self):
        dead = self.write(self.temp / "mw-preview-12345-abcd1234/preview.wav")
        keep = [self.write(self.temp / f"mw-preview-{prefix}abcd1234/preview.wav")
                for prefix in ("", "67890-", "0-")]
        self.assertEqual(cache.inspect_caches(self.root)["by_category"]["caches"]["protected"], 4)
        self.assertEqual(self.prune(cache_max_mb=0)["removed_files"], 0)
        self.assertTrue(dead.exists())
        self.assertEqual(self.prune(force_clear_caches=True)["removed_files"], 1)
        self.assertFalse(dead.parent.exists())
        self.assertTrue(all(p.exists() for p in keep))

    @patch.object(cache, "process_exited", new=lambda pid: pid == 12345)
    def test_recent_staging_needs_both_a_dead_owner_and_success_report(self):
        songs = []
        for i, (pid, status) in enumerate([(12345, "完成"), (None, "完成"), (12345, None),
                                           (12345, "失败"), (67890, "完成"), ("?", "完成")]):
            task = f"20260101-01010{i}-abcdef"
            song = self.write(f"Music/.staging/{task}/001/download/song.m4a")
            songs.append(song)
            if pid is not None:
                self.write(song.parents[2] / ".mw-owner.pid", str(pid).encode())
            if status:
                self.write(f"logs/{task}.json", json.dumps({
                    "id": task, "stopped": False, "fatal": "",
                    "downloads": [{"status": status, "folder": str(song.parent)}]
                }).encode())
        self.assertEqual(self.prune(cache_max_mb=0)["removed_files"], 0)
        self.assertEqual(self.prune(force_clear_caches=True)["removed_files"], 2)
        self.assertFalse(songs[0].parents[2].exists())
        self.assertTrue(all(p.exists() for p in songs[1:]))

    def test_preserve_recoverable_downloads_media_and_upgrade_stages(self):
        keep = [self.write(name, days=45) for name in (
            "cache/用户 音乐.flac", "thumb-cache/歌.lrc", ".cache/queue.sqlite3",
            "cache/.mwb-update-test/backup", self.temp / "mw-upgrade-abcdefgh/backup",
            self.temp / "mw-preview-external/record.wav", self.temp / "mw-preview-other/preview.wav")]
        for i, status in enumerate(("失败", "已取消", None)):
            task = f"20260101-01010{i}-abcdef"
            path = self.write(f"Music/.staging/{task}/001/download/recover.m4a", days=50)
            keep.append(path)
            for directory in path.parents[:3]:
                self.age(directory, 50)
            if status:
                self.write(f"logs/{task}.json", json.dumps({
                    "id": task, "stopped": False, "fatal": "",
                    "downloads": [{"status": status, "folder": str(path.parent)}]
                }).encode())
        for path in keep:
            self.age(path.parent, 35)
        self.prune(force_clear_caches=True, cache_max_mb=0)
        self.assertTrue(all(p.read_bytes() == b"data" for p in keep))

    def test_preserve_unlisted_backup_file_and_its_entire_transaction(self):
        folder = self.transaction("old", "committed", 60)
        self.write(folder / "extra.flac", days=60)
        self.assertEqual(self.prune(include_backups=True)["removed_files"], 0)
        self.assertTrue((folder / "manifest.json").is_file())
        self.assertTrue((folder / "000-song.flac").is_file())

    def test_only_paired_appledouble_metadata_is_excluded(self):
        header = bytes.fromhex("0005160700020000")
        folder = self.transaction("old", "committed", 60)
        metadata = self.write(folder / "._000-song.flac", header, days=60)
        stats = cache.inspect_caches(self.root)["by_category"]["tag_backups"]
        self.assertEqual((stats["files"], stats["protected"]), (2, 0))
        metadata.write_bytes(b"not metadata")
        self.assertEqual(self.prune(include_backups=True, tag_backup_max_mb=0)["removed_files"], 0)
        orphan = self.write("cache/._unpaired", header, days=60)
        self.prune(force_clear_caches=True)
        self.assertEqual(orphan.read_bytes(), header)

    def test_output_exclusion_normalizes_unicode_and_case(self):
        candidate = self.write("cache/Café/metadata.json", days=60)
        self.prune(force_clear_caches=True, output_dir="cache/CAFE\u0301")
        self.assertTrue(candidate.is_file())

    def test_junction_or_directory_link(self):
        outside = self.write(self.base / "outside/cache/data", days=90)
        links = [self.root / "cache/nested", self.root / "service-runtime",
                 self.root / "tag-backups/external"]
        for link in links:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(outside.parents[1], target_is_directory=True)
        self.assertEqual(cache.inspect_caches(self.root)["total_bytes"], 0)
        self.assertEqual(self.prune(force_clear_caches=True, include_backups=True)["removed_files"], 0)
        self.assertTrue(outside.exists())

    def test_file_symlink(self):
        outside = self.write(self.base / "target", days=90)
        link = self.root / "cache/link"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside)
        self.assertEqual(cache.inspect_caches(self.root)["total_bytes"], 0)
        self.prune(force_clear_caches=True)
        self.assertTrue(link.is_symlink() and outside.exists())

    def test_replaced_parent_before_unlink(self):
        path = self.write("cache/sub/file")
        outside = self.write(self.base / "foreign/file")
        remove = cache._remove

        def replace(unit, stats):
            link = path.parent
            link.rename(link.with_name("saved"))
            link.symlink_to(outside.parent, target_is_directory=True)
            return remove(unit, stats)

        with patch.object(cache, "_remove", replace):
            result = self.prune(force_clear_caches=True)
        self.assertEqual(result["freed_bytes"], 0)
        self.assertEqual(outside.read_bytes(), b"data")

    def test_preview_grace_and_lock(self):
        recent = self.write("mw-preview-recent01/preview.wav", days=1)
        locked = self.write("mw-preview-task0001/preview.wav", days=3)
        self.write(locked.parent / ".lock", days=3)
        self.age(locked.parent, 3)
        self.age(recent.parent, 1)
        self.assertEqual(self.prune(force_clear_caches=True)["removed_files"], 0)
        self.assertTrue(locked.exists() and recent.exists())

    def test_no_cleanup_under_rollback_root(self):
        root = self.root / ".mw-previous-123"
        protected = self.write(root / "cache/item", days=99)
        self.assertEqual(cache.prune_caches(root, force_clear_caches=True)["removed_files"], 0)
        self.assertTrue(protected.exists())

    def test_image_lru(self):
        images = cache.ImageCache()
        for i in range(500):
            images[i] = object()
        self.assertEqual(len(images), 256)
        images.get(244)
        images[500] = None
        self.assertIn(244, images)
        self.assertNotIn(245, images)
        small = cache.ImageCache(2)
        small[1] = small[2] = None
        small[1] = "image"
        small[3] = "third"
        self.assertEqual(list(small), [1, 3])

    def test_settings_compatibility_and_offline_worker(self):
        import music_core
        import music_app
        config = self.write("settings.json", b"{}")
        with patch.object(music_core, "CONFIG", config), patch.object(music_app.MusicApp, "open_service") as start, \
                patch.object(music_core, "service_status") as probe, patch.object(music_app, "service_status") as ui:
            settings = music_core.Settings.load()
            self.assertEqual((settings.cache_max_mb, settings.log_max_mb, settings.tag_backup_max_mb,
                              settings.cache_max_age_days), (256, 64, 512, 30))
            settings.cache_max_mb = 128
            settings.cache_max_age_days = 2
            settings.save()
            self.assertEqual(music_core.Settings.load().cache_max_mb, 128)
            expired = self.write(".cache/x", days=3)
            cache.inspect_caches(self.root)
            worker = cache.auto_prune_caches(self.root, settings)
            self.assertTrue(worker.daemon)
            worker.join(5)
            self.assertFalse(worker.is_alive() or expired.exists())
            for call in (start, probe, ui):
                call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
