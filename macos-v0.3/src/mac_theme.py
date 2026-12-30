"""Match the music workspace to the effective appearance of its AppKit window."""
import tkinter as tk
from tkinter import ttk
from mac_page_symbols import PageSymbols


# Keep the named surfaces consistent across native navigation and Tk content.
COLORS = {
    #                 Light       Dark
    "surface":      ("#ffffff", "#1d1d20"),
    "bar":          ("#f8f8fa", "#252528"),
    "panel":        ("#f4f4f7", "#2a2a2e"),
    "field":        ("#fafafd", "#222225"),
    "stripe":       ("#f7f7f9", "#242427"),
    "button":       ("#eeeeF2", "#39393f"),
    "hover":        ("#e4e4e9", "#46464d"),
    "border":       ("#d8d8de", "#4a4a50"),
    "text":         ("#1c1c21", "#f5f5f7"),
    "secondary":    ("#565660", "#c5c5ce"),
    "muted":        ("#64646f", "#b8b8c1"),
    "accent":       ("#a41e4a", "#ff9eb9"),
    "primary":      ("#b3194d", "#ac2450"),
    "primaryHover": ("#94133e", "#972045"),
    "selection":    ("#f7e4eb", "#4e2c3a"),
    "art":          ("#eeebf2", "#36323c"),
    "success":      ("#19703c", "#8ed8a8"),
    "warning":      ("#885300", "#f5c677"),
    "error":        ("#b32038", "#ffa3ad"),
}
_LEGACY = {
    "white": "surface", "#ffffff": "surface", "#fafafa": "stripe", "#fbfbfd": "bar",
    "#f5f5f7": "bar", "#f7f7fa": "panel", "#f0f0f5": "field", "#f0f0f3": "button",
    "#e5e5ea": "border", "#e6e6eb": "border", "#e7e7eb": "hover", "#1d1d1f": "text",
    "#6e6e73": "secondary", "#86868b": "muted", "#fdecef": "selection", "#fff2f4": "art",
    "#fa243c": "accent", "#ad1733": "accent", "#ac1832": "accent", "#b77900": "warning",
    "#248a3d": "success", "#d70015": "error", "#c51c35": "error",
}


