import json
import os
from pathlib import Path
import subprocess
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

    @patch("cache_ui.threading.Thread")
    def test_run_with_destroyed_widgets(self, thread):
        self.root.winfo_exists.side_effect = [False, tk.TclError(), True, True]
        StorageCard.run(self.card)
        StorageCard.run(self.card)
        self.card.note.set.assert_not_called()
        self.card.note.set.side_effect = [tk.TclError(), None]
        self.button.state.side_effect = tk.TclError()
        StorageCard.run(self.card)
        StorageCard.run(self.card)
        thread.assert_not_called()
        self.assertFalse(self.card.busy)

    @patch("cache_ui.threading.Thread")
    def test_finish_after_destroy(self, thread):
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


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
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
            self.write(path / "manifest.json", json.dumps({"status": status}).encode(), days)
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
        stale = self.write(self.temp / "mw-preview-orphan/preview.wav", days=2)
        playing = self.write(self.temp / f"mw-preview-{os.getpid()}-abcdefgh/preview.wav", days=3)
        for folder in (old.parent, old.parents[1], old.parents[2], live.parent, stale.parent, playing.parent):
            self.age(folder, 2)
        result = self.prune(force_clear_caches=True)
        self.assertEqual(result["removed_files"], 2)
        self.assertFalse(stale.exists() or old.exists())
        self.assertTrue(all(p.exists() for p in (recent, live, foreign, playing)))

    def assert_recent_protected(self, *paths):
        stats = cache.inspect_caches(self.root)["by_category"]["caches"]
        self.assertEqual(stats["protected"], len(paths))
        result = self.prune(cache_max_mb=0, force_clear_caches=False)
        self.assertEqual(result["skipped_protected"], len(paths))
        self.assertTrue(all(path.exists() for path in paths))

    @patch.object(cache, "_exited", new=lambda pid: pid == 12345)
    def test_recent_dead_preview(self):
        preview = self.write(self.temp / "mw-preview-12345-abcd1234/preview.wav")
        self.assert_recent_protected(preview)
        self.prune(force_clear_caches=True)
        self.assertFalse(preview.parent.exists())

    def test_recent_live_preview(self):
        preview = self.write(self.temp / f"mw-preview-{os.getpid()}-abcd1234/preview.wav")
        self.assertEqual(self.prune(force_clear_caches=True)["skipped_protected"], 1)
        self.assertTrue(preview.exists())

    @patch.object(cache, "_exited", new=lambda pid: pid == 12345)
    def test_recent_dead_registered_update_stage(self):
        stage = self.temp / "mw-upgrade-abcd1234"
        record = dict(path=str(stage), pid=12345, recovery=True, token="a" * 32)
        self.write(self.temp / "MusicWorkbench/updater-stages.json", json.dumps([record]).encode())
        self.write(stage / ".mw-stage.json", json.dumps(record).encode())
        exe = self.write(stage / "MusicWorkbench/MusicWorkbench.exe")
        self.assert_recent_protected(exe)
        self.prune(force_clear_caches=True)
        self.assertFalse(stage.exists())

    @patch.object(cache, "_exited", new=lambda pid: pid == 12345)
    def test_recent_staging_requires_dead_pid(self):
        dead = self.write("Music/.staging/20260101-010101-abcdef/song")
        self.write(dead.parent / ".mw-owner.pid", b"12345")
        unknown = self.write("Music/.staging/20260101-010102-abcdef/song")
        self.assert_recent_protected(dead, unknown)
        self.prune(force_clear_caches=True)
        self.assertFalse(dead.parent.exists())
        self.assertTrue(unknown.exists())

    def test_only_registered_inactive_update_stage(self):
        stage = self.temp / "mw-upgrade-abcdefgh"
        record = dict(path=str(stage), pid=os.getpid(), recovery=True, token="a" * 32)
        self.write(self.temp / "MusicWorkbench/updater-stages.json", json.dumps([record]).encode())
        self.write(stage / ".mw-stage.json", json.dumps(record).encode(), 4)
        exe = self.write(stage / "MusicWorkbench/MusicWorkbench.exe", days=4)
        foreign = self.write(self.temp / "mw-upgrade-12345678/user", days=4)
        for folder in (exe.parent, stage, foreign.parent):
            self.age(folder, 4)
        self.assertEqual(self.prune(force_clear_caches=True)["removed_files"], 0)
        with patch.object(cache, "_exited", return_value=True):
            self.assertEqual(self.prune(force_clear_caches=True)["removed_files"], 2)
        self.assertFalse(stage.exists())
        self.assertTrue(foreign.exists())

    def test_junction_or_directory_link(self):
        outside = self.write(self.base / "outside/cache/data", days=90)
        links = [self.root / "cache/nested", self.root / "service-runtime",
                 self.root / "tag-backups/external"]
        for link in links:
            link.parent.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", link, outside.parents[1]],
                               check=True, capture_output=True)
                self.addCleanup(link.rmdir)
            else:
                link.symlink_to(outside.parents[1], target_is_directory=True)
        self.assertEqual(cache.inspect_caches(self.root)["total_bytes"], 0)
        self.assertEqual(self.prune(force_clear_caches=True, include_backups=True)["removed_files"], 0)
        self.assertTrue(outside.exists())

    def test_file_symlink(self):
        outside = self.write(self.base / "target", days=90)
        link = self.root / "cache/link"
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(outside)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows file symlink privilege unavailable")
            raise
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
            if os.name == "nt":
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", link, outside.parent],
                               check=True, capture_output=True)
                self.addCleanup(link.rmdir)
            else:
                link.symlink_to(outside.parent, target_is_directory=True)
            return remove(unit, stats)

        with patch.object(cache, "_remove", replace):
            result = self.prune(force_clear_caches=True)
        self.assertEqual(result["freed_bytes"], 0)
        self.assertEqual(outside.read_bytes(), b"data")

    def test_preview_grace_and_lock(self):
        recent = self.write("mw-preview-recent/preview.wav", days=1)
        locked = self.write("mw-preview-task/preview.wav", days=3)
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
