"""AppKit presentation for the tag controller, including candidate selection sheets."""
import base64
import ctypes
import json
from pathlib import Path
from tkinter import filedialog

from music_catalog import fetch_artwork
from music_matching import lyric_text
from music_tags import FolderLyric, read_folder_lyric, resize_image
from music_tags_ui import KEEP, LABELS, TEMPLATES
from mac_page_symbols import ACTION_SYMBOLS, TAB_SYMBOLS

TABS = ("标签编辑", "封面管理", "歌词编辑", "重命名与提取")
CONTEXT = (("定位文件", "reveal"), ("试听此曲目", "play"), ("自动匹配所选标签与歌词", "match"),
           ("批量内嵌同名 LRC", "batchLRC"), ("发送到「本地转码」", "convert"), ("复制完整文件路径", "copy"),
           ("复制所在文件夹路径", "copyFolder"), ("从当前列表移除（不删文件）", "remove"))
OPTIONS = {"overwrite": "更新已有标签", "replace_lyrics": "替换已有歌词／LRC", "cover": "补全封面",
           "only_confident": "仅写入高置信度或确认项", "auto_apply": "匹配后自动补全"}
TRACK_COLUMNS = (("文件", 220), ("歌名", 160), ("艺人", 120), ("标签匹配", 95), ("歌词匹配", 100), ("结果", 180))
# Semantic row state and the AppKit colour role it maps to. The Tk rows already
# carry both through their tags; the native table only received the text.
ROW_STATES = (("error", ("error", "failed", "失败")), ("ok", ("ok",)), ("review", ("review",)))
ROW_COLORS = {"ok": "success", "review": "warning", "error": "error", "normal": "label"}


def control(kind, key, title="", **attributes):
    return dict(kind=kind, id=key, title=title, **attributes)


def button(key, title):
    return control("button", key, title, symbol=ACTION_SYMBOLS.get(title, ""))


def label(text):
    return control("label", "", text)


def field(key, title, **attributes):
    return control("field", key, title, flex=1, **attributes)


def table(key, title, columns, **extra):
    return control("table", key, title, flex=1, columns=columns, **extra)


def row(*items, height=30, tab=-1, grow=0, minheight=0):
    """grow/minheight let a table row take the height the page has left over."""
    return dict(items=items, height=height, tab=tab, grow=grow, minheight=minheight)


def page_rows():
    rows = [
        row(control("symbol", "headingIcon", "标签", symbol="tag", width=24),
            control("heading", "heading", "MusicTag Studio", flex=1), button("reveal", "打开所在文件夹"),
            button("pickFolder", "选择文件夹"), button("pickFiles", "选择文件"), height=38),
        row(field("folder", "音乐文件夹路径"), button("scan", "读取文件夹"), button("stop", "停止")),
        row(table("tracks", "音频文件", TRACK_COLUMNS, multiple=True, menu=CONTEXT), height=150, grow=1, minheight=110),
        row(control("segments", "tabs", "编辑区域", choices=TABS, symbols=[TAB_SYMBOLS[tab] for tab in TABS])),
        row(control("label", "selection", "", flex=1),
            control("checkmenu", "clear", "清空字段", choices=list(LABELS.values())), tab=0),
    ]
    fields = list(LABELS.items())
    for n in range(0, len(fields), 3):
        controls = []
        for key, title in fields[n:n + 3]:
            controls.extend((label(title), field("tag." + key, title)))
        rows.append(row(*controls, tab=0))
    rows.extend((
        row(button("saveFields", "保存标签"), button("match", "自动匹配"), button("candidates", "候选与预览"),
            button("write", "写入匹配"), button("options", "匹配选项"), button("restore", "恢复备份"), tab=0),
        row(control("image", "art", "专辑封面", width=146), control("label", "coverInfo", "", flex=1),
            height=148, tab=1),
        row(label("检索词"), field("coverQuery", "封面检索词"), tab=1),
        row(control("toggle", "limitCover", "限制尺寸 ≤ 1000px（车机兼容）"), tab=1),
        row(button("searchCover", "搜索 Apple Music 封面"), button("importCover", "本地图片替换"),
            button("saveCover", "导出封面"), tab=1),
        row(control("label", "lyricsSource", "跟随歌曲所在目录", flex=1),
            button("pickLyrics", "选择歌词文件夹…"), button("matchFolder", "重新匹配"),
            button("resetLyrics", "恢复同目录"), tab=2),
        row(control("label", "", "内嵌歌词 · 编辑稿", flex=1), control("label", "", "匹配的 LRC", flex=1),
            button("resolveLRC", "处理同名冲突…"), tab=2),
        row(control("text", "lyrics", "内嵌歌词", flex=1), control("readText", "sidecar", "匹配的 LRC", flex=1),
            height=140, tab=2),
        row(button("loadLRC", "加载 LRC"), button("findLyrics", "在线搜索歌词"),
            button("saveLyrics", "保存到内嵌标签"), button("exportLRC", "导出内嵌为 .lrc"), tab=2),
        row(label("时间偏移"), button("earlier", "−500 ms"), button("later", "+500 ms"),
            field("delta", "偏移毫秒"), label("ms"), button("shift", "应用到预览"),
            button("batchLRC", "批量内嵌同名 LRC"), tab=2),
        row(control("popup", "mode", "整理方向", choices=("标签 → 路径", "路径 → 标签")),
            control("combo", "template", "整理模板", choices=TEMPLATES, flex=1),
            button("plan", "预览改动"), button("apply", "确认执行"), tab=3),
        row(label("目标根目录"), field("base", "整理目标根目录"), button("browse", "浏览…"), tab=3),
        row(table("planTable", "改动预览", (("原路径", 260), ("目标路径 / 提取字段", 330), ("状态", 110))),
            height=125, grow=1, minheight=96, tab=3),
        row(control("label", "status", "", flex=1), height=35),
    ))
    return rows


