"""AppKit adapter contract tests: no Tk root, NSApplication, network or filesystem actions."""
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, Mock

from mac_native_discover import NativeDiscover
from mac_native_library import NativeLibrary
from mac_native_tags import _tag_row
from mac_task_tables import NativeTaskTables, task_drag_path


class BridgeContract(unittest.TestCase):
    def test_drag_exports_only_absolute_published_output(self):
        path = '/合成 乐库/曲目.flac'
        for status in ('完成', '已跳过', '已验证并跳过'):
            with self.subTest(status=status):
                self.assertEqual(task_drag_path({'status': status, 'output': path}), path)
        for row in ({'status': '待归档', 'output': path}, {'status': '失败', 'output': path},
                    {'status': '完成', 'source': path}, {'status': '完成', 'output': 'relative.flac'},
                    {'status': '完成', 'output': '/invalid\0.flac'}):
            with self.subTest(row=row):
                self.assertEqual(task_drag_path(row), '')

    def test_context_menu_tracks_clicked_selection_until_idle(self):
        table = NativeTaskTables.__new__(NativeTaskTables)
        table.handle, table.app = 1, Mock(closing=False)
        table.app.root.grab_current.return_value = None
        table.app.root.winfo_rootx.return_value = table.app.root.winfo_rooty.return_value = 0
        tree = Mock()
        table.trees, table.active_view = {'downloads': tree}, lambda: 'downloads'
        event = dict(type='context', view='downloads', id='A', focus='A', selected=['A', 'B'], root_x=3, root_y=4)
        tree.selection.return_value = ('B',)
        tree.focus.return_value = 'A'
        table.activate(event)
        table.app.queue_menu.tk_popup.assert_not_called()
        tree.selection.return_value = ('B', 'A')
        tree.focus.return_value = 'B'
        table.activate(event)
        table.app.queue_menu.tk_popup.assert_not_called()
        tree.focus.return_value = 'A'
        table.activate(event)
        table.app.queue_menu.tk_popup.assert_called_once_with(3, 4)

    def discovery(self):
        d = NativeDiscover.__new__(NativeDiscover)
        d.app = app = Mock(current_page="discover")
        d.sync = Mock()
        app.catalog_tree.exists.side_effect = {"iid-a", "iid-c"}.__contains__
        app.catalog_tree.selection.return_value = ("iid-c",)
        return d, app

    def test_discovery_key_action_selects_exact_ids(self):
        d, app = self.discovery()
        app.selected_catalog_links.return_value = ["url-a", "url-c"]
        d.receive({"type": "queueSelected", "ids": ["iid-a", "iid-c"]})
        app.catalog_tree.selection_set.assert_called_once_with(["iid-a", "iid-c"])
        app.queue_links.assert_called_once_with(["url-a", "url-c"])
        d.receive({"type": "expand", "ids": ["iid-c"]})
        app.expand_album.assert_called_once_with()

    def test_removed_discovery_row_does_not_queue_another_item(self):
        d, app = self.discovery()
        d.receive({"type": "queueSelected", "ids": ["old-iid", "iid-c"]})
        app.queue_links.assert_not_called()
        app.catalog_tree.selection_set.assert_not_called()

    def library(self):
        lib = NativeLibrary.__new__(NativeLibrary)
        lib.handle, lib.app, lib.browser = 1, Mock(closing=False, current_page="library"), Mock()
        lib.browser.view.get.return_value = "曲目列表"
        lib.browser.visible = [{"path": "/合成/乙.flac"}, {"path": "/合成/甲.flac"}]
        lib.sync = Mock()
        return lib

    def test_library_identity_survives_reorder(self):
        lib = self.library()
        lib.receive({"action": "selection", "id": "/合成/甲.flac", "selected": ["/合成/甲.flac"]})
        lib.browser.tree.selection_set.assert_called_once_with(["1"])
        lib.browser.tree.focus.assert_called_once_with("1")

    def test_library_stale_path_aborts_entire_command(self):
        lib = self.library()
        lib.receive({"action": "delete", "id": "/合成/甲.flac", "selected": ["/合成/甲.flac", "/合成/旧.flac"]})
        lib.browser.delete_selected.assert_not_called()
        lib.browser.tree.selection_set.assert_not_called()

    def test_track_delete_after_switch_does_not_target_album(self):
        lib = self.library()
        lib.browser.view.get.return_value = '专辑网格'
        lib.by_cover = {'/合成/甲.flac': '合成专辑'}
        lib.receive({'action': 'delete', 'id': '/合成/甲.flac', 'selected': ['/合成/甲.flac']})
        lib.browser.delete_selected.assert_not_called()

    def test_tag_status_always_sent_including_reused_default(self):
        model = Mock()
        for tags, color in [(('even', 'ok'), 'success'), (('odd', 'review'), 'warning'),
                            (('odd', 'error'), 'error'), (('even',), 'label')]:
            with self.subTest(tags=tags):
                model.item.return_value = dict(values=(7, '样例'), tags=tags)
                self.assertEqual(_tag_row(model, 'iid'), dict(id='iid', values=['7', '样例'], color=color))

    def test_task_state_precedence_and_empty_list_payload(self):
        t = NativeTaskTables.__new__(NativeTaskTables)
        tree = MagicMock(scroll_target=None, reset_needed=True)
        ids = {'A': ('canceled', 'skipped'), 'B': ('pending', 'review'), 'C': ('skipped',), 'D': ('ok',),
               'E': ('failed',), 'F': ('等待中',)}
        tree.get_children.return_value = list(ids)
        tree.item.side_effect = lambda i: dict(tags=ids[i], values=(i,))
        tree.focus.return_value = ''; tree.selection.return_value = ()
        t.handle = 1; t.trees = {'results': tree}; t.view = 'results'; t.selection = None
        t.active_view = lambda: 'results'; t.layout = Mock(); t.lib = NS(mw_table_state=Mock())
        t.app = NS(row_results={'D': {'status': '完成', 'output': '/合成 乐库/结果.flac'}})
        t.sync()
        rows = json.loads(t.lib.mw_table_state.call_args.args[1])['rows']
        self.assertEqual([r['state'] for r in rows], ['cancelled', 'review', 'muted', 'success', 'failed', 'waiting'])
        self.assertEqual({r['id']: r['dragPath'] for r in rows if r['dragPath']}, {'D': '/合成 乐库/结果.flac'})
        tree.get_children.return_value = []
        t.sync()
        self.assertEqual(json.loads(t.lib.mw_table_state.call_args.args[1])['rows'], [])


if __name__ == '__main__':
    unittest.main()