def install_styles(app):
    style = app.content_style = ttk.Style(app.root)
    style.theme_use("clam")
    app.aqua_buttons = app.root.tk.call("tk", "windowingsystem") == "aqua"
    if app.aqua_buttons:
        if "Workbench.button" not in style.element_names():
            style.element_create("Workbench.button", "from", "aqua", "Button.button")
        style.layout("TButton", [("Workbench.button", {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        try:
            app.root._mw_symbols = PageSymbols(app)
        except (OSError, AttributeError):
            pass  # Source checkouts without a compiled AppKit bridge retain text labels.
    apply_appearance(app, False, False)

    def mapped(event):
        if isinstance(event.widget, tk.Misc):
            _paint_widget(event.widget, app.ui_colors)

    app.root.bind_all("<Map>", mapped, add="+")


def apply_appearance(app, dark, high_contrast):
    signature = (bool(dark), bool(high_contrast))
    if getattr(app, "_content_appearance", None) == signature:
        return
    app._content_appearance = signature
    p = {key: pair[int(bool(dark))] for key, pair in COLORS.items()}
    if high_contrast:
        p.update(border="#a5a5b0" if dark else "#62626c",
                 muted="#e0e0e6" if dark else "#42424a")
    app.ui_colors = p
    s, px = app.content_style, app.px
    s.configure(".", font=("PingFang SC", 10), background=p["surface"], foreground=p["text"],
                bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"],
                troughcolor=p["panel"], selectbackground=p["selection"], selectforeground=p["text"],
                focuscolor=p["accent"])
    for suffix in ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton", "TLabelframe.Label"):
        s.configure(suffix, background=p["surface"])
    for prefix, role in (("Bar", "bar"), ("Card", "panel")):
        for suffix in ("TFrame", "TLabel", "TRadiobutton", "TCheckbutton"):
            name = f"{prefix}.{suffix}"
            s.configure(name, background=p[role])
            s.map(name, background=[("active", p[role]), ("disabled", p[role])])
    s.configure("TButton", background=p["button"], padding=px(11, 6), borderwidth=int(high_contrast))
    s.map("TButton", background=[("disabled", p["panel"]), ("active", p["hover"])],
          foreground=[("disabled", p["muted"])])
    s.configure("Accent.TButton", background=p["primary"], foreground="white", font=("PingFang SC", 10, "bold"))
    s.map("Accent.TButton", background=[("disabled", p["panel"]), ("active", p["primaryHover"])],
          foreground=[("disabled", p["muted"]), ("!disabled", "white")])
    if getattr(app, "aqua_buttons", False):
        # Aqua supplies its own bezel and shadow. Keep full labels at compact widths.
        s.configure("TButton", padding=px(3, 1), width=0, foreground=p["text"])
        for role in ("surface", "panel", "bar", "field"):
            for base in ("TButton", "Accent.TButton"):
                name = f"{role}.{base}"
                s.map(name, background=[("!disabled", p[role]), ("disabled", p[role])],
                      foreground=[("disabled", p["muted"]), ("!disabled", "#ffffff" if dark or base == "Accent.TButton" else p["text"])])
    s.configure("ExtTitle.Card.TLabel", foreground=p["text"], font=("PingFang SC", 15, "bold"))
    s.configure("Muted.Card.TLabel", foreground=p["muted"])
    s.configure("Success.Card.TLabel", foreground=p["success"])
    s.configure("Success.Muted.TLabel", foreground=p["success"])
    s.configure("Error.Muted.TLabel", foreground=p["error"])
    s.configure("Muted.TLabel", foreground=p["muted"], font=("PingFang SC", 9))
    s.configure("Bar.TLabel", foreground=p["secondary"])
    for name, role in (("Ready", "success"), ("Partial", "warning"), ("Idle", "muted")):
        weight = "normal" if name == "Idle" else "bold"
        s.configure(f"{name}.Service.TLabel", background=p["panel"], foreground=p[role], font=("PingFang SC", 10, weight))
    s.configure("Heading.TLabel", font=("PingFang SC", 24, "bold"))
    s.configure("Treeview", background=p["surface"], fieldbackground=p["surface"],
                stripedbackground=p["stripe"], foreground=p["text"], rowheight=px(40), borderwidth=0)
    s.configure("Tags.Treeview", rowheight=px(40))
    s.configure("Treeview.Heading", background=p["panel"], foreground=p["secondary"], borderwidth=0,
                padding=px(8, 8), font=("PingFang SC", 9, "bold"))
    s.map("Treeview.Heading", background=[("active", p["hover"])])
    s.map("Treeview", background=[("selected", p["selection"])], foreground=[("selected", p["text"])])
    s.configure("Studio.TNotebook", borderwidth=0, tabmargins=px(0, 2, 0, 4))
    s.configure("Studio.TNotebook.Tab", background=p["panel"], foreground=p["secondary"], padding=px(14, 6))
    s.map("Studio.TNotebook.Tab", background=[("selected", p["selection"])], foreground=[("selected", p["accent"])])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        s.configure(name, padding=px(5), fieldbackground=p["field"], insertcolor=p["text"], arrowcolor=p["text"])
        s.map(name, fieldbackground=[("readonly", p["field"])], foreground=[("readonly", p["text"])],
              bordercolor=[("focus", p["accent"])])
    s.configure("TRadiobutton", padding=px(0, 3))
    for name in ("TRadiobutton", "TCheckbutton"):
        s.map(name, background=[("active", p["surface"])], indicatorbackground=[("selected", p["primary"])])
    s.configure("TProgressbar", background=p["primary"], troughcolor=p["panel"], borderwidth=0)
    s.configure("TScrollbar", background=p["button"], arrowcolor=p["secondary"])
    app.root.option_add("*TCombobox*Listbox.background", p["field"])
    app.root.option_add("*TCombobox*Listbox.foreground", p["text"])
    def walk(w):
        _paint_widget(w, p)
        for child in w.winfo_children():
            walk(child)
    walk(app.root)
    library = getattr(app, "library", None)
    if library:
        library.draw_grid()


def _paint_widget(widget, p):
    if isinstance(widget, (tk.Menu, ttk.Scrollbar)):
        return
    roles = getattr(widget, "_mw_colors", None)
    if roles is None:
        # Preserve explicit surface choices on mixed classic Tk and themed pages.
        roles = widget._mw_colors = {}
        options = set(widget.keys())
        for key in ("background", "foreground", "activebackground", "activeforeground", "highlightbackground"):
            if key in options:
                original = str(widget.cget(key)).lower()
                if original in _LEGACY:
                    roles[key] = _LEGACY[original]
        if isinstance(widget, (tk.Text, tk.Listbox, tk.Entry)):
            for key, role in (("foreground", "text"), ("background", "field"), ("insertbackground", "text"),
                              ("selectbackground", "selection"), ("selectforeground", "text")):
                if key in options:
                    roles.setdefault(key, role)
        if isinstance(widget, (tk.Toplevel, tk.Tk)):
            roles.setdefault("background", "surface")
    updates = {key: p[role] for key, role in roles.items()}
    if updates:
        widget.configure(**updates)
    symbols = getattr(widget._root(), "_mw_symbols", None)
    if symbols:
        if isinstance(widget, ttk.Button):
            parent = widget.master
            if isinstance(parent, ttk.Widget):
                style = parent.cget("style") or parent.winfo_class()
                background = symbols.app.content_style.lookup(style, "background")
            else:
                background = parent.cget("background")
            role = next((key for key in ("panel", "bar", "field") if p[key] == str(background).lower()), "surface")
            accent = str(widget.cget("style")).endswith("Accent.TButton")
            ttk.Widget.configure(widget, style=f"{role}.{'Accent.TButton' if accent else 'TButton'}")
            if accent:
                widget.configure(default="active")
        symbols.paint(widget, p)
    if isinstance(widget, ttk.Treeview):
        field_roles = {"even": ("background", "stripe"), "odd": ("background", "surface"),
                       "failed": ("foreground", "error"), "失败": ("foreground", "error"),
                       "attention": ("foreground", "error"), "done": ("foreground", "success"),
                       "error": ("foreground", "error"), "ok": ("foreground", "success"),
                       "review": ("foreground", "warning"), "skipped": ("foreground", "secondary"),
                       "已跳过": ("foreground", "secondary")}
        tags = widget.tk.splitlist(widget.tk.call(widget, "tag", "names"))
        for tag in tags:
            if tag in field_roles:
                key, role = field_roles[tag]
                options = {key: p[role]}
                if key == "foreground" and not {"even", "odd"}.intersection(tags):
                    options["background"] = p["surface"]
                widget.tag_configure(tag, **options)
