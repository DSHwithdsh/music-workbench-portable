"""Shared settings controls for local storage maintenance."""
import dataclasses
import queue
import tkinter as tk
from tkinter import messagebox, ttk

import cache_manager as cache


CHOICES = tuple(f"{n} MB" for n in cache.LIMITS)
ACTIONS = {"refreshCache": "刷新占用", "clearCache": "一键清理缓存", "cleanBackups": "清理旧标签备份"}


class StorageCard:
    def __init__(self, app, body, root, font, secondary):
        self.app, self.root = app, root
        self.busy = False
        self.note = tk.StringVar(body, "正在等待统计…")
        self.limit = tk.StringVar(body, f"{app.settings.cache_max_mb} MB")
        px = app.px
        style = dict(bg=body.cget("bg"), fg=secondary, font=(font, 10))
        usage = tk.Label(body, textvariable=self.note, anchor="w", justify="left", **style)
        usage.pack(fill="x", pady=px(2, 5))
        usage.bind("<Configure>", lambda e: usage.configure(wraplength=max(1, e.width - px(8))))
        row = tk.Frame(body, bg=style["bg"])
        row.pack(fill="x", pady=px(0, 5))
        label = tk.Label(row, text="缓存上限", **style)
        box = ttk.Combobox(row, width=10, state="readonly", values=CHOICES, textvariable=self.limit)
        box.bind("<<ComboboxSelected>>", self.save_limit)
        self.buttons = {key: ttk.Button(row, text=text, command=lambda k=key: self.run(k))
                        for key, text in ACTIONS.items()}
        controls = [label, box, *self.buttons.values()]

        def arrange(event):
            height = max(widget.winfo_reqheight() for widget in controls)
            x, y = 0, px(2)
            for widget in controls:
                width = widget.winfo_reqwidth()
                if x and x + width > event.width:
                    x = 0
                    y += height + px(4)
                widget.place(x=x, y=y, width=width, height=height)
                x += width + px(8)
            row.configure(height=y + height + px(2))

        row.bind("<Configure>", arrange)

    def save_limit(self, _event=None):
        try:
            value = cache.LIMITS[CHOICES.index(self.limit.get())]
            settings = dataclasses.replace(self.app.settings, cache_max_mb=value)
            settings.save()
            self.app.settings = settings
        except (OSError, ValueError) as exc:
            self.limit.set(f"{self.app.settings.cache_max_mb} MB")
            messagebox.showerror("无法保存缓存上限", str(exc), parent=self.app.root)

    def startup(self):
        if self.app.closing:
            return
        worker = cache.auto_prune_caches(self.root, self.app.settings)

        def refresh():
            try:
                if self.app.closing or not self.app.root.winfo_exists():
                    return
                if worker and worker.is_alive():
                    self.app.root.after(250, refresh)
                elif self.app.current_page == "settings":
                    self.run()
            except tk.TclError:
                return

        refresh()

    def run(self, action="refreshCache"):
        if self.busy or self.app.closing:
            return
        root, settings = self.root, self.app.settings
        backups = action == "cleanBackups"
        try:
            if not self.app.root.winfo_exists():
                return
            if action not in ACTIONS:
                return
            if backups and not messagebox.askyesno(
                    "清理旧标签备份",
                    f"删除超过 {settings.cache_max_age_days} 天的已提交或已回滚备份，"
                    f"并从最旧的开始清理至 {settings.tag_backup_max_mb} MB。\n"
                    "删除后无法再通过这些备份恢复。是否继续？", parent=self.app.root):
                return
            if self.app.closing or self.busy:
                return
            self.note.set("正在统计…" if action == "refreshCache" else "正在清理…")
            for button in self.buttons.values():
                button.state(["disabled"])
        except tk.TclError:
            return
        self.busy = True
        results = queue.SimpleQueue()

        def work():
            try:
                prefix = ""
                if action != "refreshCache":
                    report = cache.prune_caches(root, **cache.options(settings),
                                                include_backups=backups, backups_only=backups,
                                                force_clear_caches=not backups)
                    prefix = f"已释放 {report['freed_bytes'] / cache.MB:.2f} MB · "
                stats = cache.inspect_caches(root, output_dir=settings.output,
                                             transcode_output=settings.transcode_output)["by_category"]
                sizes = [stats[k]["bytes"] / cache.MB for k in cache.CATEGORIES]
                protected = stats["tag_backups"]["protected"]
                suffix = f"（已保护 {protected} 项）" if protected else ""
                results.put(prefix + f"缓存与临时文件 {sizes[0]:.2f} MB · 日志与报告 {sizes[1]:.2f} MB · "
                            f"标签备份 {sizes[2]:.2f} MB" + suffix)
            except Exception as exc:
                results.put(f"存储管理失败，请重试（{type(exc).__name__}）")

        def finish():
            try:
                if not self.app.root.winfo_exists():
                    self.busy = False
                    return
                if self.app.closing:
                    self.app.root.after(80, finish)
                    return
                try:
                    result = results.get_nowait()
                except queue.Empty:
                    self.app.root.after(80, finish)
                    return
                self.busy = False
                self.note.set(result)
                for button in self.buttons.values():
                    button.state(["!disabled"])
            except tk.TclError:
                self.busy = False

        try:
            # Do not interrupt a manual backup cleanup halfway through a
            # transaction. Shutdown waits for the same workers as tag writes.
            if self.app.start_ui_worker(work) is None:
                results.put("存储管理未启动，请稍后重试")
        except RuntimeError:
            results.put("存储管理暂时无法启动，请稍后重试")
        finish()