def _tag_row(model, iid):
    item = model.item(iid)
    tags = item.get("tags") or ()
    state = next((role for role, aliases in ROW_STATES if any(t in tags for t in aliases)), "normal")
    return {"id": iid, "values": [str(v) for v in item["values"]], "color": ROW_COLORS[state]}


def _json(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def _image(data):
    return base64.b64encode(data).decode("ascii") if data else ""


class NativeTags:
    @classmethod
    def attach(cls, bridge):
        ptr, string, num = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_double
        signatures = {"attach": ((ptr, string), ptr), "state": ((ptr, string), None),
                      "layout": ((ptr,) + (num,) * 6, None), "snapshot": ((ptr,), string),
                      "sheet": ((ptr, string), None), "press": ((ptr, string), ctypes.c_int),
                      "detach": ((ptr,), None)}
        for name, (args, result) in signatures.items():
            method = getattr(bridge.lib, "mw_tags_" + name, None)
            if method is None:
                return None
            method.argtypes, method.restype = args, result
        handle = bridge.lib.mw_tags_attach(bridge.handle, _json(page_rows()))
        return cls(bridge, handle) if handle else None

    def __init__(self, bridge, handle):
        self.app, self.lib, self.handle = bridge.app, bridge.lib, handle
        self.panel = p = self.app.tag_panel
        self.root = self.app.root
        self.frame = self.cover_data = None
        self.state, self.revisions, self.sheet = {}, {}, None
        self.sheet_serial = 0
        self.actions = {
            "reveal": p.reveal_selected, "pickFolder": p.pick_folder, "pickFiles": p.pick_files, "scan": p.scan_folder,
            "stop": p.stop.set, "saveFields": p.save_fields, "match": p.match_selected,
            "candidates": p.choose_candidates, "write": p.write_selected, "options": p.match_options,
            "restore": p.restore_backup, "searchCover": p.search_cover, "importCover": p.import_cover,
            "saveCover": p.save_cover, "loadLRC": p.load_lrc, "findLyrics": p.find_lyrics,
            "pickLyrics": p.pick_lyrics_folder, "matchFolder": p.match_folder,
            "resetLyrics": p.reset_lyrics_folder, "batchLRC": p.embed_selected_lrc,
            "resolveLRC": p.resolve_lrc_conflicts,
            "saveLyrics": p.save_lyrics, "exportLRC": p.export_lrc, "earlier": lambda: p.shift_lyrics(-500),
            "later": lambda: p.shift_lyrics(500), "shift": p.shift_lyrics, "plan": p.queue_plan,
            "apply": p.apply_plan, "browse": self.browse, "play": p.play_selected, "remove": p.remove_selected,
            "convert": lambda: self.app.convert_local_files(p.selected_paths()),
            "copy": lambda: self.app.copy_lines(p.selected_paths()),
            "copyFolder": lambda: self.app.copy_folders(p.selected_paths()),
        }
        self.variables = {"lyricsSource": p.lyrics_source, "folder": p.folder, "coverQuery": p.cover_query, "limitCover": p.limit_cover,
                          "delta": p.delta, "mode": p.org_mode, "template": p.template, "base": p.org_base,
                          **{"tag." + key: var for key, var in p.field_vars.items()}}
        self.texts = {"lyrics": p.lyrics_box, "sidecar": p.sidecar_box}
        self.tables = {"tracks": p.tree, "planTable": p.plan_table}
        p.native = self
        # The existing widgets remain the controller's local model, with no
        # duplicate accessible controls or keyboard tab stops on the page.
        for child in p.pack_slaves():
            child.pack_forget()
        for event in ("<Map>", "<Configure>"):
            p.bind(event, bridge._schedule_layout, add="+")

    def browse(self):
        name = filedialog.askdirectory(parent=self.panel, title="选择整理后的根目录")
        if name:
            self.panel.org_base.set(name)

    def layout(self):
        p, r = self.panel, self.root
        frame = (0,) * 6
        if self.app.current_page == "tags" and p.winfo_ismapped():
            frame = (p.winfo_rootx() - r.winfo_rootx(), p.winfo_rooty() - r.winfo_rooty(),
                     p.winfo_width(), p.winfo_height(), r.winfo_width(), r.winfo_height())
        if self.handle and frame != self.frame:
            self.lib.mw_tags_layout(self.handle, *frame)
            self.frame = frame

    def sync(self):
        self.layout()
        if not self.handle or self.app.current_page != "tags":
            return
        p = self.panel
        tab = p.notebook.index("current")
        values = {key: var.get() for key, var in self.variables.items()}
        # Multi-selection placeholders must not become text inserted by the user.
        for key in LABELS:
            if values["tag." + key] == KEEP:
                values["tag." + key] = ""
        values.update(tabs=tab, selection=p.selection_note.get(), status=p.status.get(),
                      clear=[var.get() for var in p.clear_vars.values()], coverInfo=p.cover_info.get(),
                      multiple=len(p.selected()) > 1)
        selected = p.selected()
        if selected:
            track = p.rows[selected[0]]["track"] if len(selected) == 1 else None
            dirty = [LABELS[k] for k in LABELS if p.clear_vars[k].get() or
                     (values["tag." + k].strip() and values["tag." + k] !=
                      (track.get("tag_title" if k == "title" else k, "") if track else KEEP))]
            if dirty:
                values["selection"] += " · 未保存：" + "、".join(dirty)
        if tab == 2:
            values.update({key: box.get("1.0", "end-1c") for key, box in self.texts.items()})
        changes = {key: val for key, val in values.items() if self.state.get(key) != val}
        payload = {"values": changes}
        for key, model in self.tables.items():
            if self.revisions.get(key) != model.revision:
                payload.setdefault("rows", {})[key] = [_tag_row(model, iid) for iid in model.get_children()]
                self.revisions[key] = model.revision
            ids = model.selection()
            if self.state.get("selected." + key) != ids or key in payload.get("rows", {}):
                payload.setdefault("selections", {})[key] = ids
                self.state["selected." + key] = ids
        if self.state.get("busy") != p.busy:
            payload["busy"] = self.state["busy"] = p.busy
        data = getattr(p, "native_cover_png", None)
        if data is not self.cover_data:
            changes["art"] = _image(data)
            self.cover_data = data
        if changes or len(payload) > 1:
            self.lib.mw_tags_state(self.handle, _json(payload))
            self.state.update(values)

    def receive(self, event):
        if self.app.closing or self.app.current_page != "tags":
            return
        if event.get("sheet"):
            return self.sheet_event(event)
        kind, key = event.get("type"), event.get("key")
        value, p = event.get("value"), self.panel
        if kind == "edit":
            if key == "lyrics":
                if self.texts[key].get("1.0", "end-1c") != value:
                    self.texts[key].replace("1.0", "end-1c", value)
            elif key == "clear":
                idx = int(value)
                if 0 <= idx < len(LABELS):
                    var = p.clear_vars[list(LABELS)[idx]]
                    var.set(not var.get())
            elif key == "tabs":
                if 0 <= int(value) < len(TABS):
                    p.notebook.select(int(value))
                    p.tab_changed()
            elif key in self.variables:
                self.variables[key].set(value)
        elif kind == "selection" and key in self.tables:
            tree = self.tables[key]
            chosen = [iid for iid in value if tree.exists(iid)]
            tree.selection_set(chosen)
            focus = event.get("focus")
            tree.focus(focus if focus in chosen else (chosen[0] if chosen else ""))
            if key == "tracks":
                p.preview()
        elif kind == "double":
            self.root.after_idle(p.choose_candidates if key == "tracks" else p.plan_detail)
        elif kind == "action" and key in self.actions:
            self.root.after_idle(self.perform, key)

    def perform(self, key):
        if self.handle and not self.app.closing and self.app.current_page == "tags":
            if self.panel.busy and key not in ("stop", "reveal", "copy", "copyFolder"):
                return
            self.actions[key]()
            if self.handle:
                self.sync()

    def open_sheet(self, kind, title, spec, values, **extra):
        self.sheet_serial += 1
        self.sheet = {"kind": kind, "serial": self.sheet_serial}
        self.lib.mw_tags_sheet(self.handle, _json(dict(title=title, spec=spec, serial=self.sheet_serial,
                                                       values=values, **extra)))

    def close_sheet(self):
        self.sheet = None
        self.lib.mw_tags_sheet(self.handle, _json({}))

    def match_options(self):
        p = self.panel
        rows = [row(control("toggle", key, title)) for key, title in OPTIONS.items()]
        rows.extend((row(label("检索词"), field("query", "手动检索词")),
                     row(button("custom", "按检索词匹配当前项"), button("backup", "打开标签备份"),
                         button("close", "完成"))))
        self.open_sheet("options", "匹配选项", rows,
                        {key: getattr(p, key).get() for key in (*OPTIONS, "query")})

    def candidates(self, iid, match):
        p = self.panel
        specs = [row(control("readText", "details", "变更预览", flex=1), height=108)]
        data = {}
        for key, src, title in (("metadata", "metadata_candidates", "标签候选"), ("lyric", "lyrics_candidates", "歌词候选")):
            specs += [row(label(title), button("accept." + key, "采用所选候选")),
                      row(table(key, title, (("分数", 60), ("歌名", 160), ("艺人", 120),
                                             ("来源" if key == "lyric" else "专辑", 150), ("时长", 70))), height=94)]
            data[key] = [{"id": str(i), "values": [f"{item['score']:.0%}", item["title"], item["artist"],
                                                   item.get("provider" if key == "lyric" else "album", ""), f"{item.get('duration', 0):.1f}s"]}
                         for i, item in enumerate(match.get(src, ()))]
        specs.append(row(button("close", "完成")))
        self.open_sheet("candidates", "确认标签／歌词候选", specs,
                        {"details": p.match_details(p.rows[iid])}, rows=data)
        self.sheet.update(iid=iid, match=match, selected={})

    def lrc_choices(self, conflicts, matches, choices):
        index = len(choices)
        _, track, match = conflicts[index]
        paths = match.candidates
        root = self.panel.lyrics_root
        rows = [{"id": str(i), "values": [str(i + 1), str(path.relative_to(root) if path.is_relative_to(root) else path)]}
                for i, path in enumerate(paths)]
        specs = [row(control("readText", "trackPath", "当前曲目", flex=1), height=48),
                 row(table("lrcFiles", "同名歌词", (("序号", 55), ("歌词文件", 580))), height=122),
                 row(control("readText", "preview", "歌词预览", flex=1), height=170),
                 row(button("close", "取消全部"), control("label", "note", "", flex=1),
                     button("skip", "跳过"), button("accept", "采用所选"))]
        self.open_sheet("lrc", f"选择同名歌词 · {index + 1} / {len(conflicts)}", specs,
                        {"trackPath": str(track["path"]), "preview": "选择上方文件以预览歌词。",
                         "note": "批量内嵌时才会写入", "enabled.accept": False}, rows={"lrcFiles": rows})
        self.sheet.update(conflicts=conflicts, matches=matches, choices=choices, paths=paths,
                          target=track["path"], choice=None)

    def lrc_event(self, session, key, typ, value):
        if typ == "selection" and key == "lrcFiles":
            request = object()
            session.update(request=request, choice=None)
            self.update_sheet(preview="", **{"enabled.accept": False})
            if not value or len(value) != 1:
                return
            path = session["paths"][int(value[0])]
            self.update_sheet(preview=f"{path}\n\n正在读取…")
            def display(match):
                if self.handle and self.sheet is session and session["request"] is request:
                    session["choice"] = None if match.error else match
                    self.update_sheet(preview=f"{path}\n\n{match.error or match.text}",
                                      **{"enabled.accept": not match.error})
            self.panel.background(lambda: read_folder_lyric(path), display, passive=True,
                                  on_error=lambda error: display(FolderLyric(error=error)))
        elif typ == "action" and key in ("skip", "accept"):
            choice = FolderLyric(error="已跳过") if key == "skip" else session["choice"]
            if not choice:
                return
            choices, conflicts = session["choices"], session["conflicts"]
            choices[session["target"]] = choice
            self.close_sheet()
            if len(choices) == len(conflicts):
                self.panel.finish_lrc_review(conflicts, session["matches"], choices)
            else:
                self.lrc_choices(conflicts, session["matches"], choices)

    def online(self, items, selection, *, covers):
        preview = control("image" if covers else "readText", "preview", "预览", flex=1)
        specs = [row(table("online", "搜索结果", (("标题", 180), ("艺人", 120)) + (() if covers else (("来源", 105), ("时长", 65)))), height=145),
                 row(preview, height=165), row(control("label", "note", "", flex=1),
                 button("accept", "应用到所选曲目" if covers else "载入编辑稿"), button("close", "取消"))]
        rows = [{"id": str(i), "values": [(v.get("collectionName") or v.get("trackName") or "") if covers else v["title"],
                                         v.get("artistName", "") if covers else v["artist"]]
                                       + ([] if covers else [v.get("provider", ""), f"{v.get('duration', 0):.0f} 秒"])}
                for i, v in enumerate(items)]
        self.open_sheet("online", "Apple Music 封面" if covers else "在线歌词", specs, {},
                        rows={"online": rows}, selections={"online": ["0"]})
        self.sheet.update(items=items, selection=selection, covers=covers)
        self.online_selection("0")

    def update_sheet(self, **values):
        self.lib.mw_tags_state(self.handle, _json(dict(sheet=self.sheet["serial"], values=values)))

    def online_selection(self, index):
        session, p = self.sheet, self.panel
        session.update(index=index, data=None)
        self.update_sheet(preview="", note="", **{"enabled.accept": False})
        if index is None:
            return
        item = session["items"][int(index)]
        if not session["covers"]:
            text, kind = lyric_text(item)
            session["data"] = text
            self.update_sheet(preview=text, note=f"{item['provider']} · {kind} · {item.get('duration', 0):.0f} 秒",
                              **{"enabled.accept": bool(text)})
            return
        self.update_sheet(note="正在获取高清封面…")
        ffmpeg = self.app.read_settings().ffmpeg
        def fetch():
            data = fetch_artwork(item, 1200)
            if not data:
                raise ValueError("该候选没有可用封面")
            # Decode-validate the source once without reducing it to the former
            # 200 px preview. The sheet and its Apply command share the same art.
            return resize_image(data, None, ffmpeg)
        def current():
            return self.sheet is session and session.get("index") == index and self.handle
        def done(data):
            if current():
                session["data"] = data
                self.update_sheet(preview=_image(data), note=f"{len(data)/1024:.1f} KiB",
                                  **{"enabled.accept": True})
        p.background(fetch, done, passive=True, on_error=lambda msg: self.update_sheet(note=msg) if current() else None)

    def sheet_event(self, event):
        p, session = self.panel, self.sheet
        if not session or session["serial"] != event["sheet"]:
            return
        key, typ, value = event["key"], event["type"], event.get("value")
        if key == "close":
            self.close_sheet()
        elif session["kind"] == "lrc":
            self.lrc_event(session, key, typ, value)
        elif session["kind"] == "options":
            if typ == "edit" and key in (*OPTIONS, "query"):
                getattr(p, key).set(value)
            elif key == "custom":
                self.close_sheet()
                self.root.after_idle(p.match_custom)
            elif key == "backup":
                self.root.after_idle(self.app.open_folder, p.latest_backup)
        elif session["kind"] == "candidates":
            iid, match = session["iid"], session["match"]
            if iid not in p.rows or p.rows[iid].get("match") is not match:
                return self.close_sheet()
            if typ == "selection":
                session["selected"][key] = value[0] if value else None
            elif key.startswith("accept."):
                chosen = key.split(".")[1]
                idx = session["selected"].get(chosen)
                if idx is not None:
                    choices = match["metadata_candidates" if chosen == "metadata" else "lyrics_candidates"]
                    match[chosen] = dict(choices[int(idx)], accepted=True)
                    p.refresh_row(iid, "已确认候选，待写入")
                    self.update_sheet(details=p.match_details(p.rows[iid]))
                    p.preview()
        elif session["kind"] == "online":
            if typ == "selection" and key == "online":
                self.online_selection(value[0] if value else None)
            elif key == "accept" and session.get("data") and session["selection"] == p.editor_key:
                self.close_sheet()
                if session["covers"]:
                    self.root.after_idle(p.apply_cover, session["data"])
                else:
                    p.put_text(p.lyrics_box, session["data"])
                    p.status.set("歌词已载入编辑稿。")
                    self.sync()

    def press(self, key, action="action", value=None, *, sheet=False):
        return bool(self.handle and self.lib.mw_tags_press(self.handle, _json(dict(key=key, type=action,
                                                                          value=value, sheet=sheet))))

    def snapshot(self):
        return json.loads(self.lib.mw_tags_snapshot(self.handle)) if self.handle else {}

    def close(self):
        if self.handle:
            self.sheet = self.panel.native = None
            self.lib.mw_tags_detach(self.handle)
            self.handle = None


def verify_native_tags(app, report):
    """Drive the installed AppKit page through a real local tagged-file fixture."""
    import hashlib
    import subprocess
    import tempfile
    import time
    import tkinter as tk
    from unittest.mock import patch
    from mutagen.flac import FLAC, Picture

    p, r = app.tag_panel, app.root
    app.show_page("tags")
    bridge = app.native_glass
    native = p.native
    assert native and native.handle

    def wait(predicate, label):
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            r.update()
            native.sync()
            if predicate():
                return
            time.sleep(.025)
        raise AssertionError((label, p.status.get(), native.snapshot().get("tables")))

    def press(key, action="action", value=None, sheet=False):
        assert native.press(key, action, value, sheet=sheet), (key, action)
        if not sheet and key in native.tables and action == "selection":
            wait(lambda: list(native.tables[key].selection()) == list(value), key + " selection")
        elif not sheet and action == "edit":
            if key == "tabs":
                wait(lambda: p.notebook.index("current") == value, "tab change")
            elif key == "lyrics":
                wait(lambda: p.lyrics_box.get("1.0", "end-1c") == value, "draft edit")
            elif key in native.variables:
                wait(lambda: native.variables[key].get() == value, key + " edit")
        elif sheet and key == "close":
            wait(lambda: native.sheet is None, "close sheet")

    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp).resolve()
        file = base / "01. 原生标签.flac"
        second = base / "02. 第二首.flac"
        ffmpeg = app.read_settings().ffmpeg
        subprocess.run([str(ffmpeg), "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=330:sample_rate=44100:duration=0.30", str(file)], check=True)
        second.write_bytes(file.read_bytes())
        png = base / "art.png"
        photo = tk.PhotoImage(master=r, width=640, height=640)
        photo.put("#1676d2", to=(0, 0, 640, 640))
        photo.put("#9fdafc", to=(72, 232, 568, 400))
        photo.write(str(png), format="png")
        art = Picture()
        art.type, art.mime, art.width, art.height, art.depth = 3, "image/png", 640, 640, 24
        art.data = png.read_bytes()
        original = FLAC(file)
        original["title"], original["artist"], original["lyrics"] = ["原生标签测试"], ["本地艺人"], ["[00:01.00] 编辑稿"]
        original.add_picture(art)
        original.save()
        cover_hashes = {}

        def verify_cover_bytes(stage):
            pictures = FLAC(file).pictures
            assert len(pictures) == 1 and pictures[0].data == art.data, f"embedded artwork changed at {stage}"
            cover_hashes[stage] = hashlib.sha256(pictures[0].data).hexdigest()

        verify_cover_bytes("before_edit")
        file.with_suffix(".lrc").write_text("[00:02.00] 本地 LRC", encoding="utf-8")
        try:
            with patch("music_tags.ROOT", base):
                p.load_paths([file, second])
                wait(lambda: not p.busy and len(p.rows) == 2, "read real files")
                ids = list(p.tree.get_children())
                press("tracks", "selection", ids)
                assert p.selected_paths() and native.snapshot()["values"]["multiple"]
                press("tracks", "selection", [ids[0]])
                wait(lambda: native.snapshot()["values"].get("tag.title") == "原生标签测试", "selected metadata")
                before = native.snapshot()
                assert before["visible"] and not p.pack_slaves()
                assert before["classes"]["tracks"] == "MWTagTable" and before["tables"]["tracks"]["columns"] == 6
                assert before["shown"]["tag.title"] and not before["shown"]["lyrics"]
                assert len(before["tables"]["tracks"]["menu"]) == len(CONTEXT)
                assert all(before["shown"]["tag." + k] for k in LABELS)
                press("tag.title", "edit", "修改后的本地曲目")
                press("saveFields")
                wait(lambda: not p.busy and FLAC(file).get("title") == ["修改后的本地曲目"], "field saved to FLAC")
                verify_cover_bytes("after_title_save")
                press("options")
                wait(lambda: "sheet" in native.snapshot(), "AppKit matching options")
                press("overwrite", "edit", True, sheet=True)
                wait(p.overwrite.get, "matching preference")
                press("close", sheet=True)
                press("tabs", "edit", 1)
                wait(lambda: native.snapshot()["values"].get("art") is True, "native cover thumbnail")
                cover = native.snapshot()
                assert cover["shown"]["art"] and "640 × 640" in cover["values"]["coverInfo"]
                assert min(cover["image_pixels"]["art"]) >= 296 and p.cover_image is None, cover["image_pixels"]
                exported = base / "原尺寸封面.png"
                with patch("music_tags_ui.filedialog.asksaveasfilename", return_value=str(exported)):
                    press("saveCover")
                    wait(lambda: exported.is_file() and not p.busy, "cover export at original resolution")
                assert exported.read_bytes() == art.data
                with patch("mac_native_tags.fetch_artwork", return_value=art.data) as fetched:
                    p.pick_online([{"collectionName":"高清封面","artistName":"本地艺人"}], p.editor_key, covers=True)
                    wait(lambda: native.snapshot().get("sheet", {}).get("image_pixels", {}).get("preview") == [640, 640],
                         "full-resolution online artwork in the native candidate sheet")
                    assert native.sheet["data"] == art.data and fetched.call_args.args[1] == 1200
                    press("close", sheet=True)
                press("tabs", "edit", 2)
                wait(lambda: "本地 LRC" in native.snapshot()["values"].get("sidecar", ""), "local sidecar text")
                assert all(native.snapshot()["shown"][key] for key in
                           ("pickLyrics", "resetLyrics", "matchFolder", "batchLRC", "resolveLRC"))
                extra = base / "独立歌词"
                extra.mkdir()
                external = extra / file.with_suffix(".lrc").name
                external.write_text("[00:03.00] 独立目录", encoding="utf-8")
                with patch("music_tags_ui.filedialog.askdirectory", return_value=str(extra)):
                    press("pickLyrics")
                    wait(lambda: not p.busy and "独立目录" in native.snapshot()["values"].get("sidecar", ""),
                         "native separate lyric directory")
                external.write_text("[00:04.00] 重新读取", encoding="utf-8")
                press("matchFolder")
                wait(lambda: not p.busy and "重新读取" in native.snapshot()["values"].get("sidecar", ""),
                     "native lyric rescan")
                # Resolve a real ambiguous title with the AppKit sheet, without writing anything.
                original_hash = hashlib.sha256(second.read_bytes()).digest()
                for variant in ("A", "B"):
                    (extra / variant).mkdir()
                    (extra / variant / second.with_suffix(".lrc").name).write_text(
                        f"[00:01.00] 歌词版本 {variant}", encoding="utf-8")
                press("tracks", "selection", [ids[1]])
                press("matchFolder")
                wait(lambda: not p.busy and bool(list(p.lrc_conflicts())), "native lyric conflicts")
                press("resolveLRC")
                wait(lambda: native.sheet and native.sheet["kind"] == "lrc", "native lyric choices")
                press("lrcFiles", "selection", ["1"], sheet=True)
                wait(lambda: native.sheet.get("choice") and "歌词版本 B" in
                     native.snapshot()["sheet"]["values"]["preview"], "native lyric choice preview")
                press("accept", sheet=True)
                wait(lambda: not native.sheet and "歌词版本 B" in native.snapshot()["values"].get("sidecar", ""),
                     "native chosen lyrics")
                assert hashlib.sha256(second.read_bytes()).digest() == original_hash
                press("tracks", "selection", [ids[0]])
                press("resetLyrics")
                wait(lambda: p.lyrics_root is None and "本地 LRC" in native.snapshot()["values"].get("sidecar", ""),
                     "native reset lyric directory")
                press("batchLRC")
                wait(lambda: "已跳过 1 首" in p.status.get(), "native skip existing embedded lyrics")
                assert FLAC(file).get("lyrics") == ["[00:01.00] 编辑稿"]
                press("lyrics", "edit", "[00:01.00] 已编辑")
                press("later")
                wait(lambda: "[00:01.50] 已编辑" in native.snapshot()["values"]["lyrics"], "lyrics shifted")
                press("saveLyrics")
                wait(lambda: not p.busy and "已编辑" in (FLAC(file).get("lyrics") or [""])[0], "lyrics saved to FLAC")
                verify_cover_bytes("after_lyrics_save")
                # Exercise the same AppKit sheet as a completed online search, with
                # synthetic candidates so the regression suite stays local.
                p.pick_online([{"title":"歌词候选","artist":"本地艺人","provider":"fixture","plainLyrics":"选中的歌词"}],
                              p.editor_key, covers=False)
                press("accept", sheet=True)
                wait(lambda: native.snapshot()["values"]["lyrics"] == "选中的歌词", "selected local lyrics")
                press("tabs", "edit", 3)
                press("base", "edit", str(base / "整理"))
                press("template", "edit", "{title}")
                press("plan")
                wait(lambda: native.snapshot()["tables"]["planTable"]["count"] == 1, "populated rename preview")
                final = native.snapshot()
                assert final["shown"]["planTable"] and final["tables"]["planTable"]["first"]["values"][0] == str(file)
                press("tracks", "context", "copy")
                def copied():
                    try:
                        return r.clipboard_get().strip() == str(file)
                    except tk.TclError:
                        return False
                wait(copied, "context menu copied file")
                press("tabs", "edit", 0)
                shot = Path(report).with_name(Path(report).stem + "-tags-data.png")
                r.update()
                for method in ("appkit", "windowserver"):
                    if method == "appkit":
                        if not bridge.capture_png(shot):
                            continue
                    else:
                        subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-t", "png", "-l",
                                        str(bridge.snapshot()["window_number"]), str(shot)], check=True, timeout=10)
                    picture = tk.PhotoImage(master=r, file=str(shot))
                    width, height = picture.width(), picture.height()
                    ink = {picture.get(x, y) for x in range(width//3, 9*width//10, max(1, width//150))
                           for y in range(height//5, 4*height//5, max(1, height//100))}
                    if len(ink) >= 12:
                        break
                else:
                    raise AssertionError("MusicTag page screenshot is blank")
                return {"controls":before["classes"], "track_table":before["tables"]["tracks"],
                        "separate_lyrics_controls":True, "batch_skip_existing":True,
                        "selected_field_saved":True, "lyrics_offset_and_save":True, "cover_thumbnail":True,
                        "cover_pixels":cover["image_pixels"]["art"], "cover_source_pixels":[640, 640],
                        "online_cover_pixels":[640, 640], "cover_export_matches_source":True,
                        "embedded_cover_sha256":cover_hashes,
                        "native_options_and_lyrics_candidate":True, "rename_preview":True, "context_copy":True,
                        "screenshot":shot.name, "capture_method":method,
                        "sha256":hashlib.sha256(shot.read_bytes()).hexdigest()}
        finally:
            if native.sheet:
                native.close_sheet()
            p.tree.delete(*p.tree.get_children())
            p.rows.clear()
            p.preview()
            p.overwrite.set(False)
            native.sync()
