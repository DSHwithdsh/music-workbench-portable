"""AppKit settings and conversion forms bound to the workbench controllers."""
import ctypes
import dataclasses
import json

from cache_ui import ACTIONS, CHOICES

from freac_engine import save_custom_preset
from mac_native_tags import button, control, field, label, row, table
from music_core import AUTOMATION_OPTIONS, FOLDER_LAYOUT_LABELS, SERVICE_OPTIONS
from release_notice import UPDATE_ACTIONS, enabled_update_actions, perform_update_action
from mac_service_window import service_guidance


def heading(key, title, symbol):
    return row(control("pageTitle", key, title, symbol=symbol, flex=1), height=38)


def section(title):
    return row(control("section", "", title), height=26)


def popup(key, title, choices=()):
    return control("popup", key, title, choices=list(choices), flex=1)


def value_label(key, title):
    return control("label", key, title, flex=1)


def primary(key, title, symbol):
    return control("button", key, title, accent=True, symbol=symbol)


def settings_rows():
    rows = [heading("settingsHeading", "设置", "gearshape"), section("存储位置"),
            row(control("label", "", "音乐库位置", width=104), field("output", "音乐库位置"),
                button("browse.output", "浏览…"), button("openOutput", "打开所在文件夹"))]
    rows.extend([section("下载与地区"), row(label("并行曲目数"), control("field","workers","并行曲目数",width=45),
                 control("stepper","workersStep","调整并行曲目数"), label("AMDL 商店地区"),
                 control("field","storefront","商店地区",width=62), primary("save","保存设置","checkmark")),
                 row(value_label("fieldError", "")), section("解密服务自动化")])
    for key, title in SERVICE_OPTIONS.items():
        if key != "auto_open_service_on_startup":
            rows.append(row(control("toggle", key, title)))
    rows += [row(value_label("serviceHint","请在下载服务的终端窗口登录 Apple Music。登录会话保存在本机。"),
                 button("service","打开解密服务")), section("下载后自动流水线")]
    options = [control("toggle",key,title) for key,title in AUTOMATION_OPTIONS.items()]
    rows += [row(*options[i:i+2]) for i in range(0,len(options),2)]
    rows += [row(label("整理模板"),field("organize_template","整理模板（简洁布局取文件名）")),
             row(label("下载目录层级"),popup("layout","下载目录层级",FOLDER_LAYOUT_LABELS.values()),
                 button("flatten","整理已有杂乱目录")), section("缓存与存储管理"),
             row(value_label("cacheUsage", "缓存占用")),
             row(label("缓存上限"), popup("cacheLimit", "缓存上限", CHOICES),
                 *(button(key, title) for key, title in ACTIONS.items())), section("软件更新"),
             row(value_label("updateNote","当前版本"),button("updates","检查更新"),button("notes","本版更新日志")),
             row(*(button(key, title) for key, title in UPDATE_ACTIONS.items())),
             section("当前音乐库"),row(value_label("libraryPath","音乐库位置"))]
    return rows


def convert_rows(app):
    rows = [heading("convertHeading","本地转码","waveform"),row(control("segments","mode","转码模式",
            choices=["批量转码","整轨 CUE 自动分轨"])), section("编码与质量"),
            row(popup("profile","编码预设"),value_label("quality","音质"),button("preset","保存为自定义预设"),
                button("deletePreset","删除自定义预设")),section("Hi-Res DSP")]
    items = []
    for key,title in (("sample_rate","采样率"),("bit_depth","位深"),("loudness","响度")):
        items += [label(title),popup(key,title,app.dsp_inputs[key][1].values())]
    rows += [row(*items),row(value_label("dspHint","位深作用于编码前的 PCM。Opus 固定 48 kHz；ReplayGain 写入播放增益标签。")),
             section("转码输出目录"),row(field("destination","转码输出目录", readOnly=True),
                 button("chooseOutput","选择目录…"),button("resetOutput","恢复默认"),button("openDest","打开目录")),
             row(button("folder","选择文件夹"),button("files","选择音频文件…"),
                 primary("startBatch","开始批量转码","play.fill"),tab=0),
             row(value_label("selection","输入文件夹"),tab=0),row(field("source","输入文件夹（包含子目录）"),tab=0),
             row(button("cue","选择 CUE 文件…"),primary("startCue","开始分轨并转码","play.fill"),tab=1),
             row(value_label("cueHint","选择或拖入包含 INDEX 01 的单文件 CUE。"),tab=1),
             row(table("cueTracks","CUE 音轨",[("音轨",55),("曲名",190),("艺人",130),("起始",82),("时长",82)]),height=162,tab=1)]
    return rows


