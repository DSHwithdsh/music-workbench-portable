"""Headless controller regressions. No Tk root, service, network or system events."""
import queue
import threading
import unittest
from unittest.mock import Mock, patch

from apple_music_ui import AppleMusicApp
from music_core import STOP_LABELS, status_tags

A, B = [f"https://music.apple.com/cn/song/demo/{i}" for i in (123, 456)]


class CompletionSummaryTests(unittest.TestCase):
    def test_outputs_and_links_counted_separately(self):
        from music_app import completion_summary
        report = {'results': [{'status': s} for s in ('完成', '已验证并跳过', '已取消', '待归档')],
                  'downloads': [{'status': '失败'}, {'status': '已跳过'}]}
        self.assertEqual(completion_summary(report), '任务结束 · 输出文件 4（完成 1、跳过 1、取消 1、需检查 1） · 下载链接 2（跳过 1、失败 1）')

    def test_fatal_summary_preserves_partial_counts_and_stop_state(self):
        from music_app import completion_summary
        report = {'fatal': 'fixture error', 'downloads': [{'status': '失败'}]}
        self.assertEqual(completion_summary(report), '任务未完成 · 下载链接 1（失败 1）')
        self.assertEqual(completion_summary(dict(report, stopped=True)), '已停止，且发生错误 · 下载链接 1（失败 1）')
        self.assertEqual(completion_summary({'fatal': 'fixture error'}), '任务未完成 · 没有输出记录')

    def test_stopped_before_first_output(self):
        from music_app import completion_summary
        self.assertEqual(completion_summary({'stopped': True}), '已停止 · 没有输出记录')


