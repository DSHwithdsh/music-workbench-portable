import contextlib
import io
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import app_updater
from apple_music_ui import AppleMusicApp, resolve_download_items
import freac_engine
import music_core as core
from music_library import filter_tracks, group_by_album, scan_music_library
from music_organizer import execute_rename, plan_rename
import music_tags
import service_manager as service
from test_music_tags import fixture_settings


ALBUM = "https://music.apple.com/us/album/id/123"
ONE, TWO = ALBUM + "?i=41", ALBUM + "?i=42"


class PollTests(unittest.TestCase):
    def test_tag_and_library_continue_after_failed_event(self):
        from music_tags_ui import TagPanel
        from music_library_ui import LibraryBrowser

        tag = Mock(events=queue.Queue(), close_after=False)
        broken = Mock(side_effect=ValueError("fixture failure"))
        follow_up = Mock()
        tag.events.put(("callback", (True, broken, None)))
        tag.events.put(("callback", (True, follow_up, 42)))
        TagPanel.poll(tag)
        tag.status.set.assert_called_once()
        follow_up.assert_called_once_with(42)
        tag.after.assert_called_once_with(100, tag.poll)

        browser = Mock(events=queue.Queue(), generation=1, cover_cache={}, now=None)
        browser.events.put(("cover", 1, ("bad", b"bad")))
        browser.events.put(("cover", 1, ("good", b"good")))
        with patch("music_library_ui.tk.PhotoImage", side_effect=[ValueError("bad cover"), "ok"]):
            LibraryBrowser.poll(browser)
        browser.note.set.assert_called_once()
        self.assertEqual(browser.cover_cache, {"good": "ok"})
        browser.draw_grid.assert_called_once()
        browser.after.assert_called_once_with(120, browser.poll)

    def test_destroyed_panels_do_not_reschedule(self):
        from music_tags_ui import TagPanel
        from music_library_ui import LibraryBrowser

        for panel in (TagPanel, LibraryBrowser):
            view = Mock(events=queue.Queue(), close_after=False, now=None)
            view.winfo_exists.return_value = False
            panel.poll(view)
            view.after.assert_not_called()