def _encode(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":")).encode("utf8")


class NativeForms:
    @classmethod
    def attach(cls, bridge):
        ptr, string, num = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double
        for name, args, result in (("attach",(ptr,string),ptr),("state",(ptr,string),None),
               ("layout",(ptr,)+(num,)*6,None),("press",(ptr,string),ctypes.c_int),("snapshot",(ptr,),string),
               ("preset",(ptr,string),None),("detach",(ptr,),None)):
            function = getattr(bridge.lib,"mw_forms_"+name,None)
            if function is None:
                return None
            function.argtypes, function.restype = args,result
        handles = {}
        for key, rows in (("settings",settings_rows()),("convert",convert_rows(bridge.app))):
            handle = bridge.lib.mw_forms_attach(bridge.handle,_encode({"page":key,"rows":rows}))
            if not handle:
                for prior in handles.values():
                    bridge.lib.mw_forms_detach(prior)
                return None
            handles[key] = handle
        return cls(bridge,handles)

    def __init__(self,bridge,handles):
        self.bridge, self.app, self.lib = bridge,bridge.app,bridge.lib
        self.handles, self.frames, self.cache = handles,{},{}
        self.pending_preset = None
        self.preset_serial = 0
        for page in handles:
            getattr(self.app,page+"_fallback").pack_forget()
            for event in ("<Map>","<Configure>"):
                self.app.pages[page].bind(event,bridge._schedule_layout,add="+")

    def layout(self):
        app, root = self.app, self.app.root
        for page, handle in self.handles.items():
            view = app.pages[page]
            frame = (0,)*6
            if app.current_page == page and view.winfo_ismapped():
                frame = (view.winfo_rootx()-root.winfo_rootx(),view.winfo_rooty()-root.winfo_rooty(),
                         view.winfo_width(),view.winfo_height(),root.winfo_width(),root.winfo_height())
            if self.frames.get(page) != frame:
                self.lib.mw_forms_layout(handle,*frame)
                self.frames[page] = frame

    def state(self,page):
        a = self.app
        if page == "settings":
            values = {k:v.get() for k,v in a.vars.items()}
            values.update({k:v.get() for k,v in a.automation_vars.items()})
            values.update({k:v.get() for k,v in a.service_vars.items() if k!="auto_open_service_on_startup"})
            values.update(cacheLimit=a.storage.limit.get(), cacheUsage=a.storage.note.get())
            values.update({"enabled." + key: not a.storage.busy for key in ACTIONS})
            workers = values["workers"]
            values.update(workersStep=int(workers) if str(workers).isascii() and str(workers).isdecimal() and len(str(workers))<3 else 1,
                          layout=a.layout_box.get(),updateNote=a.update_note.get(),libraryPath=a.vars["output"].get())
            available = enabled_update_actions(getattr(a, "update_result", {}))
            values.update({"enabled." + key: key in available for key in UPDATE_ACTIONS})
            service_title, _ = service_guidance(a.service_port_state)
            values["serviceHint"] = service_title + " · 本地功能无需下载服务"
            for k,w in (("save",a.save_button),("updates",a.check_button),("service",a.settings_service_button)):
                values["enabled."+k] = not w.instate(["disabled"])
            for key, box in zip((k for k in SERVICE_OPTIONS if k!="auto_open_service_on_startup"),a.service_checkboxes):
                values["enabled."+key] = not box.instate(["disabled"])
            return {"values":values,"titles":{"service":a.service_action_text.get()}}
        values = {k:box.get() for k,(box,choices) in a.dsp_inputs.items()}
        values.update(mode=int(a.studio_mode.get()=="cue"),profile=a.profile_box.get(),quality=str(a.quality_label.cget("text")),
                      destination=a.transcode_path_text.get(),source=a.source_folder.get(),selection=str(a.selection_label.cget("text")),
                      cueHint=str(a.cue_label.cget("text")))
        values["enabled.source"] = a.source_mode.get()=="folder"
        values["enabled.startBatch"] = values["enabled.startCue"] = not a.convert_button.instate(["disabled"])
        values["enabled.deletePreset"] = not a.delete_preset_button.instate(["disabled"])
        cues = [{"id":str(k),"values":list(a.cue_tree.item(k,"values"))} for k in a.cue_tree.get_children("")]
        return {"values":values,"choices":{"profile":[p.name for p in a.profile_list]},"rows":{"cueTracks":cues}}

    def sync(self):
        self.layout()
        page = self.app.current_page
        if page not in self.handles:
            return
        state = self.state(page)
        previous = self.cache.get(page,{})
        if state == previous:
            return
        delta = {}
        for group,items in state.items():
            updates = {k:v for k,v in items.items() if previous.get(group,{}).get(k)!=v}
            if updates:
                delta[group] = updates
        # Re-select the value after rebuilding a dynamic popup.
        if "profile" in delta.get("choices",{}):
            delta.setdefault("values",{})["profile"] = state["values"]["profile"]
        self.cache[page] = state
        self.lib.mw_forms_state(self.handles[page],_encode(delta))

    def edit(self,page,key,value):
        a = self.app
        if page=="settings":
            if key=="workersStep":
                a.vars["workers"].set(str(max(1,min(10,int(value)))))
            elif key in a.vars:
                a.vars[key].set(str(value))
            elif key in a.service_vars and key!="auto_open_service_on_startup":
                a.service_vars[key].set(bool(value))
            elif key in a.automation_vars:
                a.automation_vars[key].set(bool(value))
            elif key == "cacheLimit" and value in CHOICES:
                a.storage.limit.set(value)
                a.storage.save_limit()
            elif key=="layout" and value in FOLDER_LAYOUT_LABELS.values():
                a.layout_box.set(value)
                a.save_folder_layout()
        elif key=="mode":
            a.studio_mode.set("cue" if int(value) else "batch")
            a.switch_studio_mode()
        elif key=="source" and a.source_mode.get()=="folder":
            a.source_folder.set(value)
        elif key=="profile" and value in [p.name for p in a.profile_list]:
            a.profile_box.set(value)
            a.select_profile()
        elif key in a.dsp_inputs:
            box, choices = a.dsp_inputs[key]
            if value in choices.values():
                box.set(value)
                a.select_dsp()

    def open_preset(self):
        if self.pending_preset is not None:
            return
        profile = self.app.studio_profile()
        self.pending_preset = profile
        self.preset_serial += 1
        spec = {"serial": self.preset_serial}
        for field_name,title,options in (("compression","FLAC 压缩等级",range(9)),
                ("bitrate","码率（kb/s）",()),("vbr_quality","VBR 质量",range(10))):
            value = getattr(profile,field_name)
            if value is not None:
                spec.update(field=field_name,label=title,options=list(map(str,options)),value=str(value))
                break
        self.lib.mw_forms_preset(self.handles["convert"],_encode(spec))

    def commit_preset(self, data):
        profile = self.pending_preset
        if profile is None or not isinstance(data, dict) or data.get("serial") != self.preset_serial:
            return
        response = {"serial": self.preset_serial}
        try:
            name = data.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("请输入预设名称。")
            key = next((k for k in ("compression","bitrate","vbr_quality") if getattr(profile,k) is not None),None)
            changes = {}
            if key:
                quality = str(data.get("quality", "")).strip()
                if not quality.isascii() or not quality.isdecimal() or len(quality) > 4:
                    raise ValueError("质量参数须为整数。")
                changes[key] = int(quality)
            settings = dataclasses.replace(self.app.settings)
            save_custom_preset(settings, name, profile, **changes)
            settings.save()
        except (ValueError, OSError) as exc:
            message = str(exc)
            response.update(result="error", message=message)
            if isinstance(exc, ValueError):
                response["field"] = "name" if "名称" in message else "quality"
        else:
            self.pending_preset = None
            self.app.settings = settings
            response["result"] = "ok"
        self.lib.mw_forms_preset(self.handles["convert"], _encode(response))
        if response["result"] == "ok":
            self.app.refresh_profiles()

    def receive(self,event):
        page,key = event.get("page"),event.get("key")
        if page not in self.handles or not isinstance(key, str):
            return
        if page == "convert" and event.get("type") == "action" and key == "cancelPreset":
            data = event.get("value")
            if isinstance(data, dict) and data.get("serial") == self.preset_serial:
                self.pending_preset = None
            return
        if page != self.app.current_page:
            return
        a = self.app
        if event.get("type")=="edit":
            self.edit(page,key,event.get("value"))
        elif event.get("type")=="action":
            if key == "browse.output":
                a.browse_library()
            elif page == "convert" and key == "commitPreset":
                self.commit_preset(event.get("value"))
            elif page == "settings" and key in ACTIONS:
                a.storage.run(key)
            elif page == "settings" and key in UPDATE_ACTIONS:
                perform_update_action(a, key)
            else:
                actions = {"openOutput":a.open_output,"save":a.save_button.invoke,"service":a.settings_service_button.invoke,
                     "flatten":a.flatten_legacy,"updates":a.check_button.invoke,"notes":a.release_notice.show,
                     "preset":self.open_preset,"deletePreset":a.delete_preset_button.invoke,"chooseOutput":a.choose_transcode_output,
                     "resetOutput":lambda:a.set_transcode_output(""),"openDest":lambda:a.open_folder(a.convert_destination()),
                     "folder":a.choose_source_folder,"files":a.choose_files,"cue":a.choose_cue,
                     "startBatch":a.convert_button.invoke,"startCue":a.convert_button.invoke}
                if key in actions:
                    actions[key]()
        self.sync()

    def snapshot(self):
        return {page:json.loads(self.lib.mw_forms_snapshot(h)) for page,h in self.handles.items()}

    def press(self,page,key,kind="action",value=None):
        return bool(self.lib.mw_forms_press(self.handles[page],_encode(dict(key=key,type=kind,value=value))))

    def close(self):
        for handle in self.handles.values():
            self.lib.mw_forms_detach(handle)
        self.handles.clear()


