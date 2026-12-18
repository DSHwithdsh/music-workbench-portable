"""Regression checks for the native v0.3 GUI and its explicit download actions."""
from pathlib import Path
import queue
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from apple_music_ui import AppleMusicApp
from freac_engine import save_custom_preset
from mac_theme import apply_appearance
from mac_ui_acceptance import exterior_evidence, row_colors
from music_core import AUTOMATION_OPTIONS, Settings
from music_tags_ui import TagPanel


class TagFolderTests(unittest.TestCase):
    def test_skip_hidden_folder_entries_but_respect_user_selected_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            song, sidecar = folder / "歌曲.flac", folder / "._歌曲.flac"
            song.touch()
            sidecar.touch()
            trash = folder / ".Trashes"
            trash.mkdir()
            (trash / "旧歌.flac").touch()
            panel = Mock(events=queue.Queue())
            panel.app.start_ui_worker.side_effect = lambda work: work()
            panel.stop.is_set.return_value = False
            with patch("music_tags_ui.read_track", side_effect=lambda p: p) as read:
                TagPanel.load_paths(panel, [], folder=folder)
                kind, (paths, errors, auto_match, scan_root) = panel.events.get(timeout=10)
                self.assertEqual((kind, paths, errors), ("loaded", [song], []))
                self.assertEqual((auto_match, scan_root), (False, folder))
                read.assert_called_once_with(song)
                TagPanel.load_paths(panel, [sidecar])
                kind, (paths, errors, auto_match, scan_root) = panel.events.get(timeout=10)
                self.assertEqual((kind, paths, errors), ("loaded", [sidecar], []))
                self.assertEqual((auto_match, scan_root), (False, None))


class MacWindowTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = Settings(output=str(self.folder), auto_open_service_on_startup=True)
        self.enterContext(patch.object(Settings, "load", return_value=self.settings))
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.close_window)

    def close_window(self):
        for after_id in self.root.tk.call("after", "info"):
            self.root.tk.call("after", "cancel", after_id)
        self.root.destroy()

    def test_screenshot_contrast_requires_repeated_legible_ink_within_the_cell(self):
        picture = tk.PhotoImage(master=self.root, width=24, height=12)
        rect = [1, 1, 22, 11]
        picture.put("#ffffff", to=(0, 0, 24, 12))
        picture.put("#cccccc", to=(4, 3, 9, 9))
        picture.put("#000000", to=(10, 3, 11, 4))  # A single outlier cannot qualify faint text.
        with self.assertRaises(AssertionError):
            row_colors(picture, rect)
        for base, ink, expected in (("#ffffff", "#000000", (255, 255, 255)),
                                    ("#000000", "#ffffff", (0, 0, 0))):
            with self.subTest(base=base):
                picture.put(base, to=(0, 0, 24, 12))
                picture.put(ink, to=(6, 3, 10, 9))
                evidence = row_colors(picture, rect)
                self.assertEqual(evidence["background"], expected)
                self.assertEqual(evidence["contrast"], 21)

    def test_screenshot_exterior_catches_old_button_bands_in_both_appearances(self):
        picture = tk.PhotoImage(master=self.root, width=80, height=40)
        root = Mock(master=None)
        parent = Mock(master=root)
        button = Mock(master=parent)
        root.winfo_width.return_value, root.winfo_height.return_value = 80, 40
        root.winfo_rootx.return_value = root.winfo_rooty.return_value = 0
        root.winfo_containing.return_value = parent
        button.winfo_rootx.return_value = button.winfo_rooty.return_value = 5
        button.winfo_width.return_value, button.winfo_height.return_value = 70, 30
        button.cget.side_effect = {"text": "下载整张专辑", "style": "panel.Accent.TButton"}.__getitem__
        button.instate.return_value = True
        for background, stale in (("#f4f4f7", "#b3194d"), ("#2a2a2e", "#ac2450")):
            with self.subTest(background=background):
                picture.put(background, to=(0, 0, 80, 40))
                picture.put(stale, to=(5, 5, 75, 35))
                picture.put("#767676", to=(7, 12, 73, 28))
                args = (root, picture, {"content_size": [80, 40]}, "appkit", button)
                with self.assertRaises(AssertionError):
                    exterior_evidence(*args)
                picture.put(background, to=(5, 5, 75, 12))
                picture.put(background, to=(5, 28, 75, 35))
                evidence = exterior_evidence(*args)
                self.assertTrue(all(edge["delta"] == 0 for edge in evidence["exterior"]))

    def test_update_prompt_user_choices_and_manual_override(self):
        from tkinter import ttk
        import mac_update_ui
        self.enterContext(patch.object(mac_update_ui, "ROOT", self.folder))
        self.enterContext(patch("apple_music_ui.ROOT", self.folder))
        app = AppleMusicApp(self.root, interactive=False)
        result = dict(status="update_available", latest="v0.4.0+macos", entry={"fixture": True},
                      notes="测试更新内容", url="https://github.com/")
        app.automatic_check = True
        app.release_checked(result)
        def buttons():
            return {b["text"]: b for f in app.update_window.winfo_children()
                    for b in f.winfo_children() if isinstance(b, ttk.Button)}
        self.assertEqual(set(buttons()), {"立即更新", "稍后提醒", "跳过此版本"})
        with patch.object(app, "start_ui_worker") as start:
            app.busy = True
            buttons()["立即更新"].invoke()
            start.assert_not_called()
            app.busy = False
            buttons()["跳过此版本"].invoke()
        app.release_checked(result)
        self.assertFalse(app.update_window.winfo_exists())
        app.automatic_check = False
        app.release_checked(result)
        buttons()["稍后提醒"].invoke()
        self.assertFalse(mac_update_ui.reminder(self.folder, result["latest"]))
        (self.folder / ".release-notices/no-auto-check").touch()
        with patch.object(app, "check_updates") as check:
            app.startup_update_check()
            check.assert_not_called()

    def test_startup_page_navigation_and_timers_never_probe_or_launch_service(self):
        guards = [self.enterContext(patch(name)) for name in
                  ("music_app.service_status", "apple_music_ui.service_status", "mac_docker_setup.prepare_docker",
                   "mac_runtime.launch_service", "mac_service.prepare")]
        update = self.enterContext(patch.object(AppleMusicApp, "check_updates"))
        self.enterContext(patch.object(AppleMusicApp, "load_recent"))
        self.enterContext(patch("music_library_ui.LibraryBrowser.refresh"))
        app = AppleMusicApp(self.root)
        self.assertTrue(app.settings.auto_open_service_on_startup)
        for key in app.pages:
            app.show_page(key)
            self.root.update()
        done = tk.BooleanVar(self.root)
        self.root.after(1400, lambda: done.set(True))
        self.root.wait_variable(done)
        update.assert_called_once()
        for guard in guards:
            guard.assert_not_called()
        self.assertEqual(app.service.get(), "等待检查")
        self.assertEqual(set(app.automation_vars), set(AUTOMATION_OPTIONS))
        self.assertEqual(len(app.service_checkboxes), 2)
        guards[0].return_value = {10020: True, 20020: True}
        app.refresh_service()
        guards[0].assert_called_once()
        self.assertIn("已就绪", app.service.get())
        self.assertIn("已就绪", app.service_log.get("1.0", "end"))

    def test_navigation_and_table_headers_follow_the_page_layout(self):
        app = AppleMusicApp(self.root, interactive=False)
        self.assertEqual(set(app.nav_icons), set(app.pages))
        for key, button in app.nav_buttons.items():
            button.invoke()
            self.assertEqual(app.current_page, key)
            self.assertEqual(str(button["bg"]), str(app.nav_icons[key]["bg"]))
        for table, alignments in (
            (app.library.tree, {"title": "w", "duration": "e", "quality": "center"}),
            (app.queue_tree, {"title": "w", "progress": "e", "status": "center"}),
            (app.tree, {"file": "w", "preset": "center", "status": "center"}),
            (app.cue_tree, {"number": "center", "start": "e", "duration": "e"}),
        ):
            for column, anchor in alignments.items():
                with self.subTest(column=column):
                    self.assertEqual(str(table.column(column, "anchor")), anchor)
                    self.assertEqual(str(table.heading(column, "anchor")), anchor)

    def test_service_status_text_and_symbol_follow_each_state_and_appearance(self):
        app = AppleMusicApp(self.root, interactive=False)
        self.assertEqual(app.service_state, "unknown")
        self.assertIn("等待检查", app.service.get())
        self.assertEqual(str(app.service_status_label["textvariable"]), str(app.service))
        for readings, state, words, symbol, role in (
            ((False, False), "offline", "尚未启动", "○", "muted"),
            ((True, False), "partial", "一个端口", "!", "warning"),
            ((False, True), "partial", "一个端口", "!", "warning"),
            ((True, True), "ready", "已就绪", "✓", "success"),
            ((False, False), "offline", "尚未启动", "○", "muted"),
        ):
            ports = dict(zip((10020, 20020), readings))
            app.show_service_ports(ports)
            with self.subTest(state=state, ports=readings):
                self.assertEqual(app.service_state, state)
                self.assertEqual(app.service_port_state, ports)
                self.assertIn(words, app.service.get())
                self.assertEqual(app.service_dot.cget("text"), symbol)
                for dark, contrast in ((False, False), (True, False), (True, True), (False, True)):
                    apply_appearance(app, dark, contrast)
                    app.show_page("queue")
                    app.show_page("discover")
                    self.root.update_idletasks()
                    for widget in (app.service_dot, app.service_status_label):
                        style = widget.cget("style")
                        actual = widget.cget("foreground") or app.content_style.lookup(style, "foreground")
                        self.assertEqual(self.root.winfo_rgb(actual), self.root.winfo_rgb(app.ui_colors[role]))

    def test_ready_status_during_download_can_be_viewed_without_touching_the_task(self):
        app = AppleMusicApp(self.root)
        ports = {10020: True, 20020: True}
        app.show_service_ports(ports)
        pipeline = app.pipeline = Mock()
        app.busy = True
        app.set_controls(False)
        self.assertTrue(app.download_button.instate(["disabled"]))
        self.assertFalse(app.service_button.instate(["disabled"]))
        self.assertIn("状态", app.service_button.cget("text"))
        with (patch("mac_service_window.show_status") as show, patch("music_app.service_status") as probe,
              patch("mac_service.prepare") as prepare, patch("mac_runtime.launch_service") as launch):
            app.service_button.invoke()
            show.assert_called_once_with(self.root, port_state=ports)
            for guard in (probe, prepare, launch):
                guard.assert_not_called()
        self.assertTrue(app.busy)
        self.assertIs(app.pipeline, pipeline)
        pipeline.stop.set.assert_not_called()

    def test_download_wait_updates_the_sidebar_only_after_confirmed_readiness(self):
        app = AppleMusicApp(self.root, interactive=False)
        item = {"url": "https://music.apple.com/gb/album/example/100?i=101"}
        for ready in (False, True):
            with self.subTest(ready=ready):
                app.show_service_ports({10020: False, 20020: False})
                pipe = Mock(settings=self.settings)
                pipe.wait_for_service.return_value = ready
                app.download_request = pipe, (), [item]
                with patch.object(app, "start") as start, patch("music_app.service_status") as probe:
                    app.download_ready(wait=True)
                    work = start.call_args.args[1]
                    work(pipe)
                    self.assertEqual(app.service_state, "offline")
                    app.poll()
                    probe.assert_not_called()
                if ready:
                    pipe.download.assert_called_once_with([item], (), prepared=True)
                    self.assertEqual(app.service_state, "ready")
                    self.assertEqual(app.service_dot.cget("text"), "✓")
                else:
                    pipe.download.assert_not_called()
                    self.assertEqual(app.service_state, "offline")

    def test_only_a_confirmed_owned_service_stop_turns_the_sidebar_offline(self):
        app = AppleMusicApp(self.root, interactive=False)
        pipe = Mock()
        for owned, stopped in ((False, False), (True, False), (True, True)):
            with self.subTest(owned=owned, stopped=stopped):
                app.show_service_ports({10020: True, 20020: True})
                app.service_started_by_app = owned
                session = self.folder / "session" if owned else None
                app.service_session = session
                with patch("mac_service.stop_session", return_value=stopped) as stop, patch("music_app.service_status") as probe:
                    app.close_download_service(pipe)
                    self.assertEqual(app.service_state, "ready")
                    app.poll()
                    probe.assert_not_called()
                if owned:
                    stop.assert_called_once_with(session)
                else:
                    stop.assert_not_called()
                self.assertEqual(app.service_state, "offline" if stopped else "ready")
                self.assertEqual(app.service_dot.cget("text"), "○" if stopped else "✓")

    def test_compact_catalog_duration_and_output_presets_remain_visible(self):
        # The legacy layout remains the fallback on systems without Liquid Glass.
        # Native table and radio geometry is exercised by the installed GUI test.
        with patch("apple_music_ui.mac_glass.install"):
            app = AppleMusicApp(self.root, interactive=False)
        tree = app.catalog_tree
        row = tree.insert("", "end", values=("1", "曲名", "艺人", "专辑", "03:56"))
        self.root.minsize(800, 550)
        self.root.deiconify()
        for width in (1004, 1220, 900, 1004):
            self.root.geometry(f"{width}x700")
            self.root.update()
            x, _, time_width, _ = tree.bbox(row, "time")
            self.assertGreater(time_width, 0)
            self.assertLessEqual(x + time_width, tree.winfo_width())
            self.assertEqual(str(tree.heading("time", "anchor")), "e")
            for button in (*app.preset_buttons, app.output_library_button):
                self.assertTrue(button.winfo_ismapped())
                self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
        # A manual trade between two column widths should survive a new layout pass.
        artist_width = tree.column("artist", "width") + 10
        tree.column("title", width=tree.column("title", "width") - 10)
        tree.column("artist", width=artist_width)
        self.root.update()
        app.fit_catalog_columns()
        self.assertEqual(tree.column("artist", "width"), artist_width)
        name = "车载无损归档" * 8
        save_custom_preset(app.settings, name, "aac_256")
        app.refresh_profiles()
        self.root.update()
        active = app.preset_buttons[-1]
        self.assertIn(name, app.active_output.get())
        self.assertEqual(int(active.grid_info()["row"]), 1)
        self.assertGreaterEqual(active.winfo_width(), active.winfo_reqwidth())
        self.assertGreaterEqual(active.winfo_rooty(), app.output_library_button.winfo_rooty()
                                + app.output_library_button.winfo_height())

    def test_queue_context_retry_and_finder_reveal(self):
        app = AppleMusicApp(self.root, interactive=False)
        app.show_page("queue")
        item = "https://music.apple.com/gb/album/example/100?i=101"
        output = self.folder / "歌曲 Sample.m4a"
        output.touch()
        app.update_queue_row({"url": item, "status": "完成", "output": str(output)})
        app.queue_tree.selection_set(item)
        app.queue_tree.focus(item)
        with patch("music_app.subprocess.Popen") as opened:
            app.queue_menu.invoke("打开所在文件夹（定位文件）")
        opened.assert_called_once_with(["/usr/bin/open", "-R", str(output.resolve())])
        app.update_queue_row({"url": item, "status": "失败"})
        with patch.object(app, "start_download") as start:
            app.queue_menu.invoke("仅重试此失败项")
            start.assert_called_once_with([item], retry=True)

    def test_prepared_download_checks_only_pending_work_and_keeps_cancelled_rows(self):
        app = AppleMusicApp(self.root, interactive=False)
        url = "https://music.apple.com/gb/album/example/100?i=101"
        item = {"url": url, "title": "Track", "status": "等待中"}
        pipe = Mock(settings=self.settings)
        with patch("apple_music_ui.service_status") as ports, patch.object(app, "start"):
            app.prepared_download((pipe, (), [item], [], [url]))
            ports.assert_not_called()
        missing = {10020: False, 20020: False}
        with patch("apple_music_ui.service_status", return_value=missing), patch.object(app, "open_service", return_value=False) as opened:
            app.prepared_download((pipe, (), [item], [item], [url]))
            opened.assert_called_once_with(require_confirmation=True)
        self.assertFalse(app.preparing_download)
        self.assertIsNone(app.download_request)
        self.assertEqual(app.queue_rows[url]["status"], "已取消")
        with patch("apple_music_ui.service_status", return_value=dict.fromkeys(missing, True)) as checked, \
                patch.object(app, "open_service") as opened, patch.object(app, "start") as start:
            app.prepared_download((pipe, (), [item], [item], [url]))
            checked.assert_called_once()
            self.assertEqual(app.service_state, "ready")
            self.assertEqual(app.service_dot.cget("text"), "✓")
            opened.assert_not_called()
            work = start.call_args.args[1]
            work(pipe)
            pipe.download.assert_called_once_with([item], (), prepared=True)

    def test_code_submission_targets_own_session_and_keeps_code_out_of_log(self):
        app = AppleMusicApp(self.root, interactive=False)
        with patch("apple_music_ui.simpledialog.askstring") as ask, patch("apple_music_ui.messagebox.showinfo"):
            app.quick_code()
            ask.assert_not_called()
        receipt = self.folder / "session"
        receipt.touch()
        app.service_started_by_app = True
        app.service_session = receipt
        with patch("apple_music_ui.simpledialog.askstring", side_effect=["１２３４５６", "123456"]), \
                patch("mac_service.pending_verification_prompt", return_value=(1, 2, 3)), \
                patch("apple_music_ui.service_status", return_value={10020: False, 20020: False}), \
                patch("apple_music_ui.messagebox.showerror") as error, patch("mac_service.send_verification_code") as send:
            app.quick_code()
            error.assert_called_once()
            send.assert_not_called()
            app.quick_code()
            send.assert_called_once_with(receipt, "123456", expected_prompt=(1, 2, 3))
        self.assertNotIn("123456", app.service_log.get("1.0", "end"))

    def test_owned_prompt_notifies_without_opening_dialog_or_stopping_terminal(self):
        app = AppleMusicApp(self.root, interactive=False)
        receipt = self.folder / "launch-test"
        receipt.touch()
        receipt.with_suffix(".command").touch()
        app.service_started_by_app = True
        app.service_session = receipt
        with (patch.object(self.root, "after") as after, patch("mac_service.pending_verification_prompt") as prompt,
              patch("apple_music_ui.service_status") as ports, patch("apple_music_ui.simpledialog.askstring", return_value=None) as ask,
              patch("mac_service.send_verification_code") as send, patch("mac_service.stop_session") as stop):
            prompt.return_value = None
            app.watch_otp_prompt(receipt)
            ports.assert_not_called()
            prompt.return_value = (1, 2, 3)
            ports.return_value = {10020: False, 20020: False}
            app.watch_otp_prompt(receipt)
            app.watch_otp_prompt(receipt)
            ask.assert_not_called()
            self.assertIn('发送验证码', app.phase.get())
            self.assertTrue(app.service_started_by_app)
            prompt.return_value = (1, 3, 4)
            ports.return_value = {10020: True, 20020: True}
            app.watch_otp_prompt(receipt)
            ask.assert_not_called()
            send.assert_not_called()
            stop.assert_not_called()
            receipt.unlink()
            after.reset_mock()
            app.watch_otp_prompt(receipt)
            after.assert_not_called()


if __name__ == "__main__":
    unittest.main()