class QueueTests(unittest.TestCase):
    def test_ffmpeg_child_search_paths_for_both_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle = base / "random-bundle"
            keep = base / "_internal-tools"
            original = os.pathsep.join(map(str, (bundle, bundle / "bin", base / "_INTERNAL/bin", keep)))
            with patch.object(sys, "_MEIPASS", str(bundle), create=True), patch.dict(os.environ, PATH=original):
                for ffmpeg in (base / "deps-win/ffmpeg.exe", base / "codecs/cmdline/ffmpeg.exe"):
                    kwargs = core.ffmpeg_subprocess_kwargs(ffmpeg)
                    self.assertEqual(kwargs["cwd"], str(ffmpeg.parent))
                    self.assertEqual(kwargs["env"]["PATH"].split(os.pathsep), [str(ffmpeg.parent), str(keep)])
                    self.assertEqual(kwargs["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self.assertEqual(os.environ["PATH"], original)

    def test_progress_quality_errors_and_failed_only(self):
        event = core.parse_download_line('AMDL_PROGRESS::{"track_id":42,"name":"Two","progress":37.8,'
                                         '"codec":"ALAC","bit_depth":24,"sample_rate":96000}')
        self.assertEqual(event, dict(title="Two", adamId="42", quality="ALAC 24-bit/96kHz", progress=37))
        for badge in ("Lossless", "AAC 256k", "ALAC 24-bit/96kHz"):
            self.assertEqual(core.parse_download_line(badge + " 52%"), {"quality": badge, "progress": 52})
        for line, state in (("download completed", "完成"), ("Already downloaded", "已跳过"), ("error: offline", "失败")):
            self.assertEqual(core.parse_download_line(line)["status"], state)
        self.assertEqual(core.parse_download_line("AMDL_PROGRESS::bad"), {})
        rows = [dict(url=ONE, status="完成"), dict(url=ALBUM, aggregate=True, status="失败"),
                dict(url=TWO, status="失败"), dict(url=TWO, status="失败")]
        self.assertEqual(core.failed_download_urls(rows), [TWO])

    def test_album_expansion_and_partial_catalog(self):
        header = dict(wrapperType="collection", collectionName="Record", trackCount=2)
        songs = [dict(kind="song", trackId=i, trackName=str(i), collectionId=123) for i in (41, 42)]
        with patch("apple_music_ui.lookup", return_value={"items": [header, *songs], "country": "us"}):
            self.assertEqual([r["url"] for r in resolve_download_items([ALBUM, ONE], {}, "us", False)], [ONE, TWO])
        with patch("apple_music_ui.lookup", return_value={"items": [header, songs[0]], "country": "us"}):
            self.assertEqual([r["url"] for r in resolve_download_items([ALBUM], {}, "us", False)], [ALBUM])

    def test_duplicate_identity_album_completeness_and_normalization(self):
        tracks = [dict(title=" SONG  X ", artist="Ｔest", album="Other", path=f"/Music/Record/{i}.flac",
                       track=i, adamId=str(i+40)) for i in (1, 2)]
        album = dict(url=ALBUM, album="record", artist="Test", trackCount=2)
        by_name = dict(url=ALBUM+"?i=99", artist="Test", title="Song x")
        found = core.find_library_duplicates([ONE, album, by_name], tracks)
        self.assertEqual(set(found), {ONE, ALBUM, by_name["url"]})
        self.assertNotIn(ALBUM, core.find_library_duplicates([album], tracks[:1]))
        self.assertEqual(core.find_library_duplicates([dict(album, artist="Other")], tracks), {})

    def test_structured_failure_wins_over_message_keywords(self):
        for message in ("download not completed", "0 tracks completed", "skipped after failure"):
            for event in (dict(type="track_error"), dict(status="failed")):
                with self.subTest(message=message, event=event):
                    line = "AMDL_PROGRESS::" + json.dumps(dict(event, message=message, track_id=42))
                    self.assertEqual(core.parse_download_line(line),
                                     dict(status="失败", detail=message, adamId="42"))

    def test_engine_stream_group_and_track_event_types(self):
        line = 'AMDL_PROGRESS::{"name":"Song","tracknum":1,"type":"trackstream","streamgroup":"audio-alac-stereo-44100-16"}'
        self.assertEqual(core.parse_download_line(line)["quality"], "ALAC 16-bit/44.1kHz")
        for kind, state in (("track_error", "失败"), ("track_complete", "完成"), ("track_skip", "已跳过")):
            self.assertEqual(core.parse_download_line("AMDL_PROGRESS::" + json.dumps(dict(type=kind)))["status"], state)
        event = 'AMDL_PROGRESS::{"type":"bytes","downloaded_bytes":17,"total_bytes":20}'
        self.assertEqual(core.parse_download_line(event)["progress"], 85)

    def test_retry_resolves_only_selected_playlist_track(self):
        playlist = "https://music.apple.com/us/playlist/id/pl.fixture"
        key = playlist + "#mw-track-2"
        songs = [dict(trackId=i, trackName=str(i)) for i in (41, 42)]
        with patch("apple_music_ui.collection_tracks", return_value=songs):
            retries = resolve_download_items([key], {key: {"title": "42"}}, "us", True)
            self.assertEqual([r["url"] for r in retries], ["https://music.apple.com/us/song/id/42"])
            with self.assertRaises(ValueError):
                resolve_download_items([key], {key: {"title": "Changed"}}, "us", True)


class EmbeddedTests(unittest.TestCase):
    # Exercise the actual CLI, pipe buffering, JSON framing and process exit.
    # The Windows helper child stands in for wsl.exe and deliberately omits a newline.
    harness = """
import os, subprocess, sys, threading
from pathlib import Path
import service_manager as sm
from unittest.mock import patch
launch = subprocess.Popen
launched = False
def fake(args, **kwargs):
    global launched
    assert args[-1] == 'fixture:fixture-pass'
    launched = True
    return launch([sys.executable, '-u', '-c', os.environ['FIXTURE_CHILD']], **kwargs)
def ports():
    root = Path(os.environ['MUSIC_WORKBENCH_ROOT'])
    if launched and threading.current_thread() is threading.main_thread():
        (root / 'probed').touch()
    return [10020, 20020] if (root / 'ready').exists() else []
saved = ('fixture','fixture-pass') if os.environ['FIXTURE_SAVED'] == '1' else None
with patch.object(sm, 'has_account_session', return_value=False), patch.object(sm, 'ports_ready', side_effect=ports), patch.object(sm,'read_state',return_value={'name':'fixture'}), patch.object(sm,'setup',return_value=True), patch.object(sm.credentials_store,'load_credentials',return_value=saved), patch.object(sm.subprocess,'Popen',side_effect=fake):
    sys.exit(sm.main())
"""
    child_setup = """
import os, sys, time
from pathlib import Path
root = Path(os.environ['MUSIC_WORKBENCH_ROOT'])
sys.stdout.reconfigure(encoding='utf-8')
def wait_for_probe():
    deadline = time.monotonic() + 4
    while not (root / 'probed').exists():
        if time.monotonic() > deadline:
            sys.exit(19)
        time.sleep(.005)
"""
    read_code = """
code = input()
print('fixture:fixture-pass ' + code, flush=True)
if code == '123456':
    (root / 'ready').touch()
    time.sleep(.55)
sys.exit(0 if code == '123456' else 17)
"""

    def session(self, saved, cancel=False, child=None, ready_on_cancel=False, probe_stale=False,
                expected_exit=0):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        if child is None:
            child = "print('Verification ', end='', flush=True); print('code: ', end='', flush=True)\n" + self.read_code
        flags = ["--embedded"] if saved else ["--start", "--embedded"]
        p = subprocess.Popen([sys.executable, "-u", "-c", self.harness, *flags],
                             env=dict(os.environ, FIXTURE_SAVED=str(int(saved)), FIXTURE_CHILD=self.child_setup + child,
                                      MUSIC_WORKBENCH_ROOT=str(root), MUSIC_WORKBENCH_CRED_DIR=str(root / "backup")),
                             encoding="utf-8", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        messages = queue.Queue()
        def read():
            for line in p.stdout:
                messages.put(line.strip())
            messages.put(None)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        kinds, log = [], []
        try:
            if probe_stale:
                p.stdin.write(json.dumps({"code": "999999", "request_id": 99}) + "\n")
                p.stdin.flush()
            while (line := messages.get(timeout=12)) is not None:
                if line.startswith(service.PROMPT):
                    prompt = json.loads(line[len(service.PROMPT):])
                    kind = prompt["kind"]
                    if kind == "2fa_closed":
                        continue
                    kinds.append(kind)
                    data = {"apple_id": "fixture", "password": "fixture-pass"} if kind == "credentials" else {"code": "123456"}
                    if (root / "prompt-time").exists():
                        elapsed = time.monotonic() - float((root / "prompt-time").read_text())
                        self.assertGreaterEqual(elapsed, service.OTP_PAUSE - .02)
                    if ready_on_cancel:
                        (root / "ready").touch()
                        p.stdin.write(json.dumps({"cancel": True, "request_id": prompt["request_id"]}) + "\n")
                    if cancel:
                        data = {"cancel": True}
                    if kind == "2fa":
                        data["request_id"] = prompt["request_id"]
                        if probe_stale:
                            p.stdin.write(json.dumps({"code": "777777", "request_id": data["request_id"] + 1}) + "\n")
                    p.stdin.write(json.dumps(data) + "\n")
                    if probe_stale and kind == "2fa":
                        p.stdin.write(json.dumps(dict(data, code="888888")) + "\n")
                    p.stdin.flush()
                else:
                    log.append(line)
            self.assertEqual(p.wait(timeout=5), expected_exit, log)
        finally:
            p.kill()
            p.wait()
            reader.join(3)
            p.stdin.close()
            p.stdout.close()
        self.assertNotIn("fixture-pass", "\n".join(log))
        self.assertNotIn("123456", "\n".join(log))
        if ready_on_cancel or probe_stale:
            self.assertTrue((root / "checked").is_file(), log)
        return kinds

    def test_http_debug_and_banner_pause_without_prompt(self):
        child = """
print('[MediaPlatform] HTTPRequest::_uncachedStartRequestWithTimeout() OUT url: https://auth.itunes.apple.com/auth/v1/otp/1.5/verify')
time.sleep(.55)
print('URLRequest: finished request ... /otp/1.5/verify')
time.sleep(.55)
print('正在启动服务。验证码可在工作台中输入。')
time.sleep(.55)
"""
        self.assertEqual(self.session(True, child=child, expected_exit=1), [])

    def test_continued_output_or_ready_ports_cancel_pending_prompt(self):
        for activity in ("print('automatic login continued')", "(root / 'ready').touch()",
                         "print('automatic login continued'); (root / 'ready').touch()"):
            with self.subTest(activity=activity):
                child = "print('Verification code: ')\nwait_for_probe()\n" + activity + "\ntime.sleep(.6)"
                self.assertEqual(self.session(True, child=child, expected_exit=0 if "'ready'" in activity else 1), [])

    def test_process_exit_cancels_pending_prompt(self):
        self.assertEqual(self.session(True, child="print('Enter 2FA code: ')\nwait_for_probe()", expected_exit=1), [])

    def test_ports_already_ready_when_prompt_arrives(self):
        child = "(root / 'ready').touch()\nprint('Enter 2FA code: ', flush=True)\ntime.sleep(.6)"
        self.assertEqual(self.session(True, child=child), [])

    def test_progress_appended_to_unterminated_prompt(self):
        child = ("print('Enter 2FA code: ', end='', flush=True)\nwait_for_probe()\n"
                 "print('automatic login continued')\ntime.sleep(.6)")
        self.assertEqual(self.session(True, child=child, expected_exit=1), [])

    def test_paused_interactive_prompts_forward_code_after_debounce(self):
        for prompt, ending in (("Enter 2FA code: ", ""), ("Verification code: ", "\r\n"),
                               ("请输入 Apple 验证码：", "")):
            with self.subTest(prompt=prompt):
                child = (f"(root / 'prompt-time').write_text(str(time.monotonic()))\n"
                         f"print({prompt!r}, end={ending!r}, flush=True)\n" + self.read_code)
                self.assertEqual(self.session(True, child=child), ["2fa"])

    def test_no_more_input_after_authentication(self):
        child = ("import threading\nreceived = []\n"
                 "threading.Thread(target=lambda: received.append(os.read(0, 64)), daemon=True).start()\n"
                 "print('Enter 2FA code: ', flush=True)\ntime.sleep(1.2)\nassert not received\n(root/'checked').touch()")
        self.assertEqual(self.session(True, child=child, ready_on_cancel=True), ["2fa"])

    def test_only_current_challenge_accepts_one_response(self):
        child = """import threading
print('Enter 2FA code: ', flush=True)
assert input() == '123456'
received = []
threading.Thread(target=lambda: received.append(os.read(0, 64)), daemon=True).start()
time.sleep(.45)
assert not received
(root/'checked').touch()
(root/'ready').touch()
time.sleep(.55)
"""
        self.assertEqual(self.session(False, child=child, probe_stale=True), ["credentials", "2fa"])

    def test_saved_credentials_only_prompt_for_otp(self):
        self.assertEqual(self.session(True), ["2fa"])

    def test_credentials_then_partial_line_otp(self):
        self.assertEqual(self.session(False), ["credentials", "2fa"])

    def test_cancel_and_eof(self):
        self.assertEqual(self.session(False, cancel=True), ["credentials"])
        self.assertEqual(self.session(True, cancel=True), ["2fa"])
        with patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(service.embedded_credentials())


class ServicePromptGuiTests(unittest.TestCase):
    def setUp(self):
        self.app = AppleMusicApp.__new__(AppleMusicApp)
        self.app.interactive = True
        self.app.root = Mock()
        self.app.root.after_idle.side_effect = lambda fn, *args: fn(*args)
        self.app.service = Mock()
        self.app.service_button = Mock()
        self.app.service_dot = Mock()
        self.app.code_button = Mock()
        self.app.phase = Mock()
        self.app.pending_otp = self.app.otp_dialog = None
        self.app.login_stage = "starting"
        self.app.append_service_log = Mock()
        self.app.last_otp_id = 0
        self.process = self.app.service_process = Mock()
        self.process.poll.return_value = None
        self.status = self.enterContext(patch("music_app.service_status", return_value={10020: True, 20020: True}))
        self.dialog = self.enterContext(patch("music_app.simpledialog.askstring", return_value="123456"))

    def test_ready_at_callback_suppresses_dialog_and_cancel(self):
        self.app.service_prompt(self.process, {"kind": "2fa", "request_id": 1})
        self.dialog.assert_not_called()
        self.process.stdin.write.assert_not_called()

    def test_partial_readiness_still_requests_code(self):
        self.status.return_value[20020] = False
        self.app.service_prompt(self.process, {"kind": "2fa", "request_id": 1})
        self.dialog.assert_called_once()
        self.assertEqual(json.loads(self.process.stdin.write.call_args.args[0]), {"code": "123456", "request_id": 1})

    def test_manual_code_and_dismissal_after_readiness(self):
        self.app.quick_code()
        self.dialog.assert_not_called()
        self.process.stdin.write.assert_not_called()


class LocalWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("music_core.ROOT", self.base))
        self.enterContext(patch("music_tags.ROOT", self.base))
        self.enterContext(patch("music_core.CONFIG", self.base / "settings.json"))
        self.settings = fixture_settings(self.base / "Library")
        self.src = self.base / "Original.m4a"
        self.cover = self.base / "cover.png"
        self.events = []
        self.pipe = core.Pipeline(self.settings, lambda *event: self.events.append(event))
        for args in (["-f", "lavfi", "-i", "sine=duration=1:sample_rate=48000", "-metadata", "title=One",
                      "-metadata", "artist=Artist", "-metadata", "album=Record", "-metadata", "track=1", "-c:a", "alac", self.src],
                     ["-f", "lavfi", "-i", "color=s=16x16", "-frames:v", "1", self.cover]):
            code, detail = self.pipe.run_process([self.settings.ffmpeg, "-v", "error", *args])
            self.assertEqual(code, 0, detail)
        self.src.with_suffix(".lrc").write_text("[00:00.25]line", encoding="utf-8")

    def app(self):
        root = tk.Tk()
        def close():
            for timer in root.tk.splitlist(root.tk.call("after", "info")):
                root.tk.call("after", "cancel", timer)
            root.destroy()
        self.addCleanup(close)
        with patch.object(core.Settings, "load", return_value=self.settings):
            app = AppleMusicApp(root, interactive=False)
        return app

    def wait(self, app, predicate):
        deadline = time.monotonic() + 30
        while not predicate() and time.monotonic() < deadline:
            app.root.update()
            time.sleep(.015)
        self.assertTrue(predicate(), app.phase.get())

    @unittest.skipUnless(sys.platform == "win32", "Windows shell")
    def test_explorer_drop(self):
        import struct
        import windows_drop as drop
        from ctypes import windll, memmove, c_void_p, c_size_t, c_uint

        app = self.app()
        app.root.update()
        app.root.iconify()
        app.root.update()
        app.root.deiconify()
        app.root.update()
        frame = app.file_drop.hwnd
        self.assertTrue(frame)
        self.assertEqual(frame, drop.ancestor(app.root.winfo_id(), 2))

        def send(*names):
            # DROPFILES + double-NUL-terminated UTF-16 paths. The receiver owns HDROP.
            payload = struct.pack("<5I", 20, 0, 0, 0, 1) + ("\0".join(map(str, names)) + "\0\0").encode("utf-16le")
            handle = drop.api(windll.kernel32, "GlobalAlloc", c_void_p, c_uint, c_size_t)(0x42, len(payload))
            pointer = drop.api(windll.kernel32, "GlobalLock", c_void_p, c_void_p)(handle)
            self.assertTrue(pointer)
            memmove(pointer, payload, len(payload))
            drop.api(windll.kernel32, "GlobalUnlock", c_uint, c_void_p)(handle)
            drop.api(windll.user32, "SendMessageW", c_size_t, *drop.signature)(frame, drop.WM_DROPFILES, handle, 0)

        song = self.base / "临时 歌曲 [1] & 2.m4a"
        shutil.copyfile(self.src, song)
        app.show_page("tags")
        send(song)
        panel = app.tag_panel
        self.wait(app, lambda: bool(panel.rows) and not panel.busy)
        self.assertEqual(panel.selected_paths(), [str(song)])
        panel.field_vars["title"].set("未保存")
        with patch("music_tags_ui.messagebox.askyesno", return_value=False) as ask:
            send(self.src)
            self.wait(app, lambda: ask.called)
        self.assertEqual(panel.field_vars["title"].get(), "未保存")
        with patch("music_tags_ui.messagebox.askyesno", return_value=True):
            send(self.base)
            self.wait(app, lambda: len(panel.rows) == 2 and not panel.busy)
        self.assertEqual(panel.folder.get(), str(self.base))
        app.show_page("convert")
        cue = self.base / "整轨.cue"
        cue.write_text('TITLE "Disc"\nFILE "Original.m4a" WAVE\nTRACK 01 AUDIO\nTITLE "Part"\nINDEX 01 00:00:00', encoding="utf-8")
        send(cue)
        self.wait(app, lambda: app.studio_mode.get() == "cue")
        self.assertEqual(app.cue_sheet.path, cue)
        send(song, self.src, song)
        self.wait(app, lambda: app.source_mode.get() == "files")
        self.assertEqual(app.file_selection, [song, self.src])
        self.assertEqual(app.studio_mode.get(), "batch")
        with patch.object(app, "activity_busy", return_value=True):
            send(self.base)
            self.wait(app, lambda: "任务进行中" in app.phase.get())
            self.assertEqual(app.source_mode.get(), "files")
        send(self.base)
        self.wait(app, lambda: app.source_mode.get() == "folder")
        self.assertEqual(app.source_folder.get(), str(self.base))
        send(song)
        self.wait(app, lambda: app.file_selection == [song])
        self.assertIn(song.name, app.selection_label.cget("text"))
        send(self.cover)
        self.wait(app, lambda: "支持的音频" in app.phase.get())
        self.assertEqual(app.source_mode.get(), "files")
        self.assertEqual(app.file_selection, [song])
        self.assertFalse(app.busy)
        app.show_page("settings")
        self.assertIsNone(app.file_drop.page)

    def test_resolve_lrc_conflicts(self):
        app = self.app()
        app.show_page("tags")
        panel = app.tag_panel
        panel.notebook.select(panel.tabs["歌词编辑"])
        music, lyrics = self.base / "歌曲", self.base / "歌词"
        name = "同名作品" * 6
        files = [music / str(i) / (name + ".m4a") for i in range(6)]
        for audio in files:
            audio.parent.mkdir(parents=True)
            shutil.copyfile(self.src, audio)
        original = {p: core.file_hash(p) for p in files}
        paths = [lyrics / ("很长的父目录" * 5 + version) / "共同目录" / (name + ".lrc")
                 for version in ("A", "B", "C")]
        for i, path in enumerate(paths):
            path.parent.mkdir(parents=True)
            path.write_text(f"[00:00.10]版本 {i}", encoding="utf-8")
        with patch("music_tags_ui.filedialog.askdirectory", side_effect=[str(music), str(lyrics)]):
            panel.pick_folder()
            self.wait(app, lambda: not panel.busy)
            panel.pick_lyrics_folder()
            self.wait(app, lambda: not panel.busy)
        app.root.update()
        self.assertEqual(len(list(panel.lrc_conflicts())), 6)
        self.assertTrue(panel.conflict_button.winfo_ismapped())
        def dialog():
            panel.conflict_button.invoke()
            app.root.update()
            return app.root.grab_current()
        view = dialog()
        view.skip.invoke()
        view.cancel.invoke()
        self.assertEqual(len(list(panel.lrc_conflicts())), 6)
        view = dialog()
        view.geometry("640x480")
        app.root.update()
        order = []
        for i in range(6):
            self.assertFalse(view.listing.curselection())
            self.assertTrue(view.accept.instate(["disabled"]))
            order.append(Path(view.audio.get()))
            for button in (view.skip, view.accept, view.cancel, view.listing, view.details):
                self.assertTrue(button.winfo_ismapped())
                parent = button.master
                while parent is not None:
                    for axis, size in (("rootx", "width"), ("rooty", "height")):
                        start = getattr(button, "winfo_" + axis)() - getattr(parent, "winfo_" + axis)()
                        self.assertGreaterEqual(start, 0)
                        self.assertLessEqual(start + getattr(button, "winfo_" + size)(),
                                             getattr(parent, "winfo_" + size)())
                    if parent == view:
                        break
                    parent = parent.master
            if i in (0, 2, 5):
                index = {0: 1, 2: 2, 5: 0}[i]
                for candidate in (2, index):
                    view.listing.selection_clear(0, "end")
                    view.listing.selection_set(candidate)
                    view.listing.event_generate("<<ListboxSelect>>")
                self.wait(app, lambda: view.accept.instate(["!disabled"]))
                self.assertIn(str(paths[index]), view.details.get("1.0", "end"))
                self.assertEqual(view.choice.text, f"[00:00.10]版本 {index}")
                view.accept.invoke()
            else:
                view.skip.invoke()
            app.root.update()
        self.assertCountEqual(order, files)
        self.assertEqual({p: core.file_hash(p) for p in files}, original)
        self.assertFalse(panel.conflict_button.winfo_ismapped())
        self.assertIn("已选歌词 3 首，跳过 3 首", panel.status.get())
        paths[2].write_text("预览后已被修改", encoding="utf-8")
        with patch("music_tags_ui.messagebox.askyesno", return_value=True) as confirm:
            panel.embed_selected_lrc()
            self.wait(app, lambda: not panel.busy)
            self.assertIn("完成 2 首，跳过 3 首，失败 1 首", panel.status.get())
            self.assertEqual(music_tags.read_track(order[0])["lyrics"], "[00:00.10]版本 1")
            self.assertEqual(music_tags.read_track(order[5])["lyrics"], "[00:00.10]版本 0")
            for audio in order[1:5]:
                self.assertEqual(core.file_hash(audio), original[audio])
            panel.tree.selection_set([row for row, entry in panel.rows.items()
                                      if Path(entry["track"]["path"]) != order[2]])
            app.root.update()
            panel.embed_selected_lrc()
            self.assertFalse(panel.busy)
            confirm.assert_called_once()
        panel.match_folder()
        self.wait(app, lambda: not panel.busy)
        self.assertEqual(len(list(panel.lrc_conflicts())), 3)

    def test_separate_lyrics_directory(self):
        app = self.app()
        app.show_page("tags")
        panel = app.tag_panel
        panel.notebook.select(panel.tabs["歌词编辑"])
        music, lyrics = self.base / "歌曲 & 测试", self.base / "独立歌词 [1]"
        files, before, data = {}, {}, {}
        for stem in ("甲/同名", "乙/同名", "丙/唯一", "缺失", "重复", "已有", "变化"):
            audio = music / (stem + ".m4a")
            audio.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.src, audio)
            if stem == "已有":
                music_tags.set_tags(audio, {"lyrics": "原来的歌词"})
            before[stem] = core.file_hash(audio)
            files[stem] = audio
        local = files["缺失"].with_suffix(".lrc")
        local.write_text("本地歌词", encoding="utf-8")
        for stem in ("甲/同名", "乙/同名", "另一个目录/唯一", "甲/重复", "乙/重复", "已有", "变化"):
            path = lyrics / (stem + ".LRC")
            path.parent.mkdir(parents=True, exist_ok=True)
            data[stem] = "[00:00.12]" + stem
            path.write_text(data[stem], encoding="utf-8-sig")
        def click(label):
            next(b for b in panel.buttons if b.cget("text") == label).invoke()
            self.wait(app, lambda: not panel.busy)
        with patch("music_tags_ui.filedialog.askdirectory", return_value=str(music)):
            click("选择文件夹")
        with patch("music_tags_ui.filedialog.askdirectory", return_value=str(lyrics)):
            click("选择歌词文件夹…")
        self.assertEqual(len(panel.selected()), 7)
        self.assertEqual(panel.folder_matches[str(files["重复"])].error, "同名冲突")
        self.assertEqual(panel.folder_matches[str(files["缺失"])].error, "缺少同名 LRC")
        row = next(r for r in panel.rows if panel.rows[r]["track"]["path"] == str(files["甲/同名"]))
        panel.tree.selection_set(row)
        app.root.update()
        self.assertEqual(panel.sidecar_box.get("1.0", "end-1c"), data["甲/同名"])
        click("加载匹配 LRC")
        self.assertEqual(panel.lyrics_box.get("1.0", "end-1c"), data["甲/同名"])
        panel.tree.selection_set(panel.tree.get_children())
        app.root.update()
        changed = lyrics / "变化.LRC"
        changed.write_text("已修改", encoding="utf-8")
        hashes = {p: core.file_hash(p) for p in lyrics.rglob("*.LRC")}
        with patch("music_tags_ui.messagebox.askyesno", return_value=True):
            click("批量内嵌同名 LRC")
        self.assertIn("完成 3 首，跳过 3 首，失败 1 首", panel.status.get())
        for stem in ("甲/同名", "乙/同名", "丙/唯一"):
            expected = data["另一个目录/唯一" if stem == "丙/唯一" else stem]
            self.assertEqual(music_tags.read_track(files[stem])["lyrics"], expected)
        for stem in ("重复", "缺失", "已有", "变化"):
            self.assertEqual(core.file_hash(files[stem]), before[stem])
        click("重新匹配")
        with patch("music_tags_ui.messagebox.askyesno", return_value=True):
            click("批量内嵌同名 LRC")
        self.assertEqual(music_tags.read_track(files["变化"])["lyrics"], "已修改")
        self.assertEqual(hashes, {p: core.file_hash(p) for p in lyrics.rglob("*.LRC")})
        self.assertEqual(list(music.rglob("*.lrc")), [local])
        click("恢复同目录")
        self.assertIsNone(panel.lyrics_root)
        with patch("music_tags_ui.messagebox.askyesno", return_value=True):
            click("批量内嵌同名 LRC")
        self.assertEqual(music_tags.read_track(files["缺失"])["lyrics"], "本地歌词")

    def test_batch_embed_local_sidecars(self):
        app = self.app()
        app.show_page("tags")
        panel = app.tag_panel
        panel.notebook.select(panel.tabs["歌词编辑"])
        folder = self.base / "批量 歌词"
        expected, originals, sidecars, files = {}, {}, {}, {}
        for name, text, codec in [
                ("A/同名", "[00:00.12]第一首\r\n[00:00.50]第二行", "utf-8-sig"),
                ("B/同名", "[00:00.22]另一个版本", "gb18030"),
                ("中文 & 日文", "[00:00.33]歌詞テスト", "utf-16"),
                ("已有", "不应覆盖", "utf-8"), ("无文件", None, "utf-8"),
                ("空白", "  \r\n", "utf-8"), ("无正文", "[ar:测试]\n[00:00.00]", "utf-8"),
                ("损坏", "\0\0二进制", "utf-8"), ("扫描后更改", "原稿", "utf-8"),
                ("未选中", "不应写入", "utf-8")]:
            path = folder / (name + ".m4a")
            path.parent.mkdir(parents=True, exist_ok=True)
            files[name] = path
            shutil.copyfile(self.src, path)
            if name == "已有":
                music_tags.set_tags(path, {"lyrics": "保留原文"})
            if text is not None:
                lrc = path.with_suffix(".LRC" if name == "B/同名" else ".lrc")
                sidecars[lrc] = text.encode(codec)
                lrc.write_bytes(sidecars[lrc])
            if codec != "utf-8":
                expected[path] = text
            originals[path] = core.file_hash(path)
        panel.folder.set(str(folder))
        panel.scan_folder()
        self.wait(app, lambda: not panel.busy)
        self.assertEqual(len(panel.selected()), len(files))
        panel.tree.selection_remove(next(r for r in panel.rows if panel.rows[r]["track"]["path"] == str(files["未选中"])))
        app.root.update()
        stale = files["扫描后更改"].with_suffix(".lrc")
        sidecars[stale] = b"changed"
        stale.write_bytes(sidecars[stale])
        button = next(b for b in panel.buttons if b.cget("text") == "批量内嵌同名 LRC")
        with patch("music_tags_ui.messagebox.askyesno", return_value=False) as ask:
            button.invoke()
            ask.assert_called_once()
            self.assertFalse(panel.busy)
        with patch("music_tags_ui.messagebox.askyesno", return_value=True), \
                patch("music_tags_ui.Matcher.match", side_effect=AssertionError("offline")) as online:
            button.invoke()
            self.wait(app, lambda: not panel.busy)
            online.assert_not_called()
        self.assertIn("完成 3 首，跳过 5 首，失败 1 首", panel.status.get())
        for path, digest in originals.items():
            if path in expected:
                self.assertEqual(music_tags.read_track(path)["lyrics"], expected[path])
                self.assertEqual(self.pipe.pcm_hash(path), self.pipe.pcm_hash(self.src))
            else:
                self.assertEqual(core.file_hash(path), digest)
        for lrc, data in sidecars.items():
            self.assertEqual(lrc.read_bytes(), data)
        self.assertFalse(list(folder.rglob("*.txt")))
        self.assertFalse(list(folder.rglob(".tag-stage-*")))
        self.assertEqual(len([r for r in panel.rows.values() if r.get("backup")]), 3)

    def test_offline_gui_convert_cue_tags_library_release_check(self):
        with patch("music_core.service_status", return_value={10020: False, 20020: False}) as ports, \
             patch("music_app.inspect_environment", return_value={"status": "wsl_missing"}) as environment, \
             patch.object(AppleMusicApp, "open_service") as launch, patch("app_updater.urlopen", side_effect=TimeoutError) as fetch:
            app = self.app()
            app.service_checked({"status": "wsl_missing"})
            app.show_page("settings")
            self.assertFalse({"amdl_root", "freac"} & app.vars.keys())
            original = app.vars["output"].get()
            with patch("music_app.filedialog.askdirectory", return_value=str(self.base)):
                app.browse_library()
            self.assertEqual(app.read_settings().output, str(self.base))
            app.vars["output"].set(original)
            app.show_page("convert")
            custom = self.base / "转码 输出"
            custom.mkdir()
            def click(label):
                bar = next(w for w in app.pages["convert"].winfo_children()
                           if any(b.winfo_class() == "TButton" and b["text"] == "选择目录…" for b in w.winfo_children()))
                next(b for b in bar.winfo_children() if b.winfo_class() == "TButton" and b["text"] == label).invoke()
            self.assertIn("(默认)", app.transcode_path_text.get())
            with patch("apple_music_ui.filedialog.askdirectory", return_value=str(custom)):
                click("选择目录…")
            self.assertEqual(core.Settings.load().effective_transcode_output, custom)
            self.assertEqual(json.loads(core.CONFIG.read_text(encoding="utf-8"))["transcode_output"], custom.name)
            self.assertEqual(app.transcode_path_text.get(), str(custom))
            with patch.object(app, "open_folder") as opened:
                click("打开目录")
                opened.assert_called_once_with(custom)
            app.source_mode.set("files")
            app.file_selection = [self.src]
            app.start_convert()
            self.wait(app, lambda: app.last_report and not app.busy)
            self.assertEqual(app.last_report["results"][0]["status"], "完成")
            self.assertTrue(Path(app.last_report["results"][0]["output"]).is_relative_to(custom))
            folder = self.base / "inputs"
            folder.mkdir()
            shutil.copyfile(self.src, folder / "Folder track.m4a")
            app.source_mode.set("folder")
            app.source_folder.set(str(folder))
            app.start_convert()
            self.wait(app, lambda: not app.busy)
            completed, = app.last_report["results"]
            self.assertEqual(completed["status"], "完成", completed)
            self.assertTrue(Path(completed["output"]).is_relative_to(custom))
            cue = self.base / "disc.cue"
            cue.write_text('TITLE "Record"\nFILE "Original.m4a" WAVE\nTRACK 01 AUDIO\nTITLE "Part"\nINDEX 01 00:00:00', encoding="utf-8")
            app.cue_sheet = freac_engine.parse_cue(cue, self.pipe.probe)
            app.studio_mode.set("cue")
            app.start_convert()
            self.wait(app, lambda: not app.busy)
            self.assertEqual(app.last_report["results"][0]["status"], "完成")
            target = Path(app.last_report["results"][0]["output"])
            self.assertTrue(target.is_relative_to(custom))
            self.assertEqual(target.parent.name, cue.stem)
            click("恢复默认")
            restored = core.Settings.load()
            self.assertEqual(restored.transcode_output, "")
            self.assertEqual(restored.effective_transcode_output, Path(self.settings.output))
            with patch.object(app, "open_folder") as opened:
                click("打开目录")
                opened.assert_called_once_with(restored.effective_transcode_output)
            self.assertIn("(默认)", app.transcode_path_text.get())
            writer = music_tags.TagWriter(self.settings)
            music_tags.apply_batch_edits([target], {"album": "Offline", "artist": "Artist"}, writer=writer)
            music_tags.replace_cover([target], self.cover, writer=writer)
            text = music_tags.shift_lrc_timestamps("[00:00.25]line", 500)
            target.with_suffix(".lrc").write_text(text, encoding="utf-8")
            music_tags.embed_lrc_file(target, writer=writer)
            moved = execute_rename(plan_rename([target], self.base / "sorted"))[0]
            self.assertEqual(moved.status, "moved", moved.reason)
            track = music_tags.read_track(moved.destination)
            self.assertTrue(track["cover"])
            self.assertIn("[00:00.75]", track["lyrics"])
            albums = group_by_album(filter_tracks(scan_music_library(self.base / "sorted"), "Offline", "Artist"))
            self.assertEqual(len(albums), 1)
            app.check_updates()
            fetch.assert_not_called()
            self.assertEqual(app_updater.check_latest_release()["status"], "error")
            ports.assert_not_called()
            environment.assert_not_called()
            launch.assert_not_called()

    def test_automatic_completion_preserves_raw_tags_and_all_covers(self):
        from mutagen.flac import FLAC, Picture
        from mutagen.mp4 import MP4, MP4Cover
        self.settings.auto_tag_after_download = True
        image = self.cover.read_bytes()
        artist = ["", "原始艺人", "Guest"]
        alac = MP4(self.src)
        alac["©ART"], alac["©gen"] = artist, ["  "]
        alac["covr"] = [MP4Cover(b"", imageformat=MP4Cover.FORMAT_JPEG),
                        MP4Cover(image, imageformat=MP4Cover.FORMAT_PNG)]
        alac.save()
        flac = self.base / "with-tags.flac"
        rc, msg = self.pipe.run_process([self.settings.ffmpeg, "-v", "error", "-i", str(self.src),
                                         "-map", "0:a:0", "-map_metadata", "-1", "-c:a", "flac", str(flac)])
        self.assertEqual(rc, 0, msg)
        lossless = FLAC(flac)
        lossless["artist"], lossless["albumartist"], lossless["album artist"] = artist, [""], ["原始专辑艺人"]
        lossless["date"], lossless["year"], lossless["custom"] = [""], ["1997"], ["x", "y"]
        for kind, data in ((3,image), (4,image)):
            picture = Picture()
            picture.type, picture.mime, picture.desc, picture.data = kind, "image/png", str(kind), data
            lossless.add_picture(picture)
        lossless.save()
        meta = dict(ready=True, title="匹配歌名", artist="匹配艺人", albumartist="匹配专辑艺人",
                    date="2026", genre="Classical", album="在线专辑", tracknumber="9")
        results = [core.Result(str(path),"original","完成",str(path)) for path in (self.src,flac)]
        with patch("music_matching.Matcher.metadata", return_value=[meta]), patch("music_catalog.artwork_png") as art:
            self.pipe.after_download(results, self.base, [])
        self.assertTrue(all(r.status == "完成" for r in results), results)
        art.assert_not_called()
        alac = MP4(results[0].output)
        self.assertEqual(alac["©ART"], artist)
        self.assertEqual(alac["©nam"], ["One"])
        self.assertEqual(alac["trkn"], [(1,0)])
        self.assertEqual(alac["©gen"], ["Classical"])
        self.assertEqual([(c.imageformat,bytes(c)) for c in alac["covr"]],
                         [(MP4Cover.FORMAT_JPEG,b""), (MP4Cover.FORMAT_PNG,image)])
        lossless = FLAC(results[1].output)
        self.assertEqual(lossless["artist"], artist)
        self.assertEqual((lossless["albumartist"],lossless["album artist"]), ([""],["原始专辑艺人"]))
        self.assertEqual((lossless["date"],lossless["year"],lossless["custom"]), ([""],["1997"],["x","y"]))
        self.assertEqual((lossless["title"],lossless["genre"]), (["匹配歌名"],["Classical"]))
        self.assertEqual([(p.type,p.desc,p.data) for p in lossless.pictures], [(3,"3",image),(4,"4",image)])

    def test_automatic_completion_respects_wav_info_with_no_id3(self):
        from mutagen.wave import WAVE
        wav = self.base / "info.wav"
        code, message = self.pipe.run_process([self.settings.ffmpeg, "-v", "error", "-i", self.src, "-map", "0:a:0",
                                               "-metadata", "title=原 RIFF 歌名", "-metadata", "artist=原 RIFF 艺人",
                                               "-c:a", "pcm_s16le", wav])
        self.assertEqual(code, 0, message)
        self.assertIsNone(WAVE(wav).tags)
        self.settings.auto_tag_after_download = True
        result = core.Result(str(wav),"wav","完成",str(wav))
        meta = dict(ready=True,title="匹配歌名",artist="匹配艺人",genre="Classical")
        with patch("music_matching.Matcher.metadata",return_value=[meta]), patch("music_catalog.artwork_png",return_value=None):
            self.pipe.after_download([result],self.base,[])
        self.assertEqual(result.status,"完成",result)
        tags = WAVE(result.output).tags
        self.assertNotIn("TIT2",tags)
        self.assertNotIn("TPE1",tags)
        preserved = music_tags.read_track(result.output)
        self.assertEqual((preserved["title"],preserved["artist"],preserved["genre"]),("原 RIFF 歌名","原 RIFF 艺人","Classical"))

    def test_edit_during_tag_read_is_preserved(self):
        from mutagen.mp4 import MP4
        load = music_tags._open_audio
        def read_then_edit(path):
            snapshot = load(path)
            updated = MP4(path)
            updated["©gen"] = ["其他编辑器"]
            updated.save()
            return snapshot
        with patch.object(music_tags,"_open_audio",side_effect=read_then_edit):
            track = music_tags.read_track(self.src)
        self.assertEqual(track["genre"], "")
        with self.assertRaisesRegex(ValueError, "变化"):
            music_tags.TagWriter(self.settings).write(track, {"genre":"在线填充"})
        self.assertEqual(MP4(self.src)["©gen"], ["其他编辑器"])

    def test_restore_auto_tags_after_download_publication(self):
        self.settings.auto_tag_after_download = True
        self.settings.auto_embed_lyrics_after_download = True
        self.settings.auto_organize_after_download = True
        music_tags.mutagen.File(self.src).delete()
        original = self.src.read_bytes()

        def download(args, **kwargs):
            if args[0] != str(self.settings.downloader):
                return run(args, **kwargs)
            folder = Path(args[args.index("-alac-save-folder") + 1])
            (folder / self.src.name).write_bytes(original)
            return 0, ""

        run = self.pipe.run_process
        meta = dict(ready=True, title="Published", artist="Artist", album="Album")
        lyric = dict(ready=True, syncedLyrics="[00:00.25]line")
        with (patch.object(self.pipe, "run_process", side_effect=download),
              patch("music_core.service_status", return_value={10020: True, 20020: True}),
              patch("music_matching.Matcher.metadata", return_value=[meta]),
              patch("music_matching.Matcher.lyrics", return_value=[lyric]),
              patch("music_catalog.artwork_png", return_value=None)):
            self.pipe.download([ONE], [])
        self.assertEqual(self.pipe.downloads[0]["status"], "完成", self.pipe.downloads)
        output = Path(self.pipe.results[0].output)
        self.assertTrue(output.is_relative_to(self.settings.output))
        self.assertEqual(music_tags.read_track(output)["title"], "Published")
        self.assertTrue(output.with_suffix(".lrc").exists())
        manifest, = (self.base / "tag-backups").rglob("manifest.json")
        music_tags.TagWriter(self.settings).restore(output, manifest)
        self.assertEqual(output.read_bytes(), original)
        self.assertFalse(output.with_suffix(".lrc").exists())

    def test_end_to_end_post_download_and_verified_skip(self):
        self.settings.transcode_output = str(self.base / "local-only")
        self.settings.auto_tag_after_download = True
        self.settings.auto_organize_after_download = True
        self.settings.auto_embed_lyrics_after_download = True
        run = self.pipe.run_process
        def download(args, **kwargs):
            if args[0] != str(self.settings.downloader):
                return run(args, **kwargs)
            folder = Path(args[args.index("-alac-save-folder")+1])
            shutil.copy2(self.src, folder / self.src.name)
            shutil.copy2(self.src.with_suffix(".lrc"), folder / "Original.lrc")
            self.pipe.log("ALAC 24-bit/96kHz 41%")
            return 0, ""
        meta = dict(ready=True, albumartist="Ensemble", genre="Classical", title="One")
        with patch.object(self.pipe, "run_process", side_effect=download), patch("music_core.service_status", return_value={10020: True, 20020: True}), \
             patch("music_matching.Matcher.metadata", return_value=[meta]), patch("music_catalog.artwork_png", return_value=self.cover.read_bytes()):
            self.pipe.download([ONE], ["flac"])
            report = self.pipe.finish()
        self.assertEqual(report["downloads"][0]["status"], "完成", report)
        output = Path(report["results"][0]["output"])
        self.assertEqual(output.relative_to(self.settings.output).as_posix(), "Ensemble/Record/One.flac")
        track = music_tags.read_track(output)
        self.assertEqual((track["genre"], track["cover"], track["lyrics"]), ("Classical", True, "[00:00.25]line"))
        self.assertTrue(output.with_name(output.name+".amdl.json").is_file())
        self.assertEqual(self.pipe.pcm_hash(output), self.pipe.pcm_hash(self.src))
        with patch("music_core.service_status") as ports:
            second = core.Pipeline(self.settings)
            second.download([ONE], ["flac"])
            self.assertEqual(second.downloads[0]["status"], "已跳过")
            ports.assert_not_called()
            manifest, = (self.base / "tag-backups").rglob("manifest.json")
            music_tags.TagWriter(self.settings).restore(output, manifest)
            receipt = json.loads(output.with_name(output.name + ".amdl.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["sha256"], core.file_hash(output))
            output.write_bytes(b"corrupt")
            self.assertEqual(second.prepare_downloads([ONE]), [core.download_item(ONE)])

    def test_all_duplicates_skip_before_gui_service_launch(self):
        app = self.app()
        app.interactive = True
        Path(self.settings.output).mkdir()
        shutil.copy2(self.src, Path(self.settings.output) / self.src.name)
        app.catalog_by_url[ONE] = core.download_item(dict(url=ONE, artist="Artist", title="One"))
        with patch.object(app, "open_service") as launch, patch("music_core.service_status") as ports:
            app.start_download([ONE])
            self.wait(app, lambda: app.last_report is not None and not app.busy)
            self.assertEqual(app.queue_rows[ONE]["status"], "已跳过")
            launch.assert_not_called()
            ports.assert_not_called()

    def test_mixed_album_events_retry_only_unverified_track(self):
        run = self.pipe.run_process
        def download(args, **kwargs):
            if args[0] != str(self.settings.downloader):
                return run(args, **kwargs)
            folder = Path(args[args.index("-alac-save-folder")+1])
            shutil.copy2(self.src, folder / self.src.name)
            for number, title, kind in ((1, "One", "trackstream"), (1, "One", "track_start"), (1, "One", "track_complete"),
                                        (2, "Two", "track_start"), (2, "Two", "track_error")):
                self.pipe.log("AMDL_PROGRESS::" + json.dumps(dict(type=kind, track_num=number, name=title)))
            return 1, ""
        with patch.object(self.pipe, "run_process", side_effect=download), patch("music_core.service_status", return_value={10020: True, 20020: True}):
            self.pipe.download([ALBUM], [])
        app = self.app()
        for event, row in self.events:
            if event == "queue_item":
                app.update_queue_row(row)
        self.assertEqual(app.queue_rows[ALBUM+"#mw-track-1"]["status"], "完成")
        self.assertTrue(Path(app.queue_rows[ALBUM+"#mw-track-1"]["output"]).is_file())
        with patch.object(app, "start_download") as retry:
            app.retry_failed()
            retry.assert_called_once_with([ALBUM+"#mw-track-2"], retry=True)

    def offline_app(self):
        self.enterContext(patch.object(core, "AMDL_DIR", self.base / "unconfigured-amdl"))
        guards = [self.enterContext(patch(name, side_effect=AssertionError(name))) for name in (
            "music_core.service_status", "music_app.inspect_environment", "service_manager.ports_ready",
            "apple_music_ui.AppleMusicApp.open_service")]
        for guard in guards:
            self.addCleanup(guard.assert_not_called)
        app = self.app()
        app.service_checked({"status": "wsl_missing"})
        return app

    def right_click(self, app, widget, menu, row=None, button=3):
        app.root.update()
        if row is None:
            x = y = 15
        else:
            x, y, width, height = widget.bbox(row)
            x, y = x + width//2, y + height//2
        with patch.object(menu, "tk_popup") as popup:
            widget.event_generate(f"<Button-{button}>", x=x, y=y)
            popup.assert_called_once()
        app.root.update()

    def test_offline_context_menus_library_tags_convert_and_delete(self):
        app = self.offline_app()
        lib, tags = app.library, app.tag_panel
        root = Path(self.settings.output)
        root.mkdir()
        files = [root / f"{i}.m4a" for i in (1, 2)]
        for path in files:
            shutil.copyfile(self.src, path)
        app.show_page("library")
        lib.refresh()
        self.wait(app, lambda: len(lib.tracks) == 2)
        reveals = self.enterContext(patch.object(app, "reveal_in_explorer"))
        self.right_click(app, lib.canvas, lib.album_menu)
        lib.album_menu.invoke("打开专辑所在文件夹")
        reveals.assert_called_once_with(root)
        lib.album_menu.invoke("复制专辑文件夹路径")
        self.assertEqual(app.root.clipboard_get(), str(root))
        lib.album_menu.invoke("在「标签与歌词」中批量编辑整专")
        self.wait(app, lambda: len(tags.rows) == 2 and not tags.busy)
        self.assertEqual(app.current_page, "tags")
        rows = tags.tree.get_children()
        tags.tree.selection_set(rows[0])
        self.right_click(app, tags.tree, tags.track_menu, rows[1], 2)
        self.assertEqual(tags.selected(), [rows[1]])
        tags.track_menu.invoke("打开所在文件夹（定位文件）")
        reveals.assert_called_with(str(files[1]))
        tags.track_menu.invoke("复制所在文件夹路径")
        self.assertEqual(app.root.clipboard_get(), str(root))
        tags.track_menu.invoke("复制完整文件路径")
        self.assertEqual(app.root.clipboard_get(), str(files[1]))
        mode = ["stopped"]
        def mci(command, buffer, *_):
            verb = command.split()[0]
            if verb == "status":
                buffer.value = mode[0]
            else:
                mode[0] = {"open": "stopped", "play": "playing", "pause": "paused", "close": "stopped"}[verb]
            return 0
        lib.player.winmm = Mock()
        lib.player.winmm.mciSendStringW.side_effect = mci
        with patch.object(app, "interactive", True):
            tags.track_menu.invoke("试听此曲目")
            self.wait(app, lambda: lib.player.status() == "playing")
            self.assertEqual(lib.now["path"], str(files[1]))
        with patch("music_tags_ui.Matcher.match", return_value={}) as match:
            tags.track_menu.invoke("自动匹配所选标签与歌词")
            self.wait(app, lambda: not tags.busy)
            self.assertEqual(match.call_args.args[0]["path"], str(files[1]))
        app.studio_mode.set("cue")
        tags.track_menu.invoke("发送到「本地转码」")
        self.assertEqual((app.current_page, app.studio_mode.get(), app.source_mode.get(), app.file_selection),
                         ("convert", "batch", "files", files[1:]))
        app.show_page("tags")
        tags.track_menu.invoke("从当前列表移除（不删文件）")
        self.assertTrue(files[1].exists())
        self.assertEqual(len(tags.rows), 1)
        app.show_page("library")
        lib.album_menu.invoke("发送到「本地转码」")
        self.assertCountEqual(app.file_selection, files)
        app.show_page("library")
        lib.view.set("曲目列表")
        lib.render()
        lib.tree.selection_set("0")
        self.right_click(app, lib.tree, lib.track_menu, "1")
        lib.track_menu.invoke("播放 / 暂停试听")
        self.assertEqual(lib.player.status(), "paused")
        lib.track_menu.invoke("播放 / 暂停试听")
        self.assertEqual(lib.player.status(), "playing")
        lib.track_menu.invoke("复制歌名与艺人")
        self.assertEqual(app.root.clipboard_get(), "One - Artist")
        lib.track_menu.invoke("复制所在文件夹路径")
        self.assertEqual(app.root.clipboard_get(), str(root))
        lib.track_menu.invoke("复制完整文件路径")
        self.assertEqual(app.root.clipboard_get(), str(files[1]))
        lib.track_menu.invoke("在「标签与歌词」中编辑")
        self.wait(app, lambda: not tags.busy)
        self.assertEqual(tags.selected_paths(), [str(files[1])])
        app.show_page("library")
        lib.tree.selection_set(("0", "1"))
        self.right_click(app, lib.tree, lib.track_menu, "0")
        lib.track_menu.invoke("发送到「本地转码」")
        self.assertEqual(app.file_selection, files)
        app.show_page("library")
        lib.tree.selection_set("0")
        self.right_click(app, lib.tree, lib.track_menu, "1")
        with patch("music_library_ui.messagebox.askyesno", return_value=False) as confirm:
            lib.track_menu.invoke("删除本地文件…")
            confirm.assert_called_once()
            self.assertTrue(files[1].is_file())
        with patch("music_library_ui.messagebox.askyesno", return_value=True), patch.object(lib.player, "stop", wraps=lib.player.stop) as stop:
            lib.track_menu.invoke("删除本地文件…")
            stop.assert_called_once()
        self.wait(app, lambda: len(lib.tracks) == 1)
        self.assertTrue(files[0].is_file())
        self.assertFalse(files[1].exists())

    def test_context_targets_catalog_and_queue_row(self):
        app = self.offline_app()
        song = {"kind": "song", "trackName": "Two", "trackId": 42, "collectionId": 123}
        album = {"wrapperType": "collection", "collectionId": 123, "collectionName": "Record"}
        app.render_catalog(dict(items=[album, song], mode="search", country="us", url=""))
        rows = app.catalog_tree.get_children()
        self.right_click(app, app.catalog_tree, app.catalog_menu, rows[1])
        app.catalog_menu.invoke("复制 Apple Music 链接")
        self.assertEqual(app.root.clipboard_get(), TWO)
        with patch("webbrowser.open") as browser, patch.object(app, "queue_links") as queue_links:
            app.catalog_menu.invoke("查看曲目 / 在 Apple Music 中打开")
            browser.assert_called_once_with(TWO)
            app.catalog_menu.invoke("下载选中曲目 / 专辑")
            queue_links.assert_called_once_with([TWO])
        self.right_click(app, app.catalog_tree, app.catalog_menu, rows[0])
        with patch.object(app, "search_catalog") as search:
            app.catalog_menu.invoke("查看曲目 / 在 Apple Music 中打开")
            self.assertEqual(app.query.get(), ALBUM)
            search.assert_called_once()
        app.show_page("queue")
        for url, status in ((ONE, "完成"), (TWO, "失败")):
            app.update_queue_row(dict(url=url, status=status, output=str(self.src)))
        with patch.object(app, "open_output") as folder, patch.object(app, "reveal_in_explorer") as reveal, \
             patch.object(app, "start_download") as retry:
            app.reveal_queue_selection()
            folder.assert_called_once()
            self.right_click(app, app.queue_tree, app.queue_menu, ONE)
            app.queue_menu.invoke("打开所在文件夹（定位文件）")
            reveal.assert_called_once_with(str(self.src))
            self.assertEqual(app.queue_menu.entrycget(1, "state"), "disabled")
            self.right_click(app, app.queue_tree, app.queue_menu, TWO)
            app.queue_menu.invoke("仅重试此失败项")
            retry.assert_called_once_with([TWO], retry=True)
            app.queue_menu.invoke("复制任务链接")
            self.assertEqual(app.root.clipboard_get(), TWO)

    def test_archived_album_and_results_paths_offline(self):
        app = self.offline_app()
        app.show_page("queue")
        app.update_queue_row(dict(url=ALBUM, status="已跳过", source="album-A", output=str(self.base / "gone")))
        app.queue_tree.selection_set(ALBUM)
        def result(source, path):
            key = app.tree.insert("", "end", values=(path.name, "FLAC", "完成", "已归档"))
            app.row_results[key] = dict(source=source, output=str(path), status="完成")
            return key
        other = result("album-B", self.cover)
        result("album-A", self.base / "gone.flac")
        selected = result("album-A", self.src)
        with patch.object(app, "reveal_in_explorer") as reveal, patch.object(app, "open_output") as fallback:
            app.queue_tabs.select(0)
            app.queue_menu.invoke("打开所在文件夹（定位文件）")
            reveal.assert_called_once_with(str(self.src))
            app.queue_menu.invoke("复制完整文件路径")
            self.assertEqual(app.root.clipboard_get(), str(self.src))
            app.queue_rows[ALBUM]["archived_files"] = [str(self.base / "moved.flac")]
            app.queue_menu.invoke("复制所在文件夹路径")
            self.assertEqual(app.root.clipboard_get(), str(self.base))
            app.queue_tabs.select(1)
            app.tree.selection_set((other, selected))
            app.tree.focus(selected)
            app.result_menu.invoke("复制完整文件路径")
            self.assertEqual(app.root.clipboard_get().splitlines(), [str(self.src), str(self.cover)])
            app.result_menu.invoke("复制所在文件夹路径")
            self.assertEqual(app.root.clipboard_get(), str(self.base))
            app.result_menu.invoke("打开所在文件夹（定位文件）")
            reveal.assert_called_with(str(self.src))
            fallback.assert_not_called()
            app.queue_tabs.select(0)
            del app.queue_rows[ALBUM]["archived_files"]
            del app.queue_rows[ALBUM]["source"]
            app.reveal_queue_selection()
            reveal.assert_called_with(str(self.cover))
            app.row_results.clear()
            app.reveal_queue_selection()
            fallback.assert_called_once()

    def test_offline_settings_cleanup_preview_cancel_apply_and_refresh(self):
        app = self.offline_app()
        folder = Path(self.settings.output) / "ALAC/20261201-175301-abc/001"
        folder.mkdir(parents=True)
        track = folder / "test.m4a"
        shutil.copyfile(self.src, track)
        app.show_page("settings")
        app.layout_box.current(1)
        app.layout_box.event_generate("<<ComboboxSelected>>")
        self.assertEqual(core.Settings.load().folder_layout, "flat_album")
        with patch("apple_music_ui.messagebox.askyesno", return_value=False) as ask:
            app.flatten_legacy()
            self.wait(app, lambda: ask.called)
            self.assertIn("预计移动 1 首", ask.call_args.args[1])
            self.assertTrue(track.exists())
        with patch("apple_music_ui.messagebox.askyesno", return_value=True), patch("apple_music_ui.messagebox.showinfo") as done:
            app.flatten_legacy()
            self.wait(app, lambda: done.called and len(app.library.tracks) == 1)
        target = Path(self.settings.output) / "Artist - Record/test.m4a"
        self.assertEqual(Path(app.library.tracks[0]["path"]), target)
        self.assertFalse(folder.exists())

    def test_gui_launches_hidden_helper_with_duplex_pipes(self):
        app = self.app()
        app.interactive = True
        app.service_action = "open"
        proc = Mock()
        with patch("music_app.subprocess.Popen", return_value=proc) as launch, patch.object(app, "read_service_output") as stream:
            app.service_checked({"status": "distro_ready"})
            args, options = launch.call_args
            self.assertIn("--embedded", args[0])
            self.assertEqual(options["creationflags"], subprocess.CREATE_NO_WINDOW)
            self.assertEqual((options["stdin"], options["stdout"], options["stderr"]),
                             (subprocess.PIPE, subprocess.PIPE, subprocess.STDOUT))
            stream.assert_called_once_with(proc)

    def test_update_worker_leaves_ui_responsive_and_opens_release_only_on_click(self):
        app = self.app()
        app.interactive = True
        started, release = threading.Event(), threading.Event()
        page = app_updater.RELEASES + "/tag/v0.3.0"
        def fetch():
            started.set()
            release.wait(5)
            return dict(status="update_available", latest="v0.3.0", url=page)
        with patch("app_updater.check_latest_release", side_effect=fetch), patch("webbrowser.open") as browser, \
             patch("music_app.inspect_environment") as service_check, patch.object(app, "open_service") as launch:
            app.check_updates()
            self.assertTrue(started.wait(1))
            self.assertTrue(app.updating)
            heartbeat = []
            app.root.after_idle(lambda: heartbeat.append(True))
            app.root.update()
            self.assertTrue(heartbeat)
            release.set()
            self.wait(app, lambda: not app.updating)
            self.assertTrue(app.update_badge.winfo_manager())
            browser.assert_not_called()
            app.release_button.invoke()
            browser.assert_called_once_with(page)
            launch.assert_not_called()
            service_check.assert_not_called()
