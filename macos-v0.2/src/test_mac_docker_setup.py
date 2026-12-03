"""Exercise the first-run Docker workflow without installing Docker on the test host."""

from pathlib import Path
import io
import os
import queue
import shlex
import shutil
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import mac_docker_setup as setup


class PrepareDockerTests(unittest.TestCase):
    def setUp(self):
        self.app = Path("/Applications/Docker.app")
        self.cli = self.app / "Contents/Resources/bin/docker"
        self.desktop = self.enterContext(patch.object(setup, "find_desktop", return_value=self.app))
        self.find_cli = self.enterContext(patch.object(setup, "find_cli", return_value=self.cli))
        self.ready = self.enterContext(patch.object(setup, "engine_ready", return_value=True))
        self.install = self.enterContext(patch.object(setup, "install_desktop"))
        self.open_app = self.enterContext(patch.object(setup, "_open_desktop"))
        self.progress = Mock()

    def test_running_engine_is_reused(self):
        setup.prepare_docker(self.progress)
        self.ready.assert_called()
        self.install.assert_not_called()
        self.open_app.assert_not_called()

    def test_stopped_desktop_is_started_before_reporting_ready(self):
        self.ready.side_effect = [False, True]
        setup.prepare_docker(self.progress)
        self.install.assert_not_called()
        self.open_app.assert_called_once_with(self.app)
        self.assertGreaterEqual(self.ready.call_count, 2)

    def test_engine_timeout_does_not_reinstall_existing_desktop(self):
        self.ready.return_value = False
        with patch.object(setup, "ENGINE_TIMEOUT", 0), self.assertRaisesRegex(RuntimeError, "超时"):
            setup.prepare_docker(self.progress)
        self.open_app.assert_called_once_with(self.app)
        self.install.assert_not_called()

    def test_missing_desktop_installs_once_and_reuses_installation_on_retry(self):
        installed = False
        self.desktop.side_effect = lambda: self.app if installed else None
        self.find_cli.side_effect = lambda: self.cli if installed else None

        def install(*args, **kwargs):
            nonlocal installed
            installed = True
            return self.app

        self.install.side_effect = install
        self.ready.side_effect = lambda cli: installed and self.open_app.called
        confirm = Mock(return_value=True)
        setup.prepare_docker(self.progress, confirm_install=confirm)
        setup.prepare_docker(self.progress, confirm_install=confirm)
        confirm.assert_called_once()
        self.install.assert_called_once()
        self.open_app.assert_called_once()
        self.ready.assert_called_with(self.cli)

    def test_installation_failure_does_not_launch_desktop(self):
        self.find_cli.return_value = None
        self.desktop.return_value = None
        self.ready.return_value = False
        self.install.side_effect = RuntimeError("installation failed")
        with self.assertRaisesRegex(RuntimeError, "installation failed"):
            setup.prepare_docker(self.progress, confirm_install=lambda: True)
        self.open_app.assert_not_called()

    def test_declining_install_does_not_change_machine(self):
        self.find_cli.return_value = None
        self.desktop.return_value = None
        self.ready.return_value = False
        confirm = Mock(return_value=False)
        with self.assertRaises(RuntimeError):
            setup.prepare_docker(self.progress, confirm_install=confirm)
        confirm.assert_called_once()
        self.install.assert_not_called()
        self.open_app.assert_not_called()

    def test_cancel_before_setup_leaves_machine_untouched(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(RuntimeError):
            setup.prepare_docker(self.progress, cancel=cancel)
        self.install.assert_not_called()
        self.open_app.assert_not_called()


class InstallerSelectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(setup.sys, "platform", "darwin"))
        self.enterContext(patch.object(setup.platform, "machine", return_value="arm64"))

    def test_local_image_skips_download_and_uses_the_same_installation_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "用户's Docker.dmg"
            image.touch()
            with patch.object(setup, "_download_dmg") as download, patch.object(setup, "_install_dmg") as install:
                setup.install_desktop(installer_dmg=image)
            download.assert_not_called()
            install.assert_called_once()
            self.assertEqual(Path(install.call_args.args[0]), image)

    def test_online_checksum_failure_prevents_mount_and_install(self):
        checksum = io.BytesIO(("0" * 64 + "  Docker.dmg\n").encode("ascii"))
        image = io.BytesIO(b"invalid checksum")
        image.headers = {}
        with patch.object(setup, "build_opener") as opener, patch.object(setup, "_install_dmg") as install:
            opener.return_value.open.side_effect = [checksum, image]
            with self.assertRaisesRegex(RuntimeError, "SHA256"):
                setup.install_desktop(progress=Mock())
        requests = opener.return_value.open.call_args_list
        self.assertEqual(requests[0].args[0], "https://desktop.docker.com/mac/main/arm64/checksums.txt")
        self.assertEqual(requests[1].args[0].full_url, "https://desktop.docker.com/mac/main/arm64/Docker.dmg")
        install.assert_not_called()

    def test_signature_failure_detaches_image_without_requesting_privileges(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "Docker.dmg"
            image.write_bytes(b"test image")
            with (
                patch.object(setup, "_run") as run,
                patch.object(setup, "_verify_app", side_effect=RuntimeError("签名无效")),
                patch.object(setup, "_install_verified") as privileged,
                self.assertRaisesRegex(RuntimeError, "签名无效"),
            ):
                setup._install_dmg(image, progress=Mock())
            commands = [call.args[0] for call in run.call_args_list]
            self.assertEqual([cmd[:2] for cmd in commands], [
                ["/usr/bin/hdiutil", "attach"], ["/usr/bin/hdiutil", "detach"],
            ])
            self.assertIn("-readonly", commands[0])
            self.assertEqual(commands[0][commands[0].index("-mountpoint") + 1], commands[1][-1])
            privileged.assert_not_called()
            self.assertTrue(image.exists())

    def test_checks_docker_signing_identity_and_arm64_architecture(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "Docker.app"
            cli = app / "Contents/Resources/bin/docker"
            backend = app / "Contents/MacOS/com.docker.backend"
            installer = app / "Contents/MacOS/install"
            for path in (cli, backend, installer):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with patch.object(setup, "_run", return_value="Mach-O 64-bit executable arm64") as run:
                setup._verify_app(app)
            commands = [call.args[0] for call in run.call_args_list]
            codesign = next(cmd for cmd in commands if cmd[0] == "/usr/bin/codesign")
            requirement = next(arg for arg in codesign if isinstance(arg, str) and arg.startswith("-R="))
            self.assertIn("anchor apple generic", requirement)
            self.assertIn('identifier "com.docker.docker"', requirement)
            self.assertIn('certificate leaf[subject.OU] = "9BNSXJN65R"', requirement)
            self.assertIn(app, codesign)
            for executable in (cli, backend):
                self.assertTrue(any(cmd[0] == "/usr/bin/file" and executable in cmd for cmd in commands))
            def report_arch(cmd, *args, **kwargs):
                return "Mach-O 64-bit executable " + ("x86_64" if backend in cmd else "arm64")
            with patch.object(setup, "_run", side_effect=report_arch), self.assertRaises(RuntimeError):
                setup._verify_app(app)

    def test_generated_command_preserves_local_image_as_one_argument(self):
        image = Path(tempfile.gettempdir()) / "音乐 '特殊' $HOME (ARM).dmg"
        app = "/Applications/音乐's Workbench.app/Contents/MacOS/Music Workbench"
        with (patch.object(setup.sys, "executable", app), patch.object(setup.sys, "frozen", True, create=True),
              patch.dict(os.environ, {"MUSIC_WORKBENCH_LAUNCHER": ""})):
            self.assertEqual(shlex.split(setup.copy_command(image)),
                             [app, "--prepare-download-env", "--docker-dmg", str(image.absolute())])
            self.assertEqual(shlex.split(setup.copy_command()), [app, "--prepare-download-env"])

    def test_terminal_command_reopens_outer_app_on_external_drive(self):
        with tempfile.TemporaryDirectory() as temp:
            contents = Path(temp) / "移动硬盘 Workbench.app/Contents"
            launch = contents / "MacOS/MusicWorkbench"
            image = contents / "Resources/WorkbenchRuntime.dmg"
            for path in (launch, image):
                path.parent.mkdir(parents=True)
                path.touch()
            with (patch.dict(os.environ, {"MUSIC_WORKBENCH_LAUNCHER": str(launch)}),
                  patch.object(setup.sys, "frozen", True, create=True)):
                self.assertEqual(shlex.split(setup.copy_command()), [str(launch), "--prepare-download-env"])


class DockerEngineTests(unittest.TestCase):
    def test_desktop_helper_is_discoverable_from_a_finder_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            app = Path(temp) / "用户 Applications" / "Docker.app"
            bundle_bin = app / "Contents/Resources/bin"
            bundle_bin.mkdir(parents=True)
            helper_name = "docker-credential-desktop" + (".exe" if os.name == "nt" else "")
            helper = bundle_bin / helper_name
            helper.touch(mode=0o755)
            finder_path = os.pathsep.join(("/usr/bin", "/bin", "/usr/sbin", "/sbin"))
            config = str(Path(temp) / "用户 Docker 配置")
            with patch.object(setup, "find_desktop", return_value=app):
                for inherited in (finder_path, finder_path + os.pathsep + str(bundle_bin)):
                    with self.subTest(inherited=inherited), patch.dict(os.environ, {"PATH": inherited, "DOCKER_CONFIG": config}):
                        env = setup.docker_env()
                        self.assertEqual(env["PATH"].split(os.pathsep), [str(bundle_bin), *finder_path.split(os.pathsep)])
                        self.assertEqual(Path(shutil.which(helper_name, path=env["PATH"])), helper)
                        self.assertEqual(env["DOCKER_CONFIG"], config)
                        self.assertEqual(os.environ["PATH"], inherited)

    def test_standalone_cli_preserves_its_helper_search_path(self):
        with patch.object(setup, "find_desktop", return_value=None), patch.dict(os.environ, {"PATH": "/custom/bin"}):
            self.assertEqual(setup.docker_env()["PATH"], "/custom/bin")

    def test_only_local_arm_linux_engine_is_accepted(self):
        remote = {"DOCKER_CONTEXT": "remote-work", "DOCKER_HOST": "tcp://remote.invalid:2376"}
        with patch.dict(os.environ, remote), patch.object(setup.subprocess, "run") as run:
            run.return_value.returncode = 0
            for reported, ready in (("linux/arm64", True), ("linux/aarch64", True), ("linux/amd64", False)):
                with self.subTest(reported=reported):
                    run.return_value.stdout = reported
                    self.assertEqual(setup.engine_ready(Path("/usr/local/bin/docker")), ready)
                    command = run.call_args.args[0]
                    self.assertTrue(command[command.index("--host") + 1].startswith("unix://"))
                    self.assertTrue(remote.keys().isdisjoint(run.call_args.kwargs["env"]))


class SetupCommandTests(unittest.TestCase):
    def setUp(self):
        import mac_entry
        self.entry = mac_entry
        self.ports = self.enterContext(patch("mac_service.ports", return_value=[]))
        self.prepare = self.enterContext(patch.object(setup, "prepare_docker"))

    def run_command(self, *args):
        with patch.object(self.entry.sys, "argv", ["Music Workbench", *args]):
            self.entry.main()

    def test_offline_command_starts_service_after_docker(self):
        image = Path(tempfile.gettempdir()) / "音乐's Docker.dmg"
        with patch("mac_service.start") as start:
            start.side_effect = lambda: self.prepare.assert_called_once_with(installer_dmg=image, terminal=True)
            self.run_command("--prepare-download-env", "--docker-dmg", str(image))
        start.assert_called_once()

    def test_ready_and_partial_ports_do_not_install(self):
        with patch("mac_service.prepare") as service_prepare, patch("sys.stdout", new_callable=io.StringIO):
            self.ports.return_value = [10020, 20020]
            self.run_command("--prepare-download-env")
            self.ports.return_value = [10020]
            with self.assertRaisesRegex(SystemExit, "端口"):
                self.run_command("--prepare-download-env")
        self.prepare.assert_not_called()
        service_prepare.assert_not_called()

    def test_prepare_failure_stops_before_service_start(self):
        self.prepare.side_effect = RuntimeError("签名校验失败")
        with patch("mac_service.start") as start, self.assertRaisesRegex(SystemExit, "签名校验失败"):
            self.run_command("--prepare-download-env")
        self.prepare.assert_called_once_with(installer_dmg=None, terminal=True)
        start.assert_not_called()

    def test_dmg_flag_requires_preparation_mode(self):
        with patch("sys.stderr", new_callable=io.StringIO) as stderr, self.assertRaises(SystemExit) as error:
            self.run_command("--docker-dmg", "Docker.dmg")
        self.assertEqual(error.exception.code, 2)
        self.assertIn("--prepare-download-env", stderr.getvalue())
        self.prepare.assert_not_called()


class SetupDialogTests(unittest.TestCase):
    def setUp(self):
        from music_app import DownloadEnvironmentDialog

        self.dialog = object.__new__(DownloadEnvironmentDialog)
        self.dialog.events = queue.Queue()
        self.dialog.cancel_event = threading.Event()
        self.dialog.installer_dmg = None
        self.dialog.install_approved = False
        self.dialog.require_confirmation = False
        for name in ("window", "status", "detail", "copy_note", "choose_button", "primary", "progress", "online_button"):
            setattr(self.dialog, name, Mock())

    def test_choose_and_copy_keep_selected_installer_path(self):
        selected = str(Path(tempfile.gettempdir()) / "用户's Docker.dmg")
        with patch("music_app.filedialog.askopenfilename", return_value=selected):
            self.dialog.choose_installer()
        self.assertEqual(self.dialog.installer_dmg, Path(selected))
        expected = setup.copy_command(self.dialog.installer_dmg)
        self.dialog.copy_install_command()
        self.dialog.window.clipboard_clear.assert_called_once_with()
        self.dialog.window.clipboard_append.assert_called_once_with(expected)
        self.dialog.use_online_installer()
        self.assertIsNone(self.dialog.installer_dmg)
        self.dialog.copy_install_command()
        self.dialog.window.clipboard_append.assert_called_with(setup.copy_command())

    def test_missing_docker_requests_consent_before_service_preparation(self):
        def require_consent(progress, *, cancel, confirm_install, installer_dmg):
            if not confirm_install():
                raise RuntimeError("未批准安装")

        with patch.object(setup, "prepare_docker", side_effect=require_consent), patch("mac_service.prepare") as prepare:
            self.dialog._prepare()
            self.assertEqual(self.dialog.events.get_nowait()[0], "offer")
            prepare.assert_not_called()
            self.dialog.install_approved = True
            self.dialog._prepare()
        prepare.assert_called_once()
        self.assertIs(prepare.call_args.kwargs["cancel"], self.dialog.cancel_event)
        self.assertEqual(self.dialog.events.get_nowait()[0], "progress")
        self.assertEqual(self.dialog.events.get_nowait()[0], "ready")

    def test_cancelled_setup_does_not_queue_a_download(self):
        from music_app import MusicApp

        app = Mock(busy=False, tagging_busy=False)
        app.links.get.return_value = "https://music.apple.com/gb/album/example/100?i=101"
        app.read_settings.return_value.auto_open_service_before_download = False
        app.open_service.return_value = False
        with patch("music_app.service_status", return_value={10020: False, 20020: False}), patch("music_app.messagebox.showerror") as showerror:
            MusicApp.start_download(app)
        app.open_service.assert_called_once_with(require_confirmation=True)
        app.start.assert_not_called()
        showerror.assert_not_called()


if __name__ == "__main__":
    unittest.main()
