"""Frozen desktop entry point plus local-only verification modes."""
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

from music_core import ROOT, Settings, Pipeline, atomic_json, ffmpeg_subprocess_kwargs


def self_test(report_path):
    folder = ROOT / "diagnostics" / "codec-test"
    folder.mkdir(parents=True, exist_ok=True)
    settings = Settings(output=str(folder / "output"), workers=2)
    settings.check(download=True)
    source = folder / "portable-test.wav"
    result = subprocess.run([str(settings.ffmpeg), "-y", "-nostdin", "-v", "error", "-f", "lavfi",
                             "-i", "sine=frequency=997:sample_rate=96000:duration=2",
                             "-ac", "2", "-c:a", "pcm_s24le", str(source)],
                            capture_output=True, **ffmpeg_subprocess_kwargs(settings.ffmpeg))
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace"))
    pipeline = Pipeline(settings)
    pipeline.convert([source], folder, ("flac", "aac"))
    report = pipeline.finish()
    report["portable_root"] = str(ROOT)
    report["python_bundled"] = bool(getattr(sys, "frozen", False))
    report["tools"] = {"downloader": str(settings.downloader), "freac": settings.freac, "ffmpeg": str(settings.ffmpeg)}
    if not all(r.status in ("完成", "已验证并跳过") for r in pipeline.results) or len(pipeline.results) != 2:
        raise RuntimeError("Portable codec test failed: " + json.dumps(report, ensure_ascii=True))
    atomic_json(Path(report_path), report)


def main():
    if sys.argv[1:2] == ["--navidrome-setup"]:
        try:
            from extension_host import run_service_setup
            raise SystemExit(run_service_setup(sys.argv[2:]))
        except Exception:
            raise SystemExit(30) from None
    if sys.argv[1:2] == ["--extension-worker"]:
        from extension_host import run_worker
        try:
            run_worker()
        except Exception:
            # The host reports a generic offline state. Never open a console,
            # display a bootloader exception or dump login data.
            raise SystemExit(6) from None
        return
    if sys.argv[1:2] in (["--apply-update"], ["--recover-update"]):
        import windows_update
        ok = windows_update.helper(int(sys.argv[2]), Path(sys.argv[3]).resolve(),
                                   recovery=sys.argv[1] == "--recover-update")
        raise SystemExit(0 if ok else 1)
    if sys.argv[1:2] == ["--update-probe"]:
        import app_updater
        import apple_music_ui
        import tkinter as tk
        if sys.argv[2] != app_updater.APP_VERSION:
            raise SystemExit(2)
        window = tk.Tk()
        window.withdraw()
        window.destroy()
        import windows_update
        if ROOT != Path(sys.executable).resolve().parent or windows_update.version(ROOT) != app_updater.APP_VERSION:
            raise SystemExit(3)
        windows_update.registration(ROOT, app_updater.APP_VERSION)
        return
    if "--tag-self-test" in sys.argv or "--online-match-test" in sys.argv:
        # Redirected logs must support Chinese on non-Chinese Windows hosts.
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
        from frozen_checks import run
        run()
        return
    if "--self-test" in sys.argv:
        self_test(sys.argv[sys.argv.index("--self-test") + 1])
        return
    if "--gui-smoke" in sys.argv:
        import tkinter as tk
        from apple_music_ui import AppleMusicApp, enable_windows_dpi_awareness
        from app_updater import APP_VERSION
        enable_windows_dpi_awareness()
        root = tk.Tk()
        callback_errors = []
        root.report_callback_exception = lambda *exc: callback_errors.append(traceback.format_exception(*exc))
        app = AppleMusicApp(root, interactive=False)
        # Exercise the initial status callback with a service available to open.
        from unittest.mock import patch
        with patch.object(app, "open_service") as open_service:
            app.service_checked({"status": "wsl_ready"})
            root.update()
            open_service.assert_not_called()
        visited = []
        for name in ("discover", "library", "tags", "queue", "convert", "extensions", "settings"):
            app.show_page(name)
            root.update()
            if not app.pages[name].winfo_ismapped():
                raise RuntimeError(f"Page did not open: {name}")
            visited.append(name)
        changelog = app.show_changelog()
        assert changelog is not None and str(changelog.cget("state")) == "disabled"
        contents = changelog.get("1.0", "end")
        assert f"v{APP_VERSION}" in contents and "Windows 安装版和便携版" in contents
        assert "Apple Silicon Mac" not in contents
        changelog.winfo_toplevel().destroy()
        if callback_errors:
            raise RuntimeError(f"Tk callback errors: {callback_errors}")
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
        hwnd = wintypes.HWND(root.winfo_id())
        context = user32.GetWindowDpiAwarenessContext(hwnd)
        pmv2 = bool(user32.AreDpiAwarenessContextsEqual(ctypes.c_void_p(context), ctypes.c_void_p(-4)))
        from importlib import import_module
        modules = ("freac_engine", "music_organizer", "music_library", "music_library_ui",
                   "app_updater", "credentials_store")
        loaded_modules = {name: type(import_module(name).__loader__).__name__ for name in modules}
        atomic_json(Path(sys.argv[sys.argv.index("--gui-smoke") + 1]),
                    {"root": str(ROOT), "title": root.title(), "startup_auto_open_triggered": open_service.called,
                     "pages": visited, "changelog_visible": True, "changelog_text": contents.strip(),
                     "loaded_modules": loaded_modules, "per_monitor_v2": pmv2, "dpi": user32.GetDpiForWindow(hwnd),
                     "tk_callback_errors": len(callback_errors), "bundled": bool(getattr(sys, "frozen", False))})
        root.destroy()
        return
    if "--doctor" in sys.argv or "--service" in sys.argv:
        raise SystemExit("Unsupported desktop option")
    from single_instance import SingleInstance
    guard = SingleInstance(ROOT)
    if not guard.acquire():
        return
    try:
        import threading
        import windows_update
        if windows_update.recover_on_startup(ROOT):
            return
        threading.Thread(target=windows_update.cleanup, kwargs={"handoff_only": True}, daemon=True).start()
        from apple_music_ui import main as ui_main
        ui_main(instance_guard=guard)
    finally:
        guard.release()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        error = traceback.format_exc()
        folder = ROOT / "diagnostics"
        folder.mkdir(exist_ok=True)
        (folder / "startup-error.log").write_text(error, encoding="utf-8")
        if not any(flag in sys.argv for flag in ("--self-test", "--gui-smoke", "--tag-self-test", "--online-match-test", "--update-probe")):
            import tkinter.messagebox
            tkinter.messagebox.showerror("Music 工作台", "启动失败，详见 diagnostics/startup-error.log\n" + error[-1200:])
        sys.exit(1)