def verify_native_forms(app,report):
    """Exercise the installed controls and confirm edits reach their existing models."""
    import hashlib
    from pathlib import Path
    from unittest.mock import patch
    from mac_ui_acceptance import wait_for
    native, root = app.native_glass.forms, app.root
    original_page, mode = app.current_page, app.studio_mode.get()
    workers, region = app.vars["workers"].get(), app.vars["storefront"].get()
    automation = next(iter(app.automation_vars))
    enabled = app.automation_vars[automation].get()
    original_profile = app.settings
    limit, usage = app.storage.limit.get(), app.storage.note.get()
    fixture, shots = None, {}

    def visit(page):
        app.show_page(page)
        root.update()
        native.sync()
        wait_for(root,lambda:native.snapshot()[page]["visible"],"Missing native "+page)
        assert not getattr(app,page+"_fallback").winfo_ismapped()
        return native.snapshot()[page]

    def capture(page,theme):
        path = Path(report).with_name(f"{Path(report).stem}-forms-{page}-{theme}.png")
        app.native_glass.set_appearance(theme)
        root.update()
        assert app.native_glass.capture_png(path)
        assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        shots[page+"-"+theme] = {"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}

    try:
        settings = visit("settings")
        assert settings["classes"]["workersStep"] == "NSStepper"
        assert settings["classes"]["output"] == "NSTextField"
        assert not {"freac", "amdl_root"}.intersection(settings["classes"])
        assert settings["classes"]["layout"] == "NSPopUpButton"
        assert settings["classes"][automation] == "NSButton"
        assert native.press("settings","workersStep","edit",7)
        wait_for(root,lambda:app.vars["workers"].get()=="7","Parallelism stepper did not update the model")
        assert native.press("settings","storefront","edit","gb")
        wait_for(root,lambda:app.vars["storefront"].get()=="gb","Storefront did not update the model")
        assert native.press("settings",automation,"edit",not enabled)
        wait_for(root,lambda:app.automation_vars[automation].get()!=enabled,"Native automation checkbox failed")
        with patch.object(app,"browse_library") as choose:
            assert native.press("settings","browse.output")
            wait_for(root,lambda:choose.called,"Browse did not reach the directory chooser")
            choose.assert_called_once_with()
        for theme in ("light","dark"):
            capture("settings",theme)

        # Keep this rehearsal independent from the configured library, even
        # when a developer runs --gui-smoke with an existing user profile.
        import tempfile
        assert settings["classes"]["cacheLimit"] == "NSPopUpButton"
        assert settings["classes"]["cacheUsage"] == "NSTextField"
        assert all(settings["classes"][key] == "NSButton" for key in ACTIONS)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            item = base / "cache" / "fixture.bin"
            item.parent.mkdir()
            item.write_bytes(bytes(1024 ** 2))
            kept = base / "Music" / "fixture.wav"
            kept.parent.mkdir()
            kept.write_bytes(b"fixture")
            private = dataclasses.replace(original_profile, output=str(kept.parent), transcode_output="")
            with (patch.object(app, "settings", private), patch.object(app.storage, "root", base),
                  patch.object(tempfile, "gettempdir", return_value=str(base)),
                  patch.object(type(app.settings), "save") as save):
                megabytes = 128 if private.cache_max_mb != 128 else 512
                assert native.press("settings", "cacheLimit", "edit", f"{megabytes} MB")
                wait_for(root, lambda: app.settings.cache_max_mb == megabytes, "Native cache limit did not save")
                save.assert_called_once()
                assert native.press("settings", "refreshCache")
                wait_for(root, lambda: not app.storage.busy and "1.00 MB" in app.storage.note.get(),
                         "Cache usage did not refresh")
                native.sync()
                assert "1.00 MB" in native.snapshot()["settings"]["values"]["cacheUsage"]
                assert native.press("settings", "cacheLimit", "reveal")
                for theme in ("light", "dark"):
                    capture("storage", theme)
                with patch("cache_ui.messagebox.askyesno", return_value=False) as confirm:
                    assert native.press("settings", "cleanBackups")
                    wait_for(root, lambda: confirm.called, "Backup removal did not ask first")
                    assert not app.storage.busy
                assert native.press("settings", "clearCache")
                wait_for(root, lambda: not app.storage.busy and "已释放" in app.storage.note.get(),
                         "The cache clear button did not finish")
                assert not item.exists() and kept.read_bytes() == b"fixture"

        conversion = visit("convert")
        assert conversion["classes"]["mode"] == "NSSegmentedControl"
        assert conversion["classes"]["profile"] == "NSPopUpButton"
        assert conversion["classes"]["source"] == "NSTextField"
        with patch.object(type(app.settings),"save"):
            target = next(p.name for p in app.profile_list if p.name!=app.profile_box.get())
            assert native.press("convert","profile","edit",target)
            wait_for(root,lambda:app.studio_profile().name==target,"Preset controller did not select the new profile")
            choices = app.dsp_inputs["sample_rate"][1]
            rate = next(k for k in choices if k!=app.settings.dsp_sample_rate)
            assert native.press("convert","sample_rate","edit",choices[rate])
            wait_for(root,lambda:app.settings.dsp_sample_rate==rate,"DSP selection failed")
        assert native.press("convert","mode","edit",1)
        wait_for(root,lambda:app.studio_mode.get()=="cue","CUE mode did not reach the conversion controller")
        fixture = app.cue_tree.insert("","end",values=("01","第一轨","测试艺人","00:00.000","00:32.000"))
        native.sync()
        cue = native.snapshot()["convert"]
        assert cue["shown"]["cueTracks"] and not cue["shown"]["startBatch"]
        assert cue["classes"]["cueTracks"] == "MWTagTable" and cue["tables"]["cueTracks"]["columns"] == 5
        assert cue["tables"]["cueTracks"]["count"] == len(app.cue_tree.get_children(""))
        for theme in ("light","dark"):
            capture("convert",theme)
        return {"classes":{"settings":settings["classes"],"convert":cue["classes"]},"screenshots":shots,
                "verified":["native_workers","storefront","automation","browse","presets","DSP","CUE mode","CUE table",
                            "cache_limit", "cache_usage", "cache_clear", "backup_cancel"]}
    finally:
        if fixture:
            app.cue_tree.delete(fixture)
        app.vars["workers"].set(workers)
        app.vars["storefront"].set(region)
        app.automation_vars[automation].set(enabled)
        app.settings = original_profile
        app.storage.limit.set(limit)
        app.storage.note.set(usage)
        app.refresh_profiles()
        app.studio_mode.set(mode)
        app.switch_studio_mode()
        app.native_glass.set_appearance("system")
        app.show_page(original_page)
        native.sync()