class Draft:
    def __init__(self, text):
        self.text = text
        self.boundaries = []

    def edit_separator(self):
        self.boundaries.append(self.text)

    def get(self, *_):
        return self.text

    def insert(self, index, text):
        assert index == 'end-1c'
        self.text += text


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.app = a = AppleMusicApp.__new__(AppleMusicApp)
        a.events, a.catalog_events = queue.Queue(), queue.Queue()
        a.catalog_items, a.catalog_by_url, a.queue_rows, a.row_results = {}, {}, {}, {}
        a.preparation_pipe = a.catalog_request_key = a.native_glass = None
        from cache_manager import ImageCache
        a.art_cache = ImageCache(2)
        a.art_key = None
        a.art_timer = a.preview_timer = None
        a.closing = a.busy = a.preparing_download = False
        a.interactive = True
        a.current_item, a.current_url, a.catalog_mode = {}, A, 'playlist'
        a.art_generation = a.catalog_generation = a.catalog_revision = 0
        a.links = Draft('')
        for name in ('root phase catalog_note album_kind album_title album_artist album_detail album_download_button '
                     'track_download_button stop_button catalog_tree reset_cover start_ui_worker queue_tabs show_page '
                     'update_queue_row set_controls read_settings get_presets append_log progress tree').split():
            setattr(a, name, Mock())
        a.catalog_tree.get_children.return_value = []
        a.query, a.catalog_country, a.search_type = Mock(), Mock(), Mock()
        a.query.get.return_value, a.catalog_country.get.return_value, a.search_type.get.return_value = A, 'cn', '综合'

    def test_log_disk_error_during_service_cleanup_still_finishes(self):
        from music_app import MusicApp
        from music_core import Pipeline, Settings
        a = self.app
        a.tree.get_children.return_value = ()
        a.start_ui_worker.side_effect = lambda work, **kwargs: work()
        a.close_download_service = Mock(side_effect=OSError("password=fixture-secret"))
        pipe = Pipeline(Settings())
        with patch.object(pipe, "log", side_effect=OSError("disk full")):
            MusicApp.start(a, Mock(auto_close_service_after_download=True), Mock(side_effect=TimeoutError("超时")),
                           downloading=True, pipeline=pipe)
        events = list(a.events.queue)
        self.assertEqual(events[-1][0], "done")
        self.assertIn("超时", events[-1][1]["fatal"])
        self.assertNotIn("fixture-secret", str(events))

    def test_discovery_appends_once_preserves_draft_and_executes_only_selection(self):
        a = self.app
        a.links = Draft(f'  未写完的草稿\n{A}  ')
        with patch.object(a, 'start_download') as start:
            a.queue_links([A, B, B]); a.queue_links([B]); a.queue_links([])
            self.assertEqual(a.links.text, f'  未写完的草稿\n{A}  \n{B}')
            self.assertEqual(a.links.boundaries, [f'  未写完的草稿\n{A}  ', a.links.text])
            self.assertEqual([c.args[0] for c in start.call_args_list], [[A, B], [B]])
            a.busy = True
            a.queue_links([A]); self.assertEqual(start.call_count, 2)

    def test_empty_explicit_request_does_not_fall_back_to_editor(self):
        self.app.links = Draft(A)
        self.app.start_download([])
        self.app.read_settings.assert_not_called()

    def test_catalog_can_retry_same_query_after_worker_start_failure(self):
        a = self.app
        a.query.get.return_value = 'fixture query'
        a.start_ui_worker.side_effect = [RuntimeError('fixture: thread did not start'), None]
        with patch('apple_music_ui.lookup') as lookup:
            a.search_catalog()
            self.assertIsNone(a.catalog_request_key)
            self.assertIn('搜索未启动，可稍后重试', a.catalog_note.set.call_args.args[0])
            a.search_catalog()
            self.assertIsNotNone(a.catalog_request_key)
            self.assertEqual(a.start_ui_worker.call_count, 2)
            a.search_catalog()
            self.assertEqual(a.start_ui_worker.call_count, 2)
            lookup.assert_not_called()

    def test_catalog_error_only_appends_fallback_no_download(self):
        a = self.app
        a.links = Draft(f'[保留的 草稿]({A})\n')
        with patch.object(a, 'start_download') as start:
            for url in (B, B, A):
                a.handle_catalog_event('catalog_error', 0, ('测试', url))
            self.assertEqual(a.links.text, f'[保留的 草稿]({A})\n{B}')
            start.assert_not_called()

    def test_same_inflight_query_coalesced_changed_query_discards_old_art_and_results(self):
        a = self.app
        a.catalog_items['i'] = {'trackId': 123}; a.search_catalog(); a.search_catalog()
        self.assertEqual(a.start_ui_worker.call_count, 1)
        self.assertEqual((a.catalog_items, a.current_item, a.current_url), ({}, None, ''))
        a.query.get.return_value = B
        a.search_catalog()
        self.assertEqual(a.start_ui_worker.call_count, 2)
        with patch.object(a, 'render_catalog') as render:
            a.handle_catalog_event('catalog', 1, 'old'); a.handle_catalog_event('catalog_error', 1, ('测试', A))
            a.native_cover = None; a.handle_catalog_event('art', 1, (b'old', None))
            self.assertIsNone(a.native_cover); self.assertEqual(a.links.text, '')
            self.assertEqual(a.catalog_request_key[0], B); render.assert_not_called()
            a.handle_catalog_event('catalog', 2, 'new'); render.assert_called_once_with('new')
            self.assertIsNone(a.catalog_request_key)
        a.search_catalog(); self.assertEqual(a.start_ui_worker.call_count, 3)

    def test_pausing_log_scroll_keeps_recording_and_copy_uses_visible_buffer(self):
        from music_app import MusicApp
        a = self.app
        a.log_view, a.log_scroll_button, a.copy_lines = Mock(), Mock(), Mock()
        a.log_scroll_paused = False
        a.log_view.index.return_value = '12.0'
        a.toggle_log_scroll()
        with patch('music_app.datetime') as clock:
            clock.now.return_value.strftime.return_value = '08:09:10'
            MusicApp.append_log(a, '任务继续运行\n稍后刷新')
        a.log_view.insert.assert_called_once_with('end', '[08:09:10] 任务继续运行\n[08:09:10] 稍后刷新\n')
        a.log_view.see.assert_not_called()
        a.log_view.configure.assert_called_with(state='disabled')
        a.log_view.get.return_value = '已有日志\n任务继续运行\n'
        a.copy_task_log()
        a.copy_lines.assert_called_once_with(('已有日志\n任务继续运行\n',), '已复制任务日志')
        a.toggle_log_scroll()
        a.log_view.see.assert_called_once_with('end')

    def test_prepare_progress_counts_links_and_ignores_stale_workers(self):
        from apple_music_ui import resolve_download_items
        progress = Mock()
        cached = {url: {'url': url, 'title': 'Fixture'} for url in (A, B)}
        with patch('apple_music_ui.lookup') as lookup:
            items = resolve_download_items([A, B], cached, 'cn', False, progress=progress)
            lookup.assert_not_called()
        self.assertEqual([item['url'] for item in items], [A, B])
        self.assertEqual([call.args for call in progress.call_args_list], [(1, 2), (2, 2)])
        a = self.app
        a.preparation_pipe = pipe = Mock(stop=threading.Event())
        a.handle_catalog_event('prepare_progress', object(), (1, 2))
        a.phase.set.assert_not_called()
        a.handle_catalog_event('prepare_progress', pipe, (2, 2))
        a.phase.set.assert_called_once_with('已解析 2/2 个链接，正在核对曲库…')
        pipe.stop.set()
        a.handle_catalog_event('prepare_progress', pipe, (1, 2))
        self.assertEqual(a.phase.set.call_count, 1)

    def test_restored_report_does_not_publish_staged_audio(self):
        import json
        import tempfile
        from pathlib import Path
        a = self.app
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        library = root / 'library'
        logs = root / 'logs'
        logs.mkdir()
        staged = str(library / '.staging' / 'fixture.flac')
        final = str(library / 'final.flac')
        foreign = str(root / 'library-other' / 'foreign.flac')
        alias = library / 'foreign-link.flac'
        library.mkdir()
        alias.symlink_to(foreign)
        report = {'results': [dict(source='source.flac', preset='flac', status='完成', output=output, detail='')
                              for output in (staged, final, foreign, str(alias), 'relative.flac')]}
        report['results'].append(dict(source='failed.flac', preset='flac', status='失败', output=None, detail='fixture'))
        report['results'].append(dict(source='canceled.flac', preset='flac', status='已取消', detail='fixture'))
        report['results'].insert(1, {'output': {}, 'status': '完成'})
        (logs / 'fixture.json').write_text(json.dumps(report), encoding='utf-8')
        (logs / 'z-malformed.json').write_text('null', encoding='utf-8')
        (logs / 'z-truncated.json').write_text('{', encoding='utf-8')
        a.vars = {'output': Mock()}
        a.vars['output'].get.return_value = str(library)
        a.tree.insert.side_effect = ['staged', 'final', 'failed', 'canceled']
        with patch('apple_music_ui.ROOT', root):
            a.load_recent()
        self.assertEqual(set(a.row_results), {'staged', 'final', 'failed', 'canceled'})
        self.assertEqual((a.row_results['staged']['status'], a.row_results['staged']['output']), ('待归档', ''))
        self.assertEqual(a.row_results['final']['output'], final)
        self.assertEqual(a.row_results['failed']['status'], '失败')
        for iid in ('failed', 'canceled'):
            self.assertEqual(a.row_results[iid]['output'], '')
            with patch('music_app.messagebox.showinfo') as dialog:
                a.show_result_by_id(iid)
            self.assertIn('\n\n输出：\n\n', dialog.call_args.args[1])
        self.assertEqual(a.last_report, report)

    def test_recent_history_skips_unusable_output_setting(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        a = self.app
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        cyclic = root / 'loop'
        cyclic.symlink_to(cyclic)
        a.vars = {'output': Mock()}
        regular = root / 'file'
        regular.touch()
        for output in ('', 'relative/path', str(cyclic), str(regular), str(root / 'missing')):
            with self.subTest(output=output), patch('apple_music_ui.ROOT') as history:
                a.vars['output'].get.return_value = output
                a.load_recent()
                history.__truediv__.assert_not_called()
        a.tree.insert.assert_not_called()
        a.phase.set.assert_not_called()

    def test_task_menus_disable_cleanup_only_while_busy(self):
        a = self.app
        queue_menu, result_menu = Mock(), Mock()
        a.retryable_selection = Mock(return_value=[])
        for busy, expected in ((True, 'disabled'), (False, 'normal')):
            with self.subTest(busy=busy):
                a.busy = busy
                a.prepare_queue_menu(queue_menu)
                a.prepare_result_menu(result_menu)
                queue_menu.entryconfigure.assert_any_call(1, state='disabled')
                for menu in (queue_menu, result_menu):
                    menu.entryconfigure.assert_called_with('从列表移除已完成项', state=expected)

    def test_clear_finished_rows_keeps_failed_and_active_rows(self):
        a = self.app
        a.queue_tree = Mock()
        a.queue_rows = {key: {'status': status} for key, status in
                        [('ok', '完成'), ('skipped', '已跳过'), ('failed', '失败'), ('waiting', '等待中')]}
        a.queue_tree.get_children.return_value = tuple(a.queue_rows)
        a.last_report = report = {'results': [{'status': '完成'}]}
        a.busy = True
        a.clear_finished_rows('downloads')
        a.queue_tree.delete.assert_not_called()
        a.phase.set.assert_not_called()
        a.busy = False
        a.clear_finished_rows('downloads')
        a.queue_tree.delete.assert_called_once_with('ok', 'skipped')
        self.assertEqual(set(a.queue_rows), {'failed', 'waiting'})
        self.assertIs(a.last_report, report)

    def test_failed_reason_is_visible_and_retry_clears_it(self):
        a = self.app
        a.queue_tree = Mock()
        a.queue_tree.exists.return_value = True
        a.update_retry = Mock()
        for data, reason in (({'status': '失败', 'detail': '网络超时'}, '网络超时'),
                             ({'status': '下载中'}, ''), ({'status': '失败'}, '')):
            AppleMusicApp.update_queue_row(a, dict(url=A, **data))
            self.assertEqual(a.queue_tree.item.call_args.kwargs['values'][-1], reason)

    def test_copy_single_track_paths_includes_all_archived_formats(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        a = self.app
        folder = Path(self.enterContext(TemporaryDirectory()))
        flac, aac = (folder / '曲目.flac', folder / '曲目.m4a')
        for path in (flac, aac):
            path.touch()
        a.queue_tabs.index.return_value = 0
        a.queue_tree = Mock()
        a.queue_tree.focus.return_value = A
        a.queue_tree.selection.return_value = (A,)
        a.queue_rows[A] = dict(status='完成', output=str(flac),
                               archived_files=[str(flac), str(aac), str(folder / 'missing.flac')])
        self.assertEqual(a.queue_selection_paths(files_only=True), [str(flac), str(aac)])
        self.assertEqual(a.queue_selection_paths(first=True), [str(flac)])

    def test_new_download_attempt_drops_stale_archived_files(self):
        a = self.app
        a.queue_tree = Mock()
        a.update_retry = Mock()
        for status in ('等待中', '下载中'):
            with self.subTest(status=status):
                AppleMusicApp.update_queue_row(a, dict(url=A, status='完成', archived_files=['old.flac']))
                AppleMusicApp.update_queue_row(a, dict(url=A, status=status, output=''))
                self.assertNotIn('archived_files', a.queue_rows[A])
        AppleMusicApp.update_queue_row(a, dict(url=A, status='完成', archived_files=['new.flac']))
        self.assertEqual(a.queue_rows[A]['archived_files'], ['new.flac'])

    def test_login_notice_is_nonmodal_and_deduplicated(self):
        a = self.app
        session = Mock()
        a.service_session, a.service_started_by_app = session, True
        a.seen_otp_prompt, a.otp_dialog_open = None, False
        with patch('mac_service.pending_verification_prompt', return_value=(1, 2, 3)), \
                patch('apple_music_ui.service_status', return_value={10020: False, 20020: False}) as ports, \
                patch.object(a, 'quick_code') as modal:
            a.watch_otp_prompt(session)
            a.watch_otp_prompt(session)
            modal.assert_not_called()
            a.phase.set.assert_called_once()
            ports.assert_called_once()

    def test_login_notice_does_not_overwrite_stop_status(self):
        a = self.app
        session = Mock()
        a.service_session, a.service_started_by_app = session, True
        a.seen_otp_prompt, a.otp_dialog_open = None, False
        a.busy = True
        a.pipeline = Mock(stop=threading.Event())
        a.pipeline.stop.set()
        with patch('mac_service.pending_verification_prompt', return_value=(1, 2, 3)) as prompt, \
                patch('apple_music_ui.service_status', return_value={10020: False, 20020: False}) as ports:
            a.watch_otp_prompt(session)
            prompt.assert_not_called()
            ports.assert_not_called()
            a.phase.set.assert_not_called()
            a.root.after.assert_called_once_with(400, a.watch_otp_prompt, session)
            self.assertIsNone(a.seen_otp_prompt)
            a.busy = False
            a.watch_otp_prompt(session)
            prompt.assert_called_once_with(session)
            ports.assert_called_once()
            a.phase.set.assert_called_once()

    def test_task_strip_animation_starts_once_and_stops_when_hidden(self):
        a = self.app
        a.current_page = 'settings'
        a.preparing_download = True
        a.task_strip_progress_mode = None
        a.task_strip_stop, a.task_strip_progress, a.task_strip = Mock(), Mock(), Mock()
        a.body_container = Mock()
        a.task_strip.winfo_manager.side_effect = ['', 'pack', 'pack']
        a.stop_button.cget.side_effect = {'text': '取消准备', 'state': 'normal'}.__getitem__
        for _ in range(2):
            a.sync_task_strip()
        a.task_strip_progress.start.assert_called_once_with(80)
        a.task_strip_progress.configure.assert_called_once_with(mode='indeterminate', value=0)
        a.task_strip.pack.assert_called_once()
        a.current_page = 'queue'
        a.sync_task_strip()
        self.assertEqual(a.task_strip_progress.stop.call_count, 2)  # Mode reset, then hide.
        a.task_strip.pack_forget.assert_called_once()
        self.assertIsNone(a.task_strip_progress_mode)

    def test_hidden_idle_poll_slows_but_busy_poll_stays_responsive(self):
        a = self.app
        a.root.state.return_value = 'iconic'
        for busy, delay in ((False, 500), (True, 100)):
            a.busy = busy
            a.poll()
            a.root.after.assert_called_with(delay, a.poll)

    def test_cancel_while_resolving_and_after_ready_event_no_service_or_stale_rows(self):
        a = self.app
        for timing in ('during', 'after'):
            with self.subTest(timing=timing):
                pipe = Mock(stop=threading.Event(), kill=threading.Event())
                def interrupt():
                    pipe.stop.set()
                    pipe.kill.set()
                pipe.force_stop.side_effect = interrupt
                pipe.prepare_downloads.return_value = [{'url': B}]
                a.read_settings.reset_mock(); a.update_queue_row.reset_mock()
                with (patch('apple_music_ui.Pipeline', return_value=pipe),
                      patch('apple_music_ui.resolve_download_items', return_value=[{'url': B}]),
                      patch('apple_music_ui.service_status') as probe, patch.object(a, 'start') as start):
                    a.start_download([B]); work = a.start_ui_worker.call_args.args[0]
                    if timing == 'during':
                        a.request_stop()
                    work(); a.request_stop()
                    a.handle_catalog_event(*a.catalog_events.get_nowait())
                    self.assertFalse(a.preparing_download); self.assertIsNone(a.preparation_pipe)
                    self.assertTrue(pipe.kill.is_set())
                    self.assertEqual(a.update_queue_row.call_args.args[0]['status'], '已取消')
                    if timing == 'during':
                        pipe.prepare_downloads.assert_not_called(); a.read_settings.return_value.check.assert_not_called()
                    probe.assert_not_called(); start.assert_not_called()

    def test_download_preparation_worker_start_failure_releases_controls(self):
        a = self.app
        pipe = Mock(stop=threading.Event())
        a.start_ui_worker.side_effect = RuntimeError('fixture: thread did not start')
        detail = '下载准备未能启动，可重试失败链接'
        with (patch('apple_music_ui.Pipeline', return_value=pipe),
              patch('apple_music_ui.resolve_download_items') as resolve,
              patch('apple_music_ui.service_status') as probe,
              patch('apple_music_ui.messagebox.showerror') as dialog):
            a.start_download([A, B])
            resolve.assert_not_called()
            probe.assert_not_called()
            dialog.assert_called_once_with('下载任务', detail, parent=a.root)
        self.assertIsNone(a.preparation_pipe)
        self.assertFalse(a.activity_busy())
        self.assertEqual([c.args for c in a.set_controls.call_args_list], [(False,), (True,)])
        a.stop_button.configure.assert_called_with(state='disabled')
        a.phase.set.assert_called_with(detail)
        self.assertEqual([c.args[0] for c in a.update_queue_row.call_args_list[-2:]],
                         [dict(url=url, status='失败', detail=detail) for url in (A, B)])

    def test_declining_service_start_leaves_queue_idle_with_clear_status(self):
        a = self.app
        pipe = Mock()
        pipe.settings.auto_open_service_before_download = False
        item = {'url': A}
        a.preparation_pipe = pipe
        a.preparing_download = True
        a.catalog_by_url = {}
        a.show_service_ports = Mock()
        a.open_service = Mock(return_value=False)
        a.download_ready = Mock()
        with patch('apple_music_ui.service_status', return_value={10020: False, 20020: False}):
            a.prepared_download((pipe, ('flac',), [item], [item], [A]))
        a.open_service.assert_called_once_with(require_confirmation=True)
        a.download_ready.assert_not_called()
        self.assertIsNone(a.download_request)
        self.assertFalse(a.preparing_download)
        a.set_controls.assert_called_once_with(True)
        a.update_queue_row.assert_called_with(dict(item, status='已取消', detail='下载环境未就绪'))
        a.phase.set.assert_called_once_with('未开始下载：下载环境未就绪')

    def test_stop_while_waiting_for_service_records_unstarted_links(self):
        from music_core import Pipeline
        a = self.app
        items = [{'url': 'fixture-a'}, {'url': 'fixture-b'}]
        pipe = Mock(downloads=[])
        pipe.record_unstarted_download.side_effect = lambda item: Pipeline.record_unstarted_download(pipe, item)
        pipe.wait_for_service.return_value = False
        a.service_session = None
        a.download_request = pipe, ('flac',), items
        a.start = Mock(side_effect=lambda settings, work, **kw: work(kw['pipeline']))
        a.download_ready(wait=True)
        pipe.download.assert_not_called()
        self.assertEqual([(row['url'], row['status']) for row in pipe.downloads],
                         [('fixture-a', '已取消'), ('fixture-b', '已取消')])
        self.assertEqual([event.args[1]['status'] for event in pipe.emit.call_args_list], ['已取消', '已取消'])

    def test_service_wait_failure_records_each_missing_link_once(self):
        from music_core import Pipeline
        a = self.app
        items = [{'url': url} for url in ('existing', 'fixture', 'fixture')]
        existing = {'url': 'existing', 'status': '已跳过'}
        pipe = Mock(downloads=[existing])
        pipe.record_failed_download.side_effect = lambda item, error: Pipeline.record_failed_download(pipe, item, error)
        pipe.wait_for_service.side_effect = TimeoutError('等待服务超时')
        a.service_session = None
        a.download_request = pipe, ('flac',), items
        a.start = Mock(side_effect=lambda settings, work, **kw: work(kw['pipeline']))
        with self.assertRaisesRegex(TimeoutError, '等待服务超时'):
            a.download_ready(wait=True)
        pipe.download.assert_not_called()
        self.assertEqual(pipe.downloads, [existing, {'url': 'fixture', 'status': '失败',
                         'audio_files': 0, 'alerts': [], 'detail': '等待服务超时'}])
        pipe.emit.assert_called_once_with('queue_item', dict(url='fixture', status='失败',
                                         progress=0, output='', detail='等待服务超时'))

    def test_prepare_failure_shows_redacted_detail_in_all_surfaces(self):
        a = self.app
        pipe = Mock()
        pipe.stop.is_set.return_value = False
        a.preparation_pipe = pipe
        a.preparing_download = True
        detail = '[含认证信息的日志行已隐藏]'
        with patch('apple_music_ui.messagebox.showerror') as dialog:
            a.handle_catalog_event('prepare_error', pipe, ([A], 'authorization: synthetic-value'))
        a.update_queue_row.assert_called_once_with(dict(url=A, status='失败', detail=detail))
        a.phase.set.assert_called_once_with(detail)
        dialog.assert_called_once_with('下载任务', detail, parent=a.root)
        self.assertFalse(a.preparing_download)
        self.assertIsNone(a.preparation_pipe)

    def test_prepare_error_from_old_request_cannot_clear_current_request(self):
        a = self.app
        a.preparation_pipe = object(); a.preparing_download = True
        a.handle_catalog_event('prepare_error', object(), ([A], '过期'))
        self.assertTrue(a.preparing_download); a.update_queue_row.assert_not_called()

    def test_bad_events_and_broken_native_sync_still_drain_base_and_reschedule_once(self):
        a = self.app
        a.catalog_events.put(('catalog_error',)); a.events.put(('result', {})); a.events.put(('log', 'next'))
        a.native_glass = Mock(); a.native_glass.sync.side_effect = RuntimeError('native error')
        with self.assertRaisesRegex(RuntimeError, 'native error'):
            a.poll()
        self.assertEqual(a.root.report_callback_exception.call_count, 2)
        a.append_log.assert_called_once_with('next'); a.root.after.assert_called_once_with(100, a.poll)
        a.root.after.reset_mock(); a.closing = True; a.finish_close = Mock(return_value=True)
        a.poll(); a.root.after.assert_not_called()

    def test_stage_changes_stop_label_and_second_stop_needs_live_confirmation(self):
        a = self.app
        a.busy = True; pipe = a.pipeline = Mock(stop=threading.Event())
        a.handle_event('phase', '中文转码'); a.stop_button.configure.assert_not_called()
        a.handle_event('stage', 'download'); a.stop_button.configure.assert_called_once_with(text=STOP_LABELS['download'])
        with patch('music_app.messagebox.askyesno', side_effect=[False, True]) as ask:
            a.request_stop(); self.assertTrue(pipe.stop.is_set()); ask.assert_not_called()
            a.request_stop(); pipe.force_stop.assert_not_called()
            a.request_stop(); pipe.force_stop.assert_called_once_with()

    def test_verification_skips_published_only_for_completed_preparation(self):
        a = self.app
        a.queue_tree = Mock(); pipe = Mock(stop=threading.Event())
        item = {'url': A, 'status': '已跳过'}
        def build_pipe(settings, emit):
            pipe.prepare_downloads.side_effect = lambda _: (emit('queue_item', item), [])[1]
            return pipe
        with (patch('apple_music_ui.Pipeline', side_effect=build_pipe),
              patch('apple_music_ui.resolve_download_items', return_value=[{'url': A}]),
              patch('apple_music_ui.service_status') as probe, patch.object(a, 'start') as start):
            a.start_download([A]); a.start_ui_worker.call_args.args[0]()
            self.assertTrue(a.events.empty()); a.handle_catalog_event(*a.catalog_events.get_nowait())
            a.handle_event(*a.events.get_nowait()); a.update_queue_row.assert_called_with(item)
            self.assertFalse(a.preparing_download); self.assertIsNone(a.preparation_pipe)
            probe.assert_not_called(); start.assert_called_once()

    def test_native_toolbar_ignores_stale_catalog_selection(self):
        from mac_native_discover import NativeDiscover
        a = self.app
        bridge = NativeDiscover.__new__(NativeDiscover)
        bridge.app, bridge.sync = a, Mock()
        a.catalog_tree.exists.return_value = False
        a.request_stop, a.open_output, a.mode = Mock(), Mock(), Mock()
        a.preset_buttons = [Mock()]
        a.stop_button.instate.return_value = a.preset_buttons[0].instate.return_value = False
        for page in ('discover', 'convert', 'queue'):
            a.current_page = page
            for kind in ('stop', 'library', 'output'):
                bridge.receive(dict(type=kind, ids=['removed'], value='flac'))
        self.assertEqual(a.request_stop.call_count, 3)
        self.assertEqual(a.open_output.call_count, 3)
        self.assertEqual(a.mode.set.call_count, 3)
        a.stop_button.instate.return_value = True
        bridge.receive(dict(type='stop', ids=[]))
        self.assertEqual(a.request_stop.call_count, 3)
        a.catalog_tree.exists.assert_not_called()
        a.catalog_tree.selection_set.assert_not_called()

    def test_native_discover_focus_is_independent_of_selection_order(self):
        from mac_native_discover import NativeDiscover
        a = self.app
        a.current_page = 'discover'
        bridge = NativeDiscover.__new__(NativeDiscover)
        bridge.app, bridge.sync = a, Mock()
        tree = a.catalog_tree
        tree.selection.return_value = ('first', 'second')
        tree.exists.side_effect = lambda row: row in tree.selection.return_value
        with patch.object(a, 'select_catalog'), patch.object(a, 'expand_album') as expand:
            for focus, expected in [('second', 'second'), ('stale', 'first'), (None, 'first')]:
                event = dict(type='expand', ids=['first', 'second'])
                if focus:
                    event['focus'] = focus
                bridge.receive(event)
                tree.focus.assert_called_with(expected)
            bridge.receive(dict(type='expand', ids=['stale'], focus='stale'))
            self.assertEqual(expand.call_count, 3)
            tree.selection_set.assert_not_called()

    def test_bad_itunes_response_is_not_an_empty_search_when_primary_fails(self):
        import music_catalog as catalog
        with (patch.object(catalog, 'request_ssr', side_effect=OSError('offline')),
              patch.object(catalog, 'request_json') as request):
            for data in (None, {}, {'results': None}, {'results': [None, 'broken']}):
                with self.subTest(data=data):
                    request.return_value = data
                    with self.assertRaisesRegex(RuntimeError, 'iTunes: 目录'):
                        catalog.lookup('demo', 'cn', 'song', allow_fallback=False)
            request.return_value = {'results': []}
            self.assertEqual(catalog.lookup('demo', 'cn', 'song', allow_fallback=False)['items'], [])

    def test_invalid_itunes_rows_do_not_hide_valid_search_or_lookup_matches(self):
        import music_catalog as catalog
        song = dict(kind='song', trackId=123, trackTimeMillis=41000)
        response = dict(results=[None, 'invalid', [], song])
        with (patch.object(catalog, 'request_json', return_value=response),
              patch.object(catalog, 'request_ssr', return_value=([], None))):
            matches = catalog.search_storefront('demo', 'cn', 'song')
            self.assertEqual([row['trackId'] for row in matches], [123])
            self.assertEqual(catalog.lookup(A)['items'], matches)
            partial = dict(kind='song', trackId=123)
            catalog.enrich_with_itunes([partial], 'cn')
            self.assertEqual(partial['trackTimeMillis'], 41000)

    def test_catalog_multi_selection_details_and_expand_follow_focus(self):
        a = self.app
        a.catalog_mode, a.result_country = 'search', 'us'
        a.catalog_items = {'first': dict(collectionId=11), 'second': dict(collectionId=22)}
        a.catalog_tree.selection.return_value = ('first', 'second')
        with patch.object(a, 'set_hero') as hero, patch.object(a, 'search_catalog') as search:
            for focus, expected in [('second', 'second'), ('outside', 'first')]:
                a.catalog_tree.focus.return_value = focus
                a.select_catalog()
                hero.assert_called_with(a.catalog_items[expected])
                a.expand_album()
                album = a.catalog_items[expected]['collectionId']
                a.query.set.assert_called_with(f'https://music.apple.com/us/album/id/{album}')
            self.assertEqual(search.call_count, 2)
        a.catalog_tree.selection_set.assert_not_called()

    def test_manual_settings_errors_are_redacted_before_retry(self):
        a = self.app
        a.settings = original = Mock()
        draft = a.read_settings.return_value
        with patch('music_app.messagebox.showerror') as error:
            draft.check.side_effect = ValueError('password=fixture-secret')
            a.save_settings()
            draft.save.assert_not_called()
            draft.check.side_effect = None
            draft.save.side_effect = OSError('password=fixture-secret')
            a.save_settings()
            self.assertIs(a.settings, original)
            a.phase.set.assert_not_called()
            a.append_log.assert_not_called()
            self.assertEqual(error.call_count, 2)
            for call in error.call_args_list:
                self.assertNotIn('fixture-secret', call.args[1])
            draft.save.side_effect = None
            a.save_settings()
            self.assertIs(a.settings, draft)
            a.phase.set.assert_called_once()

    def test_studio_and_layout_save_errors_are_redacted_and_keep_settings(self):
        from music_core import Settings, FOLDER_LAYOUT_LABELS
        a = self.app
        a.settings = original = Settings()
        a.refresh_profiles, a.layout_box, dialog = Mock(), Mock(), Mock()
        a.layout_box.current.return_value = 0
        draft = Settings()
        with patch.object(Settings, 'save', side_effect=OSError('password=fixture-secret')), \
                patch('apple_music_ui.messagebox.showerror') as error:
            self.assertFalse(a.persist_studio(draft))
            self.assertFalse(a.persist_studio(draft, dialog=dialog))
            a.save_folder_layout()
            self.assertIs(a.settings, original)
            a.refresh_profiles.assert_called_once_with()
            a.layout_box.set.assert_called_once_with(FOLDER_LAYOUT_LABELS[original.folder_layout])
            self.assertEqual([c.kwargs['parent'] for c in error.call_args_list], [a.root, dialog, a.root])
            for call in error.call_args_list:
                self.assertNotIn('fixture-secret', call.args[1])
        with patch.object(Settings, 'save'):
            self.assertTrue(a.persist_studio(draft, dialog=dialog))
            self.assertIs(a.settings, draft)

    def test_playlist_button_requires_link_even_after_controls_restore(self):
        a = self.app
        a.update_retry = a.sync_task_strip = a.select_catalog = Mock()
        with patch('music_app.MusicApp.set_controls'):
            for url, state in [('', 'disabled'), ('https://music.apple.com/us/playlist/demo/pl.123', 'normal')]:
                a.render_catalog(dict(mode='playlist', country='us', url=url, items=[]))
                a.album_download_button.configure.assert_called_with(text='下载歌单', state=state)
                if not url:
                    self.assertIn('缺少歌单链接', a.catalog_note.set.call_args.args[0])
                AppleMusicApp.set_controls(a, False)
                a.album_download_button.configure.assert_called_with(state='disabled')
                AppleMusicApp.set_controls(a, True)
                a.album_download_button.configure.assert_called_with(state=state)

    def test_album_action_never_falls_back_to_song_or_stale_playlist_item(self):
        a = self.app
        a.result_country = 'us'
        with patch.object(a, 'queue_links') as submit:
            a.catalog_mode = 'search'
            for item in (None, {'kind': 'song'}, {'kind': 'song', 'trackId': 34}):
                a.current_item = item
                a.download_album()
                submit.assert_not_called()
                self.assertIn('专辑 ID', a.catalog_note.set.call_args.args[0])
            a.current_item = dict(kind='song', trackId=34, collectionId=12)
            a.download_album()
            submit.assert_called_once_with(['https://music.apple.com/us/album/id/12'])
            submit.reset_mock()
            a.catalog_mode, a.current_url = 'playlist', ''
            a.download_album()
            submit.assert_not_called()
            a.current_url = 'https://music.apple.com/us/playlist/demo/pl.123'
            a.download_album()
            submit.assert_called_once_with([a.current_url])

    def test_missing_track_id_never_queues_album_or_opens_another_selection(self):
        a = self.app
        a.settings = Mock()
        a.px = lambda x: x
        a.catalog_tree.get_children.side_effect = [(), ('bad', 'good')]
        a.catalog_tree.insert.side_effect = ['bad', 'good']
        a.catalog_tree.focus.return_value = 'bad'
        a.catalog_tree.selection.return_value = ('bad',)
        items = [dict(kind='song', collectionId=12), dict(kind='song', collectionId=12, trackId=34)]
        a.render_catalog(dict(mode='search', url='', country='us', items=items))
        link = 'https://music.apple.com/us/album/id/12?i=34'
        self.assertEqual(list(a.catalog_by_url), [link])
        a.track_download_button.configure.assert_called_with(state='disabled')
        with patch.object(a, 'queue_links') as enqueue, patch('apple_music_ui.webbrowser.open') as launch:
            a.download_tracks()
            enqueue.assert_not_called()
            self.assertEqual(a.selected_catalog_links(), [])
            a.catalog_tree.selection.return_value = ('bad', 'good')
            a.select_catalog()
            a.track_download_button.configure.assert_called_with(state='normal')
            a.view_catalog_selection()
            launch.assert_not_called()
            a.catalog_note.set.assert_called_with('当前条目缺少音乐 ID，请选择其他结果。')
            self.assertEqual(a.selected_catalog_links(), [link])
            a.download_tracks()
            enqueue.assert_called_once_with([link])

    def test_filtered_catalog_without_tracks_clears_previous_selection(self):
        a = self.app
        a.catalog_tree.get_children.return_value = ()
        for mode in ('album', 'song'):
            with self.subTest(mode=mode):
                a.current_item = {'kind': 'song', 'trackName': 'old'}
                a.render_catalog(dict(mode=mode, url='', country='us', items=[{'wrapperType': 'artist'}]))
                self.assertIsNone(a.current_item)
                a.album_title.configure.assert_called_with(text='未找到目录结果')
                a.album_download_button.configure.assert_called_with(state='disabled')
                a.track_download_button.configure.assert_called_with(state='disabled')
                a.catalog_tree.selection_set.assert_not_called()
        collection = {'wrapperType': 'collection', 'collectionName': 'Fixture'}
        with patch.object(a, 'set_hero') as hero:
            a.render_catalog(dict(mode='album', url='', country='us', items=[collection]))
            hero.assert_called_once_with(collection)

    def test_catalog_invalid_duration_does_not_hide_following_tracks(self):
        a = self.app
        a.catalog_tree.get_children.side_effect = [(), ('one', 'two', 'three', 'four')]
        a.catalog_tree.insert.side_effect = ['one', 'two', 'three', 'four']
        a.catalog_tree.selection.return_value = ('one',)
        a.settings = Mock()
        a.px = lambda x: x
        items = [dict(kind='song', trackName=None, artistName=None, collectionName=None,
                      trackTimeMillis=ms) for ms in (None, 'unknown', -1000, 185000)]
        items[-1]['trackName'] = 'Final track'
        a.render_catalog(dict(mode='search', url='', country='us', items=items))
        rows = [call.kwargs['values'] for call in a.catalog_tree.insert.call_args_list]
        self.assertEqual(rows[0], (1, '', '', '', '—'))
        self.assertEqual([row[-1] for row in rows], ['—', '—', '—', '3:05'])
        self.assertIs(a.catalog_items['four'], items[-1])
        a.catalog_tree.selection_set.assert_called_once_with('one')

    def test_hero_clears_missing_metadata_and_ignores_invalid_release_dates(self):
        a = self.app
        a.settings = Mock()
        a.px = lambda x: x
        a.set_hero(dict(kind='song', trackName='old', artistName='artist', releaseDate='2024-05-01'))
        a.album_detail.configure.assert_called_with(text='2024')
        for release in (None, 2025, '??', 'not a date'):
            with self.subTest(release=release):
                a.set_hero(dict(kind='song', trackId=42, trackName=None, artistName=None, releaseDate=release,
                                primaryGenreName='Jazz'))
                a.album_title.configure.assert_called_with(text='')
                a.album_artist.configure.assert_called_with(text='')
                a.album_detail.configure.assert_called_with(text='Jazz')
                a.track_download_button.configure.assert_called_with(state='normal')
        a.start_ui_worker.assert_not_called()

    def test_cover_selection_debounces_before_starting_worker(self):
        a = self.app; a.settings = Mock(); a.px = lambda x: x
        a.root.after.side_effect = ['timer-1', 'timer-2']
        for title in ('old', 'new'):
            a.set_hero({'kind': 'song', 'trackName': title})
        a.root.after_cancel.assert_called_once_with('timer-1')
        a.start_ui_worker.assert_not_called()
        old, new = [c.args[1] for c in a.root.after.call_args_list]
        old(); a.start_ui_worker.assert_not_called()
        self.assertEqual(a.art_timer, 'timer-2')
        new(); a.start_ui_worker.assert_called_once()
        self.assertIsNone(a.art_timer)

    def test_empty_catalog_and_playlist_cancel_pending_cover(self):
        a = self.app
        a.settings = Mock()
        a.px = lambda x: x
        for mode in ('search', 'playlist'):
            with self.subTest(mode=mode):
                a.root.after.return_value = mode
                a.set_hero(dict(kind='song', trackId=1))
                delayed = a.root.after.call_args.args[1]
                a.art_image = object()
                a.render_catalog(dict(mode=mode, url=A, country='us', items=[]))
                a.root.after_cancel.assert_called_with(mode)
                self.assertIsNone(a.art_timer)
                self.assertIsNone(a.art_image)
                delayed()
                a.start_ui_worker.assert_not_called()

    def test_hero_artwork_reuse_keeps_visible_cover_and_ignores_stale_events(self):
        a = self.app
        a.settings = Mock()
        a.px = lambda x: x
        a.native_glass = Mock()
        def select(n):
            a.set_hero(dict(kind="song", trackId=n, trackName=str(n), artworkUrl100=f"art-{n}"))

        for n in (1, 2):
            select(n)
            a.handle_catalog_event("art", a.art_generation, (bytes([n]), None))
        a.root.after.reset_mock()
        select(1)
        self.assertEqual(a.native_cover, bytes([1]))
        a.root.after.assert_not_called()
        a.handle_catalog_event("art", a.art_generation - 1, (b"old", None))
        self.assertEqual(a.native_cover, bytes([1]))
        select(3)
        a.handle_catalog_event("art", a.art_generation, (bytes([3]), None))
        self.assertEqual([k[0] for k in a.art_cache], ["art-1", "art-3"])

    def test_cover_worker_start_failure_allows_next_selection(self):
        a = self.app
        a.settings = Mock()
        a.px = lambda x: x
        a.start_ui_worker.side_effect = RuntimeError('fixture: no thread')
        a.set_hero(dict(kind='song', trackId=1, trackName='First'))
        a.root.after.call_args.args[1]()
        self.assertIsNone(a.art_timer)
        self.assertIsNone(a.art_image)
        self.assertTrue(a.catalog_events.empty())
        a.track_download_button.configure.assert_called_with(state='normal')
        a.start_ui_worker.side_effect = lambda worker: worker()
        with (patch('apple_music_ui.artwork_png', return_value=b'cover') as fetch,
              patch('apple_music_ui.fallback_preview', return_value=b'preview')):
            a.set_hero(dict(kind='song', trackId=2, trackName='Second'))
            a.root.after.call_args.args[1]()
            self.assertEqual(fetch.call_args.args[0]['trackId'], 2)
            self.assertEqual(a.catalog_events.get_nowait(), ('art', a.art_generation, (b'cover', b'preview')))

    def test_queue_preview_debounces_and_never_submits_task(self):
        a = self.app; a.links = Mock(); a.queue_tree = Mock()
        a.links.edit_modified.return_value = True; a.root.after.side_effect = ['timer-1', 'timer-2']
        with patch.object(a, 'start_download') as start:
            a.preview_links(); a.preview_links(); a.links.get.return_value = B
            a.root.after_cancel.assert_called_once_with('timer-1'); a.root.after.call_args.args[1]()
            self.assertEqual(a.update_queue_row.call_args.args[0]['url'], B)
            start.assert_not_called()

    def test_queue_banner_and_global_strip_use_only_cached_local_state(self):
        a = self.app; a.queue_service_banner = Mock(); a.queue_service_message = Mock(); a.queue_links_slot = Mock()
        a.queue_service_banner.winfo_manager.return_value = ''
        a.task_strip = Mock(); a.task_strip.winfo_manager.return_value = ''; a.body_container = Mock()
        a.task_strip_stop = Mock()
        a.task_strip_progress = Mock()
        a.task_strip_progress.cget.return_value = 0
        a.task_strip_progress_mode = None
        a.progress.cget.side_effect = {'mode': 'determinate', 'maximum': 8, 'value': 3}.__getitem__
        stop_options = {'text': '取消准备', 'state': 'normal'}
        a.stop_button.cget.side_effect = stop_options.__getitem__
        with (patch('music_app.service_status') as probe, patch.object(a, 'open_service') as launch):
            for state in ('unknown', 'offline', 'partial', 'ready'):
                a.service_state = state; a.sync_queue_service_banner()
            self.assertEqual(a.queue_service_banner.pack.call_count, 3); a.queue_service_banner.pack_forget.assert_called_once()
            a.preparing_download = True; a.current_page = 'settings'; a.sync_task_strip(); a.task_strip.pack.assert_called_once()
            a.task_strip_stop.configure.assert_called_with(text='取消准备', state='normal')
            stop_options.update(text='立即强制停止…', state='disabled')
            a.task_strip.winfo_manager.return_value = 'pack'; a.sync_task_strip()
            a.task_strip_stop.configure.assert_called_with(text='立即强制停止…', state='disabled')
            a.task_strip_progress.start.assert_called_once_with(80)
            a.preparing_download = False; a.busy = True; a.sync_task_strip()
            a.task_strip_progress.configure.assert_called_with(maximum=8, value=3)
            a.busy = False; a.sync_task_strip()
            self.assertIsNone(a.task_strip_progress_mode)
            self.assertEqual(a.task_strip_progress.stop.call_count, 3)
            a.task_strip.pack_forget.assert_called_once(); probe.assert_not_called(); launch.assert_not_called()

    def test_new_update_check_and_error_clear_stale_release_actions(self):
        a = self.app; a.updating = False; a.release_url = 'old'; a.update_note = Mock()
        a.update_badge = Mock(); a.check_button = Mock(); a.update_action_buttons = {}
        a.check_updates(); self.assertIsNone(a.release_url); self.assertEqual(a.update_result, {})
        a.release_checked(dict(status='error', message='暂时离线'))
        a.update_note.set.assert_called_with('暂时离线'); self.assertIsNone(a.release_url)
        self.assertFalse(a.updating); self.assertEqual(a.update_badge.pack_forget.call_count, 2)

    def test_failed_ui_worker_is_not_kept_in_shutdown_registry(self):
        a = self.app
        a.ui_workers = set()
        target = Mock()
        failed, started = Mock(), Mock()
        failed.start.side_effect = RuntimeError('fixture: thread did not start')
        with patch('music_app.threading.Thread', side_effect=[failed, started]) as factory:
            with self.assertRaisesRegex(RuntimeError, 'thread did not start'):
                AppleMusicApp.start_ui_worker(a, target)
            self.assertEqual(a.ui_workers, set())
            self.assertIs(AppleMusicApp.start_ui_worker(a, target), started)
        self.assertEqual(a.ui_workers, {started})
        factory.assert_called_with(target=target, daemon=False)
        started.start.assert_called_once_with()

    def test_update_worker_start_failure_reenables_check_button(self):
        a = self.app
        a.updating = False
        a.release_url = 'old'
        a.update_note, a.update_badge, a.check_button = Mock(), Mock(), Mock()
        a.update_action_buttons = {}
        a.start_ui_worker.side_effect = RuntimeError('fixture: thread did not start')
        with patch('apple_music_ui.app_updater.check_latest_release') as check:
            a.check_updates()
            check.assert_not_called()
        self.assertFalse(a.updating)
        self.assertIsNone(a.release_url)
        a.check_button.configure.assert_called_with(state='normal')
        a.update_note.set.assert_called_with('暂时无法启动更新检查，可稍后重试')
        a.start_ui_worker.side_effect = None
        a.check_updates()
        self.assertTrue(a.updating)
        self.assertEqual(a.start_ui_worker.call_count, 2)

    def test_queue_navigation_requires_successful_task_launch(self):
        a = self.app
        a.tree.get_children.return_value = ()
        settings, work, pipe = Mock(), Mock(), Mock(downloads=[])
        for flag in ('closing', 'busy', 'tagging_busy'):
            setattr(a, flag, True)
            self.assertFalse(a.start(settings, work, pipeline=pipe))
            setattr(a, flag, False)
        settings.save.assert_not_called()
        settings.save.side_effect = OSError('fixture disk full')
        with patch('music_app.messagebox.showerror'):
            self.assertFalse(a.start(settings, work, pipeline=pipe))
        a.show_page.assert_not_called()
        a.queue_tabs.select.assert_not_called()
        settings.save.side_effect = None
        self.assertTrue(a.start(settings, work, pipeline=pipe))
        a.show_page.assert_called_once_with('queue')
        a.queue_tabs.select.assert_called_once_with(1)
        a.start_ui_worker.assert_called_once()

    def test_settings_write_failure_before_download_restores_controls(self):
        from music_core import Pipeline, Settings
        a = self.app
        a.service_session = None
        pipe = Pipeline(Settings(), lambda kind, value: a.events.put((kind, value)))
        pipe.settings = Mock()
        pipe.settings.save.side_effect = OSError('password=fixture-secret')
        a.download_request = pipe, [], [dict(url=A), dict(url=B)]
        a.preparing_download = True
        with patch('music_app.messagebox.showerror') as dialog:
            a.download_ready()
            detail = dialog.call_args.args[1]
        self.assertIn('保存设置失败', detail)
        self.assertNotIn('fixture-secret', detail)
        a.phase.set.assert_called_with(detail)
        a.append_log.assert_called_with(detail)
        self.assertFalse(a.busy or a.preparing_download)
        self.assertIsNone(a.download_request)
        a.start_ui_worker.assert_not_called()
        a.tree.delete.assert_not_called()
        a.set_controls.assert_called_with(True)
        a.stop_button.configure.assert_called_with(state='disabled')
        for url in (A, B):
            kind, row = a.events.get_nowait()
            self.assertEqual((kind, row['url'], row['status'], row['detail']), ('queue_item', url, '失败', detail))
        self.assertTrue(a.events.empty())

    def test_main_worker_start_failure_restores_download_and_transcode_controls(self):
        from music_core import Pipeline, Settings
        a = self.app
        a.tree.get_children.return_value = ()
        a.start_ui_worker.side_effect = RuntimeError('fixture: no thread')
        a.service_session = session = Mock()
        a.service_started_by_app = True
        a.close_download_service = Mock()
        pipe = Pipeline(Settings(), lambda kind, value: a.events.put((kind, value)))
        pipe.settings = Mock(auto_close_service_after_download=True)
        pipe.download = Mock()
        a.download_request = pipe, [], [dict(url=A), dict(url=B)]
        a.preparing_download = True
        with patch('music_app.messagebox.showerror') as dialog:
            a.download_ready()
            self.assertIsNone(a.download_request)
            self.assertFalse(a.preparing_download)
            for expected in ('queue_item', 'queue_item', 'done'):
                kind, value = a.events.get_nowait()
                self.assertEqual(kind, expected)
                a.handle_event(kind, value)
            self.assertEqual([(c.args[0]['url'], c.args[0]['status']) for c in a.update_queue_row.call_args_list],
                             [(A, '失败'), (B, '失败')])
            self.assertFalse(a.busy)
            self.assertIs(a.service_session, session)
            a.close_download_service.assert_not_called()
            pipe.download.assert_not_called()
            self.assertIn('下载服务', dialog.call_args.args[1])
            work = Mock()
            a.start(Mock(), work)
            kind, value = a.events.get_nowait()
            self.assertEqual(kind, 'done')
            a.handle_event(kind, value)
            work.assert_not_called()
            self.assertNotIn('下载服务', dialog.call_args.args[1])
        self.assertFalse(a.busy)
        self.assertEqual(a.progress.stop.call_count, 2)
        a.set_controls.assert_called_with(True)
        a.stop_button.configure.assert_called_with(state='disabled')
        self.assertTrue(all('详细报告：' not in c.args[0] for c in a.append_log.call_args_list))

    def test_task_and_report_errors_are_redacted_independently(self):
        from music_app import MusicApp
        from music_core import Pipeline, Settings
        a = self.app
        a.tree.get_children.return_value = ()
        a.start_ui_worker.side_effect = lambda work: work()
        hidden = '[含认证信息的日志行已隐藏]'
        for task, disk, expected in (
            ('password=fixture-secret', 'disk full', f'{hidden}；无法写入报告：disk full'),
            ('transcode failed', 'authorization: fixture-secret', f'transcode failed；无法写入报告：{hidden}'),
        ):
            with self.subTest(expected=expected):
                pipe = Pipeline(Settings())
                with (patch('music_core.atomic_json', side_effect=OSError(disk)),
                      patch('music_app.messagebox.showerror') as dialog):
                    MusicApp.start(a, Mock(), Mock(side_effect=RuntimeError(task)), pipeline=pipe)
                    kind, report = a.events.get_nowait()
                    self.assertEqual(kind, 'done')
                    self.assertEqual(report['fatal'], expected)
                    a.handle_event(kind, report)
                    dialog.assert_called_once_with('任务未完成', expected, parent=a.root)
                self.assertNotIn('fixture-secret', pipe.log_path.read_text(encoding='utf-8'))

    def test_report_write_failure_preserves_completed_and_stopped_counts(self):
        from music_app import MusicApp
        from music_core import Pipeline, Result, Settings
        a = self.app
        pipe = Pipeline(Settings())
        a.tree.get_children.return_value = ()
        a.start_ui_worker.side_effect = lambda work: work()
        a.close_download_service = Mock()
        settings = Mock(auto_close_service_after_download=False)

        def work(pipeline):
            pipeline.results.append(Result('fixture.wav', 'flac', '完成', 'fixture.flac'))
            pipeline.downloads.append(dict(url=A, status='完成'))
            pipeline.stop.set()

        with (patch('music_core.atomic_json', side_effect=OSError('fixture disk full')),
              patch('music_app.messagebox.showerror') as dialog):
            MusicApp.start(a, settings, work, downloading=True, pipeline=pipe)
            kind, report = a.events.get_nowait()
            self.assertEqual(kind, 'done')
            self.assertTrue(report['report_write_failed'])
            self.assertFalse(pipe.report_path.exists())
            a.handle_event(kind, report)
        self.assertFalse(a.busy)
        a.set_controls.assert_called_with(True)
        a.phase.set.assert_called_with('已停止，且发生错误 · 输出文件 1（完成 1） · 下载链接 1（完成 1）')
        dialog.assert_called_once_with('任务未完成', '无法写入报告：fixture disk full', parent=a.root)
        self.assertTrue(all('详细报告：' not in call.args[0] for call in a.append_log.call_args_list))

    def test_late_progress_preserves_stop_message_and_updates_results(self):
        a = self.app
        a.busy = True
        a.pipeline = Mock(stop=threading.Event())
        a.completed = a.total = 0
        a.tree.insert.return_value = 'r'
        row = dict(source='fixture.wav', preset='flac', output='fixture.flac', detail='', status='完成')
        a.handle_event('result', row)
        a.phase.set.assert_called_once_with('已处理 1 个输出')
        a.pipeline.stop.set()
        a.phase.set.reset_mock()
        a.handle_event('phase', '正在校验并转码')
        a.handle_event('total', 3)
        a.handle_event('result', row)
        a.phase.set.assert_not_called()
        self.assertEqual(a.completed, 2)
        a.progress.configure.assert_called_with(value=2)
        self.assertEqual(a.row_results['r'], row)

    def test_result_tag_parity_on_insert_and_in_place_update(self):
        a = self.app; a.completed = a.total = 0; a.tree.insert.return_value = 'r'
        for status in ('完成', '失败', '已取消', '待归档', '已跳过', '已验证并跳过', '其他'):
            row = dict(source='synthetic.wav', preset='aac', output='synthetic.m4a', detail='', status=status)
            a.handle_event('result', row); a.handle_event('result_updated', row)
            self.assertEqual(a.tree.insert.call_args.kwargs['tags'], status_tags(status))
            self.assertEqual(a.tree.item.call_args.kwargs['tags'], status_tags(status))


if __name__ == '__main__':
    unittest.main()
