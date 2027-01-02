"""Service lifecycle regressions and an opt-in, read-only WSL transport probe."""
import contextlib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import service_manager as sm


class OtpPromptTests(unittest.TestCase):
    def test_diagnostics_and_status_messages_are_not_prompts(self):
        for line in (
            "[MediaPlatform] HTTPRequest::_uncachedStartRequestWithTimeout() OUT url: "
            "https://auth.itunes.apple.com/auth/v1/otp/1.5/verify",
            "URLRequest: finished request ... /otp/1.5/verify",
            "正在启动服务。验证码可在工作台中输入。", "OTP verified", "2FA enabled",
            "Verification code accepted", "Verification code: accepted", "已发送验证码",
            "无需输入验证码", "Enter security settings",
            *(f"{prefix} Enter 2FA code: " for prefix in (
                "http://localhost", "https://localhost", "[MediaPlatform]", "[SVStoreServices]",
                "HTTPRequest", "URLRequest", "[+]", "[*]", "正在启动服务")),
        ):
            with self.subTest(line=line):
                self.assertFalse(sm.is_otp_prompt(line))

    def test_non_auth_codes(self):
        for kind in ("postal", "zip", "area", "promo", "discount", "coupon", "country", "error",
                     "status", "exit", "return", "http", "source", "currency", "language", "invite", "referral"):
            for line in (f"{kind} code", f"Please enter your {kind} code: "):
                with self.subTest(line=line):
                    self.assertFalse(sm.is_otp_prompt(line))
        for count in (3, 11):
            self.assertFalse(sm.is_otp_prompt(f"Please enter the {count}-digit code:"))

    def test_interactive_requests(self):
        for line in ("Enter 2FA code: ", "Verification code: ", "请输入 Apple 验证码：",
                     "Enter the verification code", "Enter the verification code:",
                     "Please enter your verification code:", "Please enter your access code:",
                     *(f"Enter the {count}-digit code:" for count in range(4, 11)),
                     "Enter your OTP", "Two-factor authentication code>", "Security code：",
                     "One-time password:", "Please enter the code sent to your phone", "验证码：",
                     "Enter your 2FA code sent to your phone:", "\x1b[1mVerification code:\x1b[0m "):
            with self.subTest(line=line):
                self.assertTrue(sm.is_otp_prompt(line))


class HostTransportTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt" and
                         (Path(os.environ.get("SystemRoot", "")) / "System32/wsl.exe").is_file(),
                         "requires Windows WSL")
    def test_wsl_exec_argument_and_session_fidelity(self):
        distro = os.environ.get("MW_TEST_WSL_DISTRO")
        if not distro or distro.casefold() == "u22-amdl":
            self.skipTest("select an authorized test distro with MW_TEST_WSL_DISTRO")
        credential = "fixture@example.invalid:space $1 & | " + """'"\\尾:%!"""
        with patch.dict(os.environ, MUSIC_WORKBENCH_SESSION="fixture-session"):
            env = sm.session_environment()
        result = sm.call(["wsl.exe", "-d", distro, "-e", "/bin/sh", "-c",
                          'printf "%s\\n%s" "$1" "$MUSIC_WORKBENCH_SESSION"', "probe", credential],
                         capture_output=True, stdin=subprocess.DEVNULL, timeout=30, env=env)
        self.assertEqual(result.returncode, 0, sm.decode(result.stderr))
        self.assertEqual(result.stdout, (credential + "\nfixture-session").encode())


