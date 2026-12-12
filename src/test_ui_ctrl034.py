"""Headless controller regressions. No Tk root, service, network or system events."""
import queue
import threading
import unittest
from unittest.mock import Mock, patch

from apple_music_ui import AppleMusicApp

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
        a.preparation_pipe = a.catalog_request_key = None
        a.art_timer = a.preview_timer = None
        a.closing = a.busy = a.preparing_download = False
        a.interactive = True
        a.current_item, a.current_url, a.catalog_mode = {}, A, 'playlist'
        a.art_generation = a.catalog_generation = 0
        a.links = Draft('')
        for name in ('root phase catalog_note album_kind album_title album_artist album_detail album_download_button '
                     'track_download_button stop_button catalog_tree reset_cover start_ui_worker queue_tabs show_page '
                     'update_queue_row set_controls read_settings get_presets append_log progress tree').split():
            setattr(a, name, Mock())
        a.catalog_tree.get_children.return_value = []
        a.query, a.catalog_country, a.search_type = Mock(), Mock(), Mock()
        a.query.get.return_value, a.catalog_country.get.return_value, a.search_type.get.return_value = A, 'cn', '综合'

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
            a.art_image = None; a.handle_catalog_event('art', 1, b'old')
            self.assertIsNone(a.art_image); self.assertEqual(a.links.text, '')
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

    def test_download_preparation_worker_start_failure_releases_controls(self):
        a = self.app
        pipe = Mock(stop=threading.Event())
        a.start_ui_worker.side_effect = RuntimeError('fixture: thread did not start')
        detail = '下载准备未能启动，可重试失败链接'
        with (patch('apple_music_ui.Pipeline', return_value=pipe),
              patch('apple_music_ui.resolve_download_items') as resolve,
              patch('music_core.service_status') as probe,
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

    def test_stop_while_waiting_for_service_records_unstarted_links(self):
        from music_core import Pipeline
        a = self.app
        items = [{'url': 'fixture-a'}, {'url': 'fixture-b'}]
        pipe = Mock(downloads=[])
        pipe.record_unstarted_download.side_effect = lambda item: Pipeline.record_unstarted_download(pipe, item)
        pipe.wait_for_service.return_value = False
        a.service_process = None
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
        a.service_process = None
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

    def test_verification_skips_published_only_for_completed_preparation(self):
        a = self.app
        a.queue_tree = Mock(); pipe = Mock(stop=threading.Event())
        item = {'url': A, 'status': '已跳过'}
        def build_pipe(settings, emit):
            pipe.prepare_downloads.side_effect = lambda _: (emit('queue_item', item), [])[1]
            return pipe
        with (patch('apple_music_ui.Pipeline', side_effect=build_pipe),
              patch('apple_music_ui.resolve_download_items', return_value=[{'url': A}]),
              patch('music_core.service_status') as probe, patch.object(a, 'start') as start):
            a.start_download([A]); a.start_ui_worker.call_args.args[0]()
            self.assertTrue(a.events.empty()); a.handle_catalog_event(*a.catalog_events.get_nowait())
            a.handle_event(*a.events.get_nowait()); a.update_queue_row.assert_called_with(item)
            self.assertFalse(a.preparing_download); self.assertIsNone(a.preparation_pipe)
            probe.assert_not_called(); start.assert_called_once()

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
        with patch('apple_music_ui.artwork_png', return_value=b'cover') as fetch:
            a.set_hero(dict(kind='song', trackId=2, trackName='Second'))
            a.root.after.call_args.args[1]()
            self.assertEqual(fetch.call_args.args[0]['trackId'], 2)
            self.assertEqual(a.catalog_events.get_nowait(), ('art', a.art_generation, b'cover'))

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
        a.service_process = None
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

    def test_task_and_report_errors_are_redacted_independently(self):
        from music_app import MusicApp
        from music_core import Pipeline, Settings
        a = self.app
        a.tree.get_children.return_value = ()
        a.start_ui_worker.side_effect = lambda work, **kwargs: work()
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

    def test_report_write_failure_preserves_completed_and_stopped_counts(self):
        from music_app import MusicApp
        from music_core import Pipeline, Result, Settings
        a = self.app
        pipe = Pipeline(Settings())
        a.tree.get_children.return_value = ()
        a.start_ui_worker.side_effect = lambda work, **kwargs: work()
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

    def test_cancel_after_resolution_before_event_does_not_start_service(self):
        a = self.app
        pipe = Mock(stop=threading.Event())
        a.start_ui_worker.side_effect = lambda work: work()
        pipe.prepare_downloads.return_value = [dict(url=A)]
        with (patch('apple_music_ui.Pipeline', return_value=pipe),
              patch('apple_music_ui.resolve_download_items', return_value=[dict(url=A)]),
              patch.object(a, 'open_service') as launch):
            a.start_download([A])
            a.request_stop()
            a.handle_catalog_event(*a.catalog_events.get_nowait())
            self.assertFalse(a.preparing_download)
            self.assertIsNone(a.preparation_pipe)
            a.update_queue_row.assert_called_with(dict(url=A, status='已取消', detail='已取消下载准备'))
            launch.assert_not_called()

    def test_history_keeps_separate_transcode_destination_and_hides_staging(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        a = self.app
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        for name in ('logs', 'library', 'encoded'):
            (base / name).mkdir()
        a.vars = {'output': Mock()}
        a.vars['output'].get.return_value = str(base / 'library')
        a.settings = Mock(transcode_output=str(base / 'encoded'))
        paths = ('encoded/out.flac', 'library/.staging/tmp.flac', 'other/out.flac')
        items = [dict(source='demo', preset='flac', output=str(base / path), status='完成', detail='') for path in paths]
        items.extend([None, dict(output={})])
        (base / 'logs/task.json').write_text(json.dumps(dict(results=items)), encoding='utf-8')
        a.tree.insert.side_effect = ['finished', 'staged']
        with patch('apple_music_ui.ROOT', base):
            a.load_recent()
        self.assertEqual(a.row_results['finished']['output'], str(base / paths[0]))
        self.assertEqual(a.row_results['staged']['output'], '')
        self.assertEqual(a.row_results['staged']['status'], '待归档')
        self.assertEqual(a.tree.insert.call_count, 2)

    def test_worker_start_failure_returns_to_idle_without_claiming_report(self):
        from music_core import Settings, Pipeline
        a = self.app
        a.tree.get_children.return_value = ()
        a.start_ui_worker.side_effect = RuntimeError('unable to create thread')
        pipe = Pipeline(Settings(), lambda *event: a.events.put(event))
        self.assertFalse(a.start(Mock(), Mock(), pipeline=pipe, pending=[dict(url=A)]))
        with patch('music_app.messagebox.showerror'):
            a.drain_events(a.events, a.handle_event)
        self.assertFalse(a.busy)
        self.assertEqual(a.last_report['downloads'][0]['status'], '失败')
        a.set_controls.assert_called_with(True)
        self.assertFalse(any('详细报告' in c.args[0] for c in a.append_log.call_args_list))
