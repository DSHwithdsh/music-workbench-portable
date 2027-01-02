"""Visual filename template selection and preview for the Windows workbench."""
import tkinter as tk
from tkinter import ttk

from music_organizer import DEFAULT_TEMPLATE, _format_part, _parse


CUSTOM_LABEL = "自定义组合"
TEMPLATE_PRESETS = (
    ("专辑艺人 / 专辑 / 01 - 歌名（默认）", DEFAULT_TEMPLATE),
    ("艺人 / 专辑 / 01 - 歌名", "{artist}/{album}/{track:02d} - {title}"),
    ("专辑艺人 / 专辑 (年份) / 01 - 歌名", "{album_artist}/{album} ({year})/{track:02d} - {title}"),
    ("专辑 / 01 - 歌名", "{album}/{track:02d} - {title}"),
    ("01 - 歌名", "{track:02d} - {title}"),
    ("艺人 - 歌名", "{artist} - {title}"),
    ("仅歌名", "{title}"),
)
TEMPLATE_TOKENS = (
    ("+ 专辑艺人", "{album_artist}"),
    ("+ 艺人", "{artist}"),
    ("+ 专辑", "{album}"),
    ("+ 曲目号", "{track:02d}"),
    ("+ 歌名", "{title}"),
    ("+ 年份", "{year}"),
    ("+ 碟号", "{disc:02d}"),
    ("+ 流派", "{genre}"),
    ("目录 /", "/"),
    ("连接 -", " - "),
)
SAMPLE_TRACK = {
    "album_artist": "周杰伦",
    "artist": "周杰伦",
    "album": "叶惠美",
    "track": "1",
    "disc": "1",
    "title": "以父之名",
    "year": "2003",
    "genre": "流行",
}


def preview_template(template: str) -> tuple[bool, str]:
    try:
        parts = [_format_part(tokens, SAMPLE_TRACK) for tokens in _parse(template)]
    except ValueError as exc:
        return False, "模板提示：" + str(exc)
    return True, "示例：" + "/".join(parts) + ".flac"


class TemplatePicker(tk.Frame):
    def __init__(self, parent, variable, *, px=None, bg="white", fg="#666677", alert="#b6213e",
                 font=("Microsoft YaHei UI", 9)):
        super().__init__(parent, bg=bg, highlightthickness=0, borderwidth=0)
        self.variable = variable
        self.px = px or (lambda *v: v[0] if len(v) == 1 else v)
        self._syncing = False
        self.fg, self.alert = fg, alert
        px = self.px

        row = tk.Frame(self, bg=bg)
        row.pack(fill="x")
        self.preset_box = ttk.Combobox(row, state="readonly", width=28,
                                       values=tuple(label for label, _ in TEMPLATE_PRESETS) + (CUSTOM_LABEL,))
        self.preset_box.pack(side="left", fill="x", expand=True)
        self.preset_box.bind("<<ComboboxSelected>>", self._select_preset)
        self.custom_button = ttk.Button(row, text="自定组合 ▾", command=self.toggle_custom)
        self.custom_button.pack(side="left", padx=px(6, 0))
        self.preview_label = tk.Label(self, bg=bg, fg=fg, font=font, anchor="w", justify="left", width=1)
        self.preview_label.pack(fill="x")

        self.custom_frame = tk.Frame(self, bg=bg)
        row_a = tk.Frame(self.custom_frame, bg=bg)
        row_a.pack(fill="x")
        self.entry = ttk.Entry(row_a, textvariable=variable)
        self.entry.pack(side="left", fill="x", expand=True)
        for label, value in (("清空", ""), ("恢复默认", DEFAULT_TEMPLATE)):
            ttk.Button(row_a, text=label, width=-1, command=lambda v=value: variable.set(v)).pack(
                side="left", padx=px(6, 0))

        chips = tk.Frame(self.custom_frame, bg=bg)
        chips.pack(fill="x")
        chips.columnconfigure(tuple(range(5)), weight=1)
        for index, (label, token) in enumerate(TEMPLATE_TOKENS):
            # Keep the entry focused during a mouse click so its insertion cursor is used.
            button = ttk.Button(chips, text=label, width=-1, padding=px(3, 2), takefocus=False,
                                command=lambda t=token: self.insert_token(t))
            button.grid(row=index // 5, column=index % 5, sticky="ew", padx=px(1), pady=px(2, 0))

        self._trace = variable.trace_add("write", self._on_variable)
        self.bind("<Destroy>", self._remove_trace)
        self._on_variable()

    def _remove_trace(self, event):
        if event.widget is self:
            self.variable.trace_remove("write", self._trace)

    def _select_preset(self, event=None):
        if self._syncing:
            return
        index = self.preset_box.current()
        if index == len(TEMPLATE_PRESETS):
            self.set_custom_visible(True)
        elif index >= 0:
            self.variable.set(TEMPLATE_PRESETS[index][1])

    def _on_variable(self, *_):
        if self._syncing:
            return
        self._syncing = True
        try:
            value = self.variable.get()
            label = next((name for name, template in TEMPLATE_PRESETS if template == value), CUSTOM_LABEL)
            self.preset_box.set(label)
            if label == CUSTOM_LABEL:
                self.set_custom_visible(True)
            valid, text = preview_template(value)
            self.preview_label.configure(text=text, fg=self.fg if valid else self.alert)
        finally:
            self._syncing = False

    def toggle_custom(self):
        self.set_custom_visible(not self.custom_frame.winfo_manager())

    def set_custom_visible(self, visible: bool):
        if visible:
            self.custom_frame.pack(fill="x")
        else:
            self.custom_frame.pack_forget()
        self.custom_button.configure(text="自定组合 ▴" if visible else "自定组合 ▾")

    def insert_token(self, token: str):
        if self.entry.focus_get() is not self.entry:
            self.entry.icursor(tk.END)
        self.entry.insert(tk.INSERT, token)
        self.entry.focus_set()
        self.entry.xview(tk.INSERT)