def result(code=0, stdout="", stderr="", encoding="utf-8"):
    return subprocess.CompletedProcess([], code, stdout.encode(encoding), stderr.encode(encoding))


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name == "nt":
            import windows_drop  # Load real ctypes WINFUNCTYPE bindings before setUp patches ctypes.windll.

    def setUp(self):
        self.enterContext(patch.object(sm, "has_account_session", return_value=False))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, MUSIC_WORKBENCH_CRED_DIR=self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.object(sm, "ROOT", self.root))
        self.call = self.enterContext(patch.object(sm, "call", side_effect=AssertionError("unexpected command")))
        self.ports = self.enterContext(patch.object(sm, "ports_ready", return_value=[]))
        self.windows = self.enterContext(patch.object(sm.ctypes, "windll", create=True))
        self.enterContext(patch("builtins.input", side_effect=AssertionError("unexpected console prompt")))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.install = self.root / "service-runtime/distro"
        self.state = dict(id="a"*32, name=sm.PREFIX + "a"*12, install_dir=str(self.install))
        if os.name != "nt":
            self.enterContext(patch.dict(sys.modules, msvcrt=Mock()))

    def image(self):
        folder = self.root / "service"
        folder.mkdir()
        data = gzip.compress(b"offline tar fixture")
        (folder / "clean-rootfs.tar.gz").write_bytes(data)
        (folder / "rootfs-manifest.json").write_text(json.dumps(
            {"sha256": hashlib.sha256(data).hexdigest()}), encoding="utf-8")

    def test_roots(self):
        with patch.dict(os.environ, clear=False):
            os.environ.pop("MUSIC_WORKBENCH_ROOT", None)
            with patch.object(sys, "frozen", False, create=True):
                for folder, expected in (("src", self.root / "src"), ("source", self.root)):
                    with patch.object(sm, "__file__", str(self.root / folder / "service_manager.py")):
                        self.assertEqual(sm.resolve_root(), expected)
            with patch.object(sys, "frozen", True, create=True):
                for exe in ("service-tools/ServiceManager.exe", "MusicWorkbench.exe"):
                    with patch.object(sys, "executable", str(self.root / exe)):
                        self.assertEqual(sm.resolve_root(), self.root)
                        with patch.dict(os.environ, MUSIC_WORKBENCH_ROOT=str(self.install)):
                            self.assertEqual(sm.resolve_root(), self.install)

    def test_no_distributions(self):
        for message in ("No installed distributions", "没有已安装的分发版", "WSL_E_DEFAULT_DISTRO_NOT_FOUND"):
            for encoding in ("utf-16", "utf-16-le", "utf-8"):
                with self.subTest(message=message, encoding=encoding):
                    self.call.side_effect = [result(1, stderr=message, encoding=encoding)]
                    self.assertEqual(sm.inspect_environment(self.root)["status"], "wsl_ready")
        self.call.side_effect = [result(1), result(stdout="Default Version: 2")]
        self.assertEqual(sm.list_distributions(), (0, []))

    def test_missing_feature_and_timeout(self):
        for responses, status in (([FileNotFoundError()], "wsl_missing"),
                                  ([result(1), result(0, stderr="WSL1 is not supported")], "wsl_missing"),
                                  ([result(1, stderr="0x8007019e")], "wsl_missing"),
                                  ([subprocess.TimeoutExpired("wsl", 6)], "state_error")):
            self.call.side_effect = responses
            self.assertEqual(sm.inspect_environment()["status"], status)

    def test_wsl_denial_never_offers_feature_installation(self):
        for responses in (
            [result(4294967295, stdout="拒绝访问。\r\n错误代码： Wsl/E_ACCESSDENIED", encoding="utf-16-le")],
            [result(1), result(1, stderr="Wsl/Service/STATUS_ACCESS_DENIED")],
            [result(1, stderr="0x80070005")],
        ):
            with self.subTest(responses=responses), patch.object(sm, "request_feature_setup") as enable:
                self.call.side_effect = responses
                info = sm.inspect_environment()
                self.assertEqual(info["status"], "state_error")
                self.assertIn("拒绝", info["detail"])
                self.call.side_effect = responses
                with self.assertRaises(PermissionError):
                    sm.setup()
                enable.assert_not_called()
                self.assertIsNone(sm.read_state())

    def test_unexpected_probe_failure_is_not_a_missing_component(self):
        self.call.side_effect = [result(1, stderr="unknown"), result(1)]
        self.assertEqual(sm.inspect_environment()["status"], "state_error")

    def test_registered_state_and_foreign_distributions(self):
        sm.write_state(self.state)
        names = self.state["name"].upper() + "\r\nUbuntu\r\n"
        self.call.side_effect = [result(stdout=names, encoding="utf-16-le")] * 2
        self.assertEqual(sm.inspect_environment()["status"], "distro_ready")
        self.assertTrue(sm.setup())
        self.assertTrue(all(c.args[0] == ["wsl.exe", "--list", "--quiet"] for c in self.call.call_args_list))

    def test_invalid_state_never_calls_wsl(self):
        for update in ({"name": "Ubuntu"}, {"id": "../bad"}, {"install_dir": str(self.root)}):
            sm.write_state(dict(self.state, **update))
            self.assertEqual(sm.inspect_environment()["status"], "state_error")
            with self.assertRaises(ValueError):
                sm.setup()
        self.call.assert_not_called()

    def test_ports_take_precedence(self):
        for ports, status in (([10020], "port_conflict"), ([20020], "port_conflict"),
                              ([10020, 20020], "running")):
            self.ports.return_value = ports
            self.assertEqual(sm.inspect_environment()["status"], status)
            if len(ports) == 1:
                with self.assertRaises(RuntimeError):
                    sm.start()
            else:
                sm.start()
        self.call.assert_not_called()

    def test_failed_import_cleanup_then_retry(self):
        self.image()
        def import_result(args, **kwargs):
            if args[1] == "--list":
                return result(1, stderr="WSL_E_DEFAULT_DISTRO_NOT_FOUND")
            if args[1] == "--import":
                self.assertEqual(args[3], self.install)
                self.assertEqual(args[4].read_bytes(), b"offline tar fixture")
                self.assertEqual(args[-2:], ["--version", "1"])
                return result(1 if fail else 0)
            self.assertEqual(args[1:3], ["-d", sm.read_state()["name"]])
            self.assertEqual(args[3:8], ["-u", "root", "-e", "/bin/sh", "-c"])
            return result()
        self.call.side_effect = import_result
        fail = True
        with self.assertRaises(RuntimeError):
            sm.setup()
        self.assertFalse(self.install.exists())
        self.assertFalse(list(self.install.parent.glob("*.tar")))
        state = sm.read_state()
        fail = False
        self.assertTrue(sm.setup())
        self.assertEqual(sm.read_state(), state)

    def test_preserve_existing_directory_and_partial_import(self):
        self.image()
        self.install.mkdir(parents=True)
        self.call.side_effect = [result(), result(1)]
        with self.assertRaises(RuntimeError):
            sm.setup()
        self.assertTrue(self.install.exists())
        self.install.rmdir()
        def failure(args, **kwargs):
            if args[1] == "--list":
                return result()
            (self.install / "data").write_bytes(b"keep")
            return result(1)
        self.call.side_effect = failure
        with self.assertRaises(RuntimeError):
            sm.setup()
        self.call.side_effect = [result(), result()]
        self.assertEqual(sm.inspect_environment()["status"], "state_error")
        with self.assertRaises(RuntimeError):
            sm.setup()
        self.assertEqual((self.install / "data").read_bytes(), b"keep")

    def test_checksum_and_name_collision(self):
        self.image()
        (self.root / "service/clean-rootfs.tar.gz").write_bytes(b"corrupt")
        self.call.side_effect = [result(), result(stdout=self.state["name"])]
        with self.assertRaisesRegex(RuntimeError, "校验"):
            sm.setup()
        with patch.object(sm.uuid, "uuid4", return_value=SimpleNamespace(hex=self.state["id"])):
            with self.assertRaisesRegex(RuntimeError, "名称"):
                sm.setup()
        self.assertIsNone(sm.read_state())

    def test_windows_feature_commands(self):
        dism = ["dism.exe", "/online", "/enable-feature",
                "/featurename:Microsoft-Windows-Subsystem-Linux", "/all", "/norestart"]
        modern = ["wsl.exe", "--install", "--no-distribution", "--enable-wsl1"]
        flags = result(stdout="--no-distribution --enable-wsl1")
        for build, responses, command, expected in (
            (19045, [result(3010)], dism, 3010),
            (22631, [result(stdout="old help"), result()], dism, 0),
            (22631, [flags, result(1), result(1, stderr="WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED"),
                     result(stdout="System is rebooted")], modern, 3010),
            (22631, [flags, result(), result()], dism, 0),
        ):
            with patch.object(sys, "getwindowsversion", create=True, return_value=SimpleNamespace(build=build)):
                self.call.side_effect = responses
                self.assertEqual(sm.enable_feature(), expected)
                self.assertEqual(self.call.call_args.args[0], command)

    def test_gui_reboot_and_no_reboot(self):
        self.windows.shell32.IsUserAnAdmin.return_value = False
        for code in (3010, 0, 1):
            with patch.object(sm, "elevated_feature", return_value=code), patch.object(sm, "setup") as setup:
                if code == 1:
                    with self.assertRaises(RuntimeError):
                        sm.enable_wsl(True)
                    setup.assert_not_called()
                    continue
                sm.enable_wsl(True)
                message = self.windows.user32.MessageBoxW.call_args.args[1]
                if code:
                    setup.assert_not_called()
                    for step in ("保存工作", "手动重启 Windows", "重新打开 Music 工作台", "打开解密服务", "离线镜像", "Apple Music"):
                        self.assertIn(step, message)
                else:
                    setup.assert_called_once_with(True, allow_enable=False)
                    self.assertIn("登录", message)

    def test_gui_consent(self):
        for answer in (6, 7):
            self.windows.user32.MessageBoxW.return_value = answer
            with patch.object(sm, "enable_wsl") as enable:
                sm.request_feature_setup(True)
                self.assertEqual(enable.called, answer == 6)

    def test_sidebar_and_download_actions(self):
        import music_app
        self.enterContext(patch.object(music_app.messagebox, "showerror", side_effect=AssertionError))
        app = Mock(busy=False, tagging_busy=False)
        app.service_process = None
        with patch.object(music_app.subprocess, "Popen") as launch, \
             patch.object(music_app.sys, "frozen", False, create=True), \
             patch.object(music_app.messagebox, "askyesno", return_value=True) as consent, \
             patch.object(music_app.subprocess, "CREATE_NEW_CONSOLE", 16, create=True):
            for action in ("open", "download"):
                for status in ("wsl_missing", "wsl_ready", "distro_ready"):
                    app.service_action = action
                    app.service_process = None
                    music_app.MusicApp.service_checked(app, {"status": status})
                    expected = "--enable-wsl" if status == "wsl_missing" else "--start"
                    arguments = launch.call_args.args[0]
                    if expected == "--start":
                        self.assertEqual(arguments[-1], expected)
                        self.assertNotIn("--gui", arguments)
                    else:
                        self.assertEqual(arguments[-2:], [expected, "--gui"])
            self.assertEqual(consent.call_count, 4)
            self.assertEqual(app.download_ready.call_count, 2)
            app.download_ready.assert_called_with(wait=True)
            app.download_ready.reset_mock()
            app.service_action = "download"
            music_app.MusicApp.service_checked(app, {"status": "running"})
            app.download_ready.assert_called_once()
            consent.return_value = False
            app.service_action = "open"
            app.service_process = None
            music_app.MusicApp.service_checked(app, {"status": "wsl_missing"})
            self.assertEqual(launch.call_count, 6)

    def test_chroot_arguments_session_and_exit_status(self):
        root = os.environ.get("SystemRoot", "C:/Windows")
        env = dict(SystemRoot=root, MUSIC_WORKBENCH_SESSION="fixture",
                   WSLENV="KEEP/p::MUSIC_WORKBENCH_SESSION/w:OTHER/u:")
        password = "synthetic $2 & |"

        def launch(args, *, env):
            self.assertEqual(args[:-3], [str(Path(root) / "System32/wsl.exe"), "-d", self.state["name"],
                                         "-u", "root", "--cd", "/root", "-e", "/bin/sh", "-c"])
            script = args[-3]
            self.assertEqual(args[-2:], ["workbench", "fixture:" + password])
            self.assertNotIn(password, script)
            self.assertIn('cd /root/rootfs', script)
            self.assertIn('mountpoint -q proc || mount -t proc proc proc', script)
            self.assertIn('ensure_device urandom 9', script)
            self.assertIn('ensure_device null 3', script)
            self.assertIn('[ -c "$path" ]', script)
            self.assertIn('head -c 1 dev/urandom', script)
            self.assertTrue(script.endswith('exec chroot /root/rootfs /system/bin/main -H 127.0.0.1 -L "$1"'))
            self.assertEqual(env["WSLENV"], "KEEP/p:OTHER/u:MUSIC_WORKBENCH_SESSION/u")
            self.assertEqual(env["MUSIC_WORKBENCH_SESSION"], "fixture")
            return Mock(wait=Mock(return_value=17))

        with patch.dict(os.environ, env), patch.object(sm, "setup", return_value=True), \
             patch.object(sm, "read_state", return_value=self.state), patch("builtins.input", return_value="fixture"), \
             patch.object(sm.getpass, "getpass", return_value=password), patch.object(sm.subprocess, "Popen", launch):
            for ready in ([], [10020], [10020, 20020]):
                self.ports.side_effect = [[], ready]
                if len(ready) == 2:
                    sm.start()
                else:
                    with self.assertRaisesRegex(RuntimeError, "退出码 17"):
                        sm.start()

    def test_start_failure_pauses_even_with_gui_flag(self):
        for flags in (["--start"], ["--start", "--gui"]):
            with patch.object(sys, "argv", ["service", *flags]), patch.object(sys, "stdin", io.StringIO()), \
                 patch.object(sm, "start", side_effect=RuntimeError("fixture")), patch("builtins.input") as pause:
                self.assertEqual(sm.main(), 1)
                pause.assert_called_once_with("\n按 Enter 关闭此窗口…")

    def test_elevation_waits_for_feature_only(self):
        self.call.side_effect = [result(3010)]
        self.assertEqual(sm.elevated_feature(True), 3010)
        args = self.call.call_args.args[0]
        self.assertIn("-Verb RunAs -Wait -PassThru", args[-1])
        env = self.call.call_args.kwargs["env"]
        self.assertEqual(env["MW_FEATURE_EXE"], sys.executable)
        self.assertIn("--enable-wsl --feature-only --gui", env["MW_FEATURE_ARGS"])

    def test_read_only_json_modes(self):
        self.call.side_effect = [result()]
        for flag in ("--plan", "--status"):
            with patch.object(sys, "argv", ["service", flag, "--gui"]), contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(sm.main(), 0)
                data = json.loads(out.getvalue())
                if flag == "--plan":
                    self.assertNotIn("u22-amdl", out.getvalue())
                    self.call.assert_not_called()
                else:
                    self.assertEqual(data["status"], "wsl_ready")
        self.assertFalse(any(self.root.iterdir()))
        self.windows.user32.MessageBoxW.assert_not_called()

    def test_settings_defaults_legacy_and_boolean_roundtrip(self):
        import music_core as core
        target = self.root / "settings.json"
        with patch.object(core, "CONFIG", target):
            for old in (None, {"workers": 7}):
                if old is not None:
                    target.write_text(json.dumps(old))
                settings = core.Settings.load()
                for key in core.SERVICE_OPTIONS:
                    self.assertIs(getattr(settings, key), key == "remember_service_credentials")
            for value, expected in (("false", False), ("true", True), (0, False), (1, True)):
                target.write_text(json.dumps(dict.fromkeys(core.SERVICE_OPTIONS, value)))
                core.Settings.load().save()
                data = json.loads(target.read_text(encoding="utf-8"))
                for key in core.SERVICE_OPTIONS:
                    self.assertIs(data[key], expected)

    def test_wait_for_both_ports_cancel_and_timeout(self):
        import music_core as core
        pipe = Mock()
        pipe.stop.is_set.return_value = False
        partial = {10020: True, 20020: False}
        with patch.object(core, "service_status", side_effect=[partial, dict.fromkeys(partial, True)]):
            self.assertTrue(core.Pipeline.wait_for_service(pipe))
            pipe.stop.wait.assert_called_once()
            self.assertEqual(pipe.emit.call_args_list, [call("stage", "download"),
                call("phase", "已自动打开解密服务，正在等待登录及 10020/20020 端口就绪…")])
        with patch.object(core, "service_status", return_value=partial):
            pipe.stop.wait.reset_mock()
            with self.assertRaisesRegex(RuntimeError, "解密服务窗口已退出"):
                core.Pipeline.wait_for_service(pipe, service_alive=lambda: False)
            pipe.stop.wait.assert_not_called()
            with self.assertRaisesRegex(TimeoutError, "10020/20020"):
                core.Pipeline.wait_for_service(pipe, timeout=0)
            pipe.stop.wait.side_effect = lambda _: setattr(pipe.stop.is_set, "return_value", True)
            self.assertFalse(core.Pipeline.wait_for_service(pipe))

    def test_startup_only_opens_for_interactive_missing_ports(self):
        import music_app
        settings = music_app.Settings(auto_open_service_on_startup=True)
        with patch.object(music_app.Settings, "load", return_value=settings), \
             patch.object(music_app.tk, "StringVar"), patch.object(music_app.tk, "BooleanVar"), \
             patch.object(music_app.MusicApp, "_style"), patch.object(music_app.MusicApp, "_build"):
            for interactive, ready in ((False, False), (True, True), (True, False)):
                with self.subTest(interactive=interactive, ready=ready):
                    app = music_app.MusicApp(Mock(), interactive=interactive)
                    app.open_service = Mock()
                    app.service_button = Mock()
                    app.service_checked({"status": "running" if ready else "wsl_ready"})
                    self.assertEqual(app.open_service.called, interactive and not ready)

    def test_gui_smoke_suppresses_startup_open(self):
        import sys
        import tkinter
        import apple_music_ui
        import portable_entry as entry
        from app_updater import APP_VERSION
        with tempfile.TemporaryDirectory() as folder:
            report = str(Path(folder) / "gui.json")
            with patch.object(sys, "argv", ["app", "--gui-smoke", report]), patch.object(tkinter, "Tk") as tk, \
                 patch.object(apple_music_ui, "AppleMusicApp") as app:
                tk.return_value.title.return_value = "Music"
                app.return_value.show_changelog.return_value.cget.return_value = "disabled"
                app.return_value.show_changelog.return_value.get.return_value = f"v{APP_VERSION}\nWindows 安装版和便携版"
                tk.return_value.winfo_id.return_value = 0  # Mock Tk has no native window.
                self.windows.user32.GetWindowDpiAwarenessContext.return_value = -4
                self.windows.user32.GetDpiForWindow.return_value = 96
                entry.main()
                app.assert_called_once_with(tk.return_value, interactive=False)

    def test_stop_cli_checks_registration_and_never_shuts_down_wsl(self):
        with patch.object(sys, "argv", ["service", "--stop"]):
            self.assertEqual(sm.main(), 0)
            self.call.assert_not_called()
            sm.write_state(dict(self.state, name="Ubuntu"))
            self.assertEqual(sm.main(), 1)
            self.call.assert_not_called()
            sm.write_state(self.state)
            self.call.side_effect = [result(stdout=self.state["name"]), result()]
            with patch.object(sm, "registered_here", return_value=True):
                self.assertEqual(sm.main(), 0)
            self.assertEqual([entry.args[0] for entry in self.call.call_args_list],
                             [["wsl.exe", "--list", "--quiet"], ["wsl.exe", "--terminate", self.state["name"]]])
            self.call.side_effect = [result(stdout=self.state["name"])]
            with patch.object(sm, "registered_here", return_value=False):
                self.assertEqual(sm.main(), 1)
            self.assertEqual(self.call.call_count, 3)

    def test_auto_close_requires_current_wrapper_session(self):
        import music_app
        self.enterContext(patch.object(music_app, "ROOT", self.root))
        app = Mock(service_started_by_app=False)
        pipe = Mock()
        with patch.object(sm, "stop") as stop:
            music_app.MusicApp.close_download_service(app, pipe)
            stop.assert_not_called()
            app.service_process.terminate.assert_not_called()
            pipe.log.assert_called_with("解密服务为外部已有实例，保留运行未自动关闭")
        sm.write_state(self.state)
        name = self.state["name"]
        app.service_session = "a" * 32
        for matched in (False, True):
            app.service_started_by_app = True
            app.service_session = "a" * 32
            app.service_process = Mock()
            process = app.service_process
            process.poll.return_value = None
            self.call.reset_mock()
            self.call.side_effect = [result(stdout=name), result(stdout=name), result(0 if matched else 1), result()]
            with patch.object(sm, "registered_here", return_value=True):
                music_app.MusicApp.close_download_service(app, pipe)
            process.terminate.assert_called_once()
            self.assertFalse(app.service_started_by_app)
            self.assertEqual(self.call.call_args_list[-1].args[0][1] == "--terminate", matched)
            self.assertTrue(all("--shutdown" not in c.args[0] for c in self.call.call_args_list))
            self.assertEqual(self.call.call_args_list[2].args[0][5:8], ["-e", "/bin/sh", "-c"])
            check, label, session = self.call.call_args_list[2].args[0][8:]
            self.assertIn('/root/wrapper|/root/rootfs/system/bin/main|/system/bin/main)', check)
            self.assertIn('grep -Fxq "MUSIC_WORKBENCH_SESSION=$1" || exit 1', check)
            self.assertEqual((label, session), ("workbench", "a" * 32))

    def test_pre_download_waits_only_after_service_launch(self):
        import music_app
        app = Mock(busy=False, tagging_busy=False, service_process=None)
        app.service_vars = {"auto_open_service_before_download": Mock()}
        app.service_vars["auto_open_service_before_download"].get.return_value = True
        music_app.MusicApp.start_download(app)
        app.open_service.assert_called_once_with("auto_download")
        app.service_action = "auto_download"
        with patch.object(music_app.subprocess, "Popen"), patch.object(music_app.subprocess, "CREATE_NEW_CONSOLE", 16, create=True), \
             patch.object(music_app.messagebox, "askyesno", return_value=True):
            music_app.MusicApp.service_checked(app, {"status": "wsl_missing"})
            app.download_ready.assert_not_called()
            self.assertFalse(app.service_started_by_app)
            app.service_process = None
            app.service_action = "auto_download"
            music_app.MusicApp.service_checked(app, {"status": "wsl_ready"})
            app.download_ready.assert_called_once_with(wait=True)
        app.links.get.return_value = "https://music.apple.com/us/album/example/123"
        music_app.MusicApp.download_ready(app, wait=True)
        work = app.start.call_args.args[1]
        pipe = Mock()
        pipe.wait_for_service.return_value = False
        work(pipe)
        pipe.download.assert_not_called()
        alive = pipe.wait_for_service.call_args.kwargs["service_alive"]
        app.service_process.poll.return_value = 1
        self.assertFalse(alive())
        app.service_process.poll.return_value = None
        self.assertTrue(alive())
        pipe.wait_for_service.return_value = True
        work(pipe)
        pipe.download.assert_called_once()


