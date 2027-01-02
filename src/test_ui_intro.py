"""Windows workbench introductions, template pickers, DSP controls and modal dialogs."""
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from apple_music_ui import AppleMusicApp
from freac_engine import DspOptions, save_custom_preset
from music_core import Settings
from template_picker import CUSTOM_LABEL, DEFAULT_TEMPLATE, TEMPLATE_PRESETS, TemplatePicker


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


class WorkbenchIntroTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.close_root)
        self.errors = []
        self.root.report_callback_exception = lambda kind, error, tb: self.errors.append(error)
        self.enterContext(patch.object(Settings, "load", return_value=Settings()))
        self.enterContext(patch.object(Settings, "save"))
        self.app = AppleMusicApp(self.root, interactive=False)
        self.root.update()

    def close_root(self):
        # Cancel recurring polls before the next test creates its Tk interpreter.
        for timer in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.tk.call("after", "cancel", timer)
        self.root.destroy()
        self.assertEqual(self.errors, [])

    def test_settings_template_preset_and_preview(self):
        picker = self.app.template_picker
        self.assertIsInstance(picker, TemplatePicker)
        self.assertFalse(picker.custom_frame.winfo_manager())
        picker.preset_box.set("艺人 - 歌名")
        picker.preset_box.event_generate("<<ComboboxSelected>>")
        self.assertEqual(self.app.vars["organize_template"].get(), "{artist} - {title}")
        self.assertEqual(self.app.read_settings().organize_template, "{artist} - {title}")
        self.assertEqual(picker.preview_label.cget("text"), "示例：周杰伦 - 以父之名.flac")

    def test_custom_template_chips_validation_and_reset(self):
        picker = self.app.template_picker
        variable = self.app.vars["organize_template"]
        picker.preset_box.set(CUSTOM_LABEL)
        picker.preset_box.event_generate("<<ComboboxSelected>>")
        self.assertEqual(picker.custom_frame.winfo_manager(), "pack")
        buttons = {w.cget("text"): w for w in descendants(picker.custom_frame) if isinstance(w, ttk.Button)}
        buttons["清空"].invoke()
        self.assertEqual(variable.get(), "")
        for label in ("+ 专辑", "目录 /", "+ 曲目号", "连接 -", "+ 歌名"):
            buttons[label].invoke()
        self.assertEqual(variable.get(), "{album}/{track:02d} - {title}")
        self.assertEqual(picker.preview_label.cget("text"), "示例：叶惠美/01 - 以父之名.flac")
        picker.entry.icursor(0)
        with patch.object(picker.entry, "focus_get", return_value=picker.entry):
            buttons["+ 年份"].invoke()
        self.assertEqual(variable.get(), "{year}{album}/{track:02d} - {title}")
        variable.set("{unknown}")
        self.assertEqual(picker.preset_box.get(), CUSTOM_LABEL)
        self.assertTrue(picker.preview_label.cget("text").startswith("模板提示："))
        buttons["恢复默认"].invoke()
        self.assertEqual(variable.get(), DEFAULT_TEMPLATE)
        self.assertEqual(picker.preset_box.get(), TEMPLATE_PRESETS[0][0])
        self.assertEqual(picker.preview_label.cget("text"), "示例：周杰伦/叶惠美/01 - 以父之名.flac")

    def test_existing_custom_template_and_trace_cleanup(self):
        variable = tk.StringVar(self.root, value="{track}. {title}")
        picker = TemplatePicker(self.root, variable)
        self.assertEqual(picker.preset_box.get(), CUSTOM_LABEL)
        self.assertEqual(picker.custom_frame.winfo_manager(), "pack")
        picker.custom_button.invoke()
        self.assertFalse(picker.custom_frame.winfo_manager())
        picker.destroy()
        self.assertFalse(variable.trace_info())
        variable.set(DEFAULT_TEMPLATE)

    def test_organizer_template_sync_and_plan_invalidation(self):
        panel = self.app.tag_panel
        picker = panel.template_picker
        self.assertIsInstance(picker, TemplatePicker)
        self.assertIn(picker, descendants(panel.tabs["重命名与提取"]))
        version = panel.plan_version
        picker.preset_box.set("仅歌名")
        picker.preset_box.event_generate("<<ComboboxSelected>>")
        self.assertEqual(panel.template.get(), "{title}")
        self.assertEqual(panel.plan_version, version + 1)
        panel.template.set("{disc:02d}/{genre}/{title}")
        self.assertEqual(picker.entry.get(), panel.template.get())
        self.assertEqual(picker.preset_box.get(), CUSTOM_LABEL)
        self.assertEqual(picker.preview_label.cget("text"), "示例：01/流行/以父之名.flac")

    def test_restore_modal_child_ignores_non_root_events(self):
        child = tk.Toplevel(self.root)
        self.root.update()
        child.grab_set()
        child.iconify()
        self.root.update()
        event = tk.Event()
        event.widget = self.app.template_picker.entry
        with patch.object(child, "lift", wraps=child.lift) as lift:
            self.app.restore_modal_child(event)
            lift.assert_not_called()
            self.assertEqual(child.state(), "iconic")
            self.app.restore_modal_child()
            lift.assert_called_once_with()
            self.assertEqual(child.state(), "normal")
            self.assertIs(self.root.grab_current(), child)

    def test_dsp_toggle_and_live_summary(self):
        app = self.app
        self.assertFalse(app.dsp_card.winfo_manager())
        self.assertEqual(app.dsp_toggle_button.cget("text"), "高级 DSP 选项 ▾")
        self.assertEqual(app.dsp_summary.cget("text"), "当前：采样率 保持原样 · 位深 保持原样 · 响度 关闭")
        app.toggle_dsp()
        self.assertEqual(app.dsp_card.winfo_manager(), "pack")
        self.assertEqual(app.dsp_toggle_button.cget("text"), "高级 DSP 选项 ▴")
        widgets = app.pages["convert"].pack_slaves()
        self.assertIs(widgets[widgets.index(app.dsp_card) + 1], app.convert_output_bar)
        app.dsp_toggle_button.invoke()
        self.assertFalse(app.dsp_card.winfo_manager())
        self.assertEqual(app.dsp_toggle_button.cget("text"), "高级 DSP 选项 ▾")

        for key, value, summary in (
            ("sample_rate", "48000", "当前：采样率 48 kHz · 位深 保持原样 · 响度 关闭"),
            ("bit_depth", "24", "当前：采样率 48 kHz · 位深 24-bit · 响度 关闭"),
            ("loudness", "replaygain", "当前：采样率 48 kHz · 位深 24-bit · 响度 ReplayGain"),
        ):
            box, choices = app.dsp_inputs[key]
            box.set(choices[value])
            box.event_generate("<<ComboboxSelected>>")
            self.assertEqual(getattr(app.settings, "dsp_" + key), value)
            self.assertEqual(app.dsp_summary.cget("text"), summary)
            self.assertFalse(app.dsp_card.winfo_manager())

    def test_custom_profile_refreshes_collapsed_summary(self):
        app = self.app
        settings = Settings()
        preset = save_custom_preset(settings, "测试预设", "flac", dsp=DspOptions("44100", "16", "ebu_r128"))
        app.settings.transcode_presets = settings.transcode_presets
        app.refresh_profiles()
        app.profile_box.set(preset.name)
        app.profile_box.event_generate("<<ComboboxSelected>>")
        self.assertEqual(app.dsp_summary.cget("text"), "当前：采样率 44.1 kHz · 位深 16-bit · 响度 EBU R128")
        self.assertFalse(app.dsp_card.winfo_manager())

    def test_guide_pages_and_close(self):
        guide = self.app.show_guide()
        self.root.update()
        self.assertIsInstance(guide, tk.Toplevel)
        self.assertEqual(guide.title(), "Music 工作台 · 功能导览")
        self.assertEqual(str(guide.transient()), str(self.root))
        labels = [w.cget("text") for w in descendants(guide) if isinstance(w, (tk.Label, ttk.Label))]
        for name in ("搜索发现", "我的音乐库", "标签与歌词", "下载与任务", "本地转码", "扩展中心", "设置"):
            self.assertIn(name, labels)
        self.assertIn("离线可用", labels)
        self.assertIn("解密服务", "".join(labels))
        close, = [w for w in descendants(guide) if isinstance(w, (tk.Button, ttk.Button))]
        self.assertEqual(close.cget("text"), "知道了")
        self.assertEqual(close.cget("style"), "Accent.TButton")
        close.invoke()
        self.root.update()
        self.assertFalse(guide.winfo_exists())

    def test_page_intros_and_transfer_menus(self):
        library, tags = self.app.library, self.app.tag_panel
        for panel, title, intro in (
            (library, "我的音乐库", "浏览、筛选并试听本地音乐库；双击播放，右键曲目或专辑可编辑标签、转码、定位文件或发送到 Navidrome。"),
            (tags, "标签与歌词", "离线编辑元数据、管理封面与歌词、批量重命名整理；支持在线自动匹配补全，无需开启解密服务。"),
            (self.app.pages["queue"], "下载与任务", "粘贴 Apple Music 链接或从「搜索发现」加入任务；支持失败重试、一键定位成品文件及查看实时日志。"),
            (self.app.pages["convert"], "本地转码", "离线批量将本地音频转为 FLAC / AAC / Opus，或将整轨 CUE 自动分轨；无需开启解密服务。"),
            (self.app.pages["settings"], "设置", "管理音乐库路径、解密服务登录、下载后自动化、缓存清理与软件更新。"),
        ):
            with self.subTest(title=title):
                row, subtitle = panel.pack_slaves()[:2]
                heading = row.pack_slaves()[0]
                self.assertEqual(heading.cget("style"), "Heading.TLabel")
                self.assertEqual(heading.cget("text"), title)
                self.assertEqual(subtitle.cget("style"), "Muted.TLabel")
                self.assertEqual(subtitle.cget("text"), intro)
                if panel in (library, tags):
                    self.assertTrue(any(w.pack_info()["side"] == "right" for w in row.pack_slaves()))
        for menu in (library.track_menu, library.album_menu, tags.track_menu):
            self.assertEqual(menu.type("发送到「本地转码」"), "command")


if __name__ == "__main__":
    unittest.main()
