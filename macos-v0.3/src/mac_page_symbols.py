"""SF Symbols for the existing macOS content views, using the user's AppKit."""
import ctypes
import tkinter as tk
from tkinter import ttk


HEADINGS = {"搜索发现": "magnifyingglass", "我的音乐库": "music.note.list", "MusicTag Studio": "tag",
            "下载与任务": "arrow.down.circle", "本地转码": "waveform", "扩展中心": "puzzlepiece.extension", "设置": "gearshape"}
TAB_SYMBOLS = {"标签编辑": "tag", "封面管理": "photo", "歌词编辑": "text.quote",
               "重命名与提取": "pencil", "下载队列": "list.bullet", "转码与成品": "music.note.list"}
ACTIONS = {
    "shippingbox.and.arrow.backward": ("卸载",),
    "arrow.down.app": ("从 GitHub 下载并安装",),
    "doc.zipper": ("从本地 ZIP 安装",),
    "power": ("启用", "停用"),
    "folder": ("选择文件夹", "选择目录…", "浏览…", "打开目录", "打开所在文件夹", "读取文件夹", "打开标签备份"),
    "doc": ("选择文件", "选择音频文件…", "选择 CUE 文件…"),
    "arrow.down.circle": ("下载整张专辑", "下载歌单", "下载选中曲目", "开始下载并处理"),
    "arrow.up.right.square": ("在 Apple Music 中打开",),
    "magnifyingglass": ("搜索 / 解析", "在线搜索歌词", "搜索 Apple Music 封面", "按检索词匹配当前项"),
    "arrow.clockwise": ("刷新曲库", "刷新服务状态", "刷新状态", "检查更新", "仅重试失败项", "重试"),
    "music.note.list": ("打开音乐库", "曲目列表"), "square.grid.2x2": ("专辑网格", "所有专辑"),
    "play.fill": ("播放", "继续"), "pause.fill": ("暂停",),
    "stop.fill": ("停止", "完成当前曲目后停止", "当前链接完成后停止"),
    "waveform": ("开始批量转码", "开始转码", "文件 / 文件夹批量转码"),
    "scissors": ("开始分轨并转码", "整轨 CUE 自动分轨"),
    "trash": ("删除自定义预设", "清空字段"), "slider.horizontal.3": ("匹配选项",),
    "checkmark": ("保存标签", "写入匹配", "保存到内嵌标签", "保存为自定义预设", "保存设置", "保存",
                  "确认执行", "应用到所选曲目", "采用所选候选（尚不写文件）", "应用到预览"),
    "tag": ("自动匹配", "本次成品自动匹配"),
    "eye": ("候选与预览", "预览改动"), "arrow.uturn.backward": ("恢复备份", "恢复默认"),
    "photo": ("本地图片替换",), "square.and.arrow.up": ("导出封面", "导出内嵌为 .lrc"),
    "square.and.arrow.down": ("加载同目录 LRC", "载入编辑稿"),
    "folder.badge.gearshape": ("整理已有杂乱目录",), "doc.text": ("查看日志和报告", "服务日志面板"),
    "terminal": ("打开解密服务",), "info.circle": ("查看服务状态",), "shippingbox": ("一键准备下载环境",),
    "key": ("发送验证码",), "doc.on.doc": ("复制安装命令",),
    "externaldrive": ("选择已有 Docker.dmg",), "globe": ("改用 Docker 官网下载",),
}
ACTION_SYMBOLS = {label: symbol for symbol, labels in ACTIONS.items() for label in labels}


class PageSymbols:
    def __init__(self, app):
        from mac_runtime import RESOURCES
        self.app = app
        self.images = {}
        self.lib = ctypes.CDLL(str(RESOURCES / "native/libWorkbenchGlass.dylib"))
        self.lib.mw_symbol_png.argtypes = (ctypes.c_char_p, ctypes.c_int, ctypes.c_uint,
                                            ctypes.POINTER(ctypes.c_size_t))
        self.lib.mw_symbol_png.restype = ctypes.c_void_p
        self.lib.mw_symbol_free.argtypes = (ctypes.c_void_p,)
        self.lib.mw_symbol_free.restype = None

    def image(self, symbol, size, color):
        key = symbol, size, color
        if key not in self.images:
            length = ctypes.c_size_t()
            ptr = self.lib.mw_symbol_png(symbol.encode("ascii"), size, int(color[1:], 16), ctypes.byref(length))
            image = None
            if ptr:
                try:
                    image = tk.PhotoImage(master=self.app.root, format="png", data=ctypes.string_at(ptr, length.value))
                finally:
                    self.lib.mw_symbol_free(ptr)
            self.images[key] = image
        return self.images[key]

    def paint(self, widget, palette):
        if isinstance(widget, tk.Label) and str(widget.cget("text")) == "♫" and widget is getattr(self.app, "cover", None):
            if image := self.image("music.note", self.app.px(51), palette["secondary"]):
                widget.configure(image=image)
            return
        if isinstance(widget, ttk.Notebook):
            for tab in widget.tabs():
                symbol = TAB_SYMBOLS.get(widget.tab(tab, "text"))
                if symbol and (image := self.image(symbol, self.app.px(13), palette["text"])):
                    widget.tab(tab, image=image, compound="left")
            return
        heading = isinstance(widget, ttk.Label) and str(widget.cget("style")) == "Heading.TLabel"
        if not heading and not isinstance(widget, (ttk.Button, ttk.Menubutton, ttk.Radiobutton)):
            return
        label = str(widget.cget("text")).strip().strip("↓▸▾↗ ").strip()
        symbol = (HEADINGS if heading else ACTION_SYMBOLS).get(label)
        if not symbol:
            if getattr(widget, "_mw_symbol", None):
                ttk.Widget.configure(widget, image="")
                widget._mw_symbol = None
            return
        size = self.app.px(22 if heading else 13)
        base = palette["accent" if heading else "text"]
        if isinstance(widget, ttk.Button) and (self.app._content_appearance[0] or str(widget.cget("style")).endswith("Accent.TButton")):
            base = "#ffffff"
        image = self.image(symbol, size, base)
        if image:
            disabled = self.image(symbol, size, palette["muted"]) if not heading else None
            ttk.Widget.configure(widget, image=(image, "disabled", disabled) if disabled else image, compound="left")
            widget._mw_symbol = symbol


class SymbolButton(ttk.Button):
    """Update the icon when a controller changes an action's meaning in place."""
    def configure(self, cnf=None, **kw):
        result = super().configure(cnf, **kw)
        if "text" in kw:
            root = self._root()
            painter = getattr(root, "_mw_symbols", None)
            if painter:
                painter.paint(self, painter.app.ui_colors)
        return result