@unittest.skipUnless(os.name == "nt", "requires Windows DPAPI")
class LoginTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sm, "has_account_session", return_value=False))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, MUSIC_WORKBENCH_CRED_DIR=self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(patch.object(sm, "ROOT", self.root))
        self.enterContext(patch.object(sm, "setup", return_value=True))
        self.enterContext(patch.object(sm, "read_state", return_value={"name": "fixture"}))
        self.prompt = self.enterContext(patch.object(sm, "_prompt_credentials", return_value=("new", "new-password")))
        self.process = Mock()
        self.process.poll.return_value = 1
        self.process.wait.return_value = 1
        self.launch = self.enterContext(patch.object(sm.subprocess, "Popen", return_value=self.process))
        self.ports = self.enterContext(patch.object(sm, "ports_ready", return_value=[]))
        self.login = ("previous", "saved-password")
        sm.credentials_store.save_credentials(self.root, *self.login)

    def test_saved_login(self):
        def launch(args, **kwargs):
            self.assertEqual(args[-1], ":".join(self.login))
            return self.process
        self.launch.side_effect = launch
        self.process.wait.return_value = 0
        self.ports.side_effect = [[], [10020, 20020]]
        sm.start()
        self.prompt.assert_not_called()
        self.assertEqual(self.launch.call_args.args[0][-1], "[not retained]")

    def test_relogin_saves_only_after_both_ports(self):
        both = threading.Event()
        def ports():
            if self.ports.call_count <= 2:
                return [] if self.ports.call_count == 1 else [10020]
            both.set()
            return [10020, 20020]
        self.ports.side_effect = ports
        self.process.poll.return_value = None
        def wait():
            self.assertTrue(both.wait(3))
            return 0
        self.process.wait.side_effect = wait
        original = sm.credentials_store.save_credentials

        def persist(root, user, password):
            self.assertTrue(both.is_set())
            return original(root, user, password)

        with patch.object(sm.credentials_store, "save_credentials", side_effect=persist) as save:
            sm.start(relogin=True)
            save.assert_called_once()
        self.prompt.assert_called_once()
        self.assertEqual(sm.credentials_store.load_credentials(self.root), self.prompt.return_value)

    def test_failed_relogin_preserves_previous_credentials(self):
        with self.assertRaises(RuntimeError):
            sm.start(relogin=True)
        self.assertEqual(sm.credentials_store.load_credentials(self.root), self.login)

    def test_saved_login_retry_only_once(self):
        with patch.object(sm, "_retry_login", return_value=True) as retry, self.assertRaises(RuntimeError):
            sm.start()
        retry.assert_called_once()
        self.prompt.assert_called_once()
        self.assertEqual(self.launch.call_count, 2)

    def test_clear_cli(self):
        with patch.object(sys, "argv", ["service", "--clear-credentials"]):
            self.assertEqual(sm.main(), 0)
        self.assertIsNone(sm.credentials_store.load_credentials(self.root))

    def test_settings_opt_out(self):
        import music_core
        target = self.root / "settings.json"
        with patch.object(music_core, "CONFIG", target):
            settings = music_core.Settings.load()
            self.assertTrue(settings.remember_service_credentials)
            settings.remember_service_credentials = False
            settings.save()
        self.assertIs(json.loads(target.read_text(encoding="utf-8"))["remember_service_credentials"], False)
        self.assertTrue(all(secret not in target.read_text(encoding="utf-8") for secret in self.login))
        self.ports.side_effect = [[], [10020, 20020]]
        self.process.wait.return_value = 0
        sm.start()
        self.prompt.assert_called_once()
        self.assertEqual(sm.credentials_store.load_credentials(self.root), self.login)


if __name__ == "__main__":
    unittest.main()
