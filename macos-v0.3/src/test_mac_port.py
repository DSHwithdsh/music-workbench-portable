"""Platform contracts runnable on the host; these do not claim macOS execution."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
import zipfile

import mac_runtime as runtime
import mac_service as service


class MacPortTests(unittest.TestCase):
    def test_coreaudio_command_uses_mac_codec_options(self):
        settings = SimpleNamespace(freac="/Applications/freac.app/Contents/MacOS/freaccmd", aac_encoder="coreaudio")
        command = runtime.encoder_command(settings, "aac", "/tmp/中文 music.m4a", "/tmp/source.m4a", 2)
        self.assertIn("--encoder=coreaudio", command)
        self.assertEqual(command[-5:-1], ["-f", "AAC", "-b", "128"])
        self.assertNotIn("LC", command)
        self.assertIn("/tmp/中文 music.m4a", command)

    def test_flac_command_preserves_level_six(self):
        command = runtime.encoder_command(SimpleNamespace(freac="freaccmd", aac_encoder="coreaudio"), "flac", "out.flac", "in.m4a", 4)
        self.assertIn("--encoder=flac", command)
        self.assertEqual(command[-3:], ["-c", "6", "in.m4a"])

    def test_engine_update_preserves_user_configuration(self):
        with tempfile.TemporaryDirectory(dir=runtime.ROOT) as temp:
            base = Path(temp)
            assets = base / "assets/tools/amdl"
            assets.mkdir(parents=True)
            (assets / "downloader").write_bytes(b"native binary v1")
            (assets / "config.yaml").write_text("fresh default")
            with patch.object(runtime, "ROOT", base / "state"), patch.object(runtime, "RESOURCES", base / "assets"):
                target = runtime.initialize_engine()
                (target / "config.yaml").write_text("user config")
                (assets / "downloader").write_bytes(b"native binary v2")
                runtime.initialize_engine()
                self.assertEqual((target / "downloader").read_bytes(), b"native binary v2")
                self.assertEqual((target / "config.yaml").read_text(), "user config")

    def test_service_plan_runs_no_docker_and_writes_no_service_state(self):
        with tempfile.TemporaryDirectory(dir=runtime.ROOT) as temp, patch.object(service, "ROOT", Path(temp)), patch.object(service, "call", side_effect=AssertionError("No Docker")):
            plan = service.plan()
            self.assertEqual(plan["platform"], "linux/arm64")
            self.assertEqual(plan["host_ports"], ["127.0.0.1:10020:10020", "127.0.0.1:20020:20020"])
            self.assertFalse(list(Path(temp).iterdir()))

    def test_service_state_rejects_foreign_container_name(self):
        with tempfile.TemporaryDirectory(dir=runtime.ROOT) as temp:
            root = Path(temp)
            (root / "service-runtime").mkdir()
            (root / "service-runtime/service.json").write_text(json.dumps({"id": "0" * 32, "name": "someone-else"}))
            with patch.object(service, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "不属于"):
                    service.read_state()

    def test_service_upgrade_keeps_previous_receipt_on_failure_or_active_session(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(service, "ROOT", Path(temp)):
            root = Path(temp) / "service-runtime"
            (root / "account").mkdir(parents=True)
            old = {"id": "a" * 32, "name": service.PREFIX + "a" * 12}
            service.save_state(root, old)
            old_container = {"Config": {"Image": service.LEGACY_IMAGE}, "State": {"Running": True}}
            with patch.object(service, "owned_container", return_value=old_container), patch.object(service, "call") as docker:
                with self.assertRaisesRegex(RuntimeError, "先.*停止"):
                    service.prepare_container(root, lambda msg: None, None)
                docker.assert_not_called()
            old_container["State"]["Running"] = False
            labels = {service.RUNTIME_LABEL: service.RUNTIME_VERSION, "org.musicworkbench.wrapper-sha256": service.WRAPPER_SHA}
            image = SimpleNamespace(returncode=0, stdout=json.dumps([{"Config": {"Labels": labels}}]))
            with (patch.object(service, "owned_container", side_effect=[old_container, None]),
                  patch.object(service.subprocess, "run", return_value=image),
                  patch.object(service, "call", side_effect=RuntimeError("could not create")) as docker):
                with self.assertRaisesRegex(RuntimeError, "could not create"):
                    service.prepare_container(root, lambda msg: None, None)
                self.assertEqual(docker.call_args.args[0], "create")
            self.assertEqual(service.read_state(), old)

    def test_foreign_container_label_cannot_be_operated(self):
        response = SimpleNamespace(returncode=0, stdout=json.dumps([{"Config": {"Labels": {service.LABEL: "other"}}}]))
        with patch.object(service.subprocess, "run", return_value=response):
            with self.assertRaisesRegex(ValueError, "不属于"):
                service.owned_container({"id": "0" * 32, "name": service.PREFIX + "0" * 12})


    def test_service_script_quotes_source_path_and_contains_no_credentials(self):
        with tempfile.TemporaryDirectory(dir=runtime.ROOT) as temp, patch.object(runtime, "ROOT", Path(temp)), patch.object(runtime, "FROZEN", False), patch.object(runtime.subprocess, "Popen") as popen:
            runtime.launch_service()
            script = next(Path(temp).glob("*.command"))
            text = script.read_text(encoding="utf-8")
            self.assertIn("--service", text)
            self.assertNotIn("PASSWORD", text)
            self.assertEqual(popen.call_args.args[0], ["/usr/bin/open", "-a", "Terminal", str(script)])

    def test_wrapper_traversal_is_rejected_before_outside_write(self):
        with tempfile.TemporaryDirectory(dir=runtime.ROOT) as temp:
            root = Path(temp)
            assets = root / "assets/service"
            assets.mkdir(parents=True)
            archive = assets / "Wrapper.arm64.latest.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("../escape.txt", "bad")
            expected = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch.object(service, "RESOURCES", root / "assets"), patch.object(service, "WRAPPER_SHA", expected):
                with self.assertRaisesRegex(ValueError, "不安全"):
                    service.unpack_wrapper(root / "output")
            self.assertFalse((root / "escape.txt").exists())

    def test_wrapper_account_material_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=runtime.ROOT) as temp:
            root = Path(temp)
            assets = root / "assets/service"
            assets.mkdir(parents=True)
            archive = assets / "Wrapper.arm64.latest.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("rootfs/data/account.db", "private")
            expected = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch.object(service, "RESOURCES", root / "assets"), patch.object(service, "WRAPPER_SHA", expected):
                with self.assertRaisesRegex(ValueError, "账号"):
                    service.unpack_wrapper(root / "output")

    def test_stop_only_targets_verified_owned_container(self):
        state = {"id": "0" * 32, "name": service.PREFIX + "0" * 12}
        with patch.object(service, "read_state", return_value=state), patch.object(service, "owned_container", return_value={"State": {"Running": True}}), patch.object(service, "call") as call:
            service.stop()
            call.assert_called_once_with("stop", "--time", "10", state["name"])

    def test_frozen_tools_cannot_fall_back_to_build_host_installations(self):
        with tempfile.TemporaryDirectory(dir=runtime.ROOT) as temp:
            root = Path(temp)
            executable = root / "MusicWorkbench.app/Contents/MacOS/MusicWorkbench"
            with patch.object(runtime, "FROZEN", True), patch.object(runtime, "RESOURCES", root / "resources"), patch.object(runtime.sys, "executable", str(executable)), patch.dict(os.environ, {"MUSIC_WORKBENCH_FFMPEG": "external-ffmpeg", "MUSIC_WORKBENCH_FREAC": "external-freac"}):
                self.assertEqual(runtime.tool("ffmpeg"), root / "resources/tools/bin/ffmpeg")
                self.assertEqual(runtime.freac(), executable.resolve().parent.parent / "Helpers/freac.app/Contents/MacOS/freaccmd")

    def test_settings_defaults_legacy_and_boolean_roundtrip(self):
        import music_core as core
        target = Path(self.enterContext(tempfile.TemporaryDirectory(dir=runtime.ROOT))) / "settings.json"
        with patch.object(core, "CONFIG", target):
            for old in (None, {"workers": 7}):
                if old is not None:
                    target.write_text(json.dumps(old))
                settings = core.Settings.load()
                for key in core.SERVICE_OPTIONS:
                    self.assertIs(getattr(settings, key), False)
            for value, expected in (("false", False), ("true", True), (0, False), (1, True)):
                target.write_text(json.dumps(dict.fromkeys(core.SERVICE_OPTIONS, value)))
                core.Settings.load().save()
                data = json.loads(target.read_text(encoding="utf-8"))
                for key in core.SERVICE_OPTIONS:
                    self.assertIs(data[key], expected)

    def test_ignore_legacy_tools_and_preserve_library_and_transcode_paths(self):
        import music_core as core
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=runtime.ROOT)))
        target = folder / "settings.json"
        old = folder / "外置盘/MusicWorkbench.app/Contents/Helpers/freac.app/Contents/MacOS/freaccmd"
        custom = folder / "外置盘/单独安装的转码器"
        for path in (old, custom):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        output = str(folder / "我的音乐")
        with (patch.object(core, "CONFIG", target), patch.object(core.sys, "frozen", True, create=True)):
            for saved in (old, custom):
                target.write_text(json.dumps({"freac": str(saved), "amdl_root": str(custom),
                                              "output": output, "transcode_output": str(folder / "成品")}))
                settings = core.Settings.load()
                self.assertEqual(settings.freac, core.Settings().freac)
                self.assertEqual(settings.downloader, core.Settings().downloader)
                settings.save()
                fields = json.loads(target.read_text(encoding="utf-8"))
                self.assertFalse({"freac", "amdl_root"} & fields.keys())
                self.assertEqual(core.Settings.load().effective_transcode_output, folder / "成品")
                self.assertEqual(core.Settings.load().output, output)

    def test_wait_for_both_ports_cancel_and_timeout(self):
        import music_core as core
        pipe = Mock()
        pipe.stop.is_set.return_value = False
        partial = {10020: True, 20020: False}
        with patch.object(core, "service_status", side_effect=[partial, dict.fromkeys(partial, True)]):
            self.assertTrue(core.Pipeline.wait_for_service(pipe))
            pipe.stop.wait.assert_called_once()
            self.assertEqual(pipe.emit.call_args_list, [
                call("stage", "download"),
                call("phase", "已自动打开解密服务，正在等待登录及 10020/20020 端口就绪…"),
            ])
        with patch.object(core, "service_status", return_value=partial):
            with self.assertRaisesRegex(TimeoutError, "10020/20020"):
                core.Pipeline.wait_for_service(pipe, timeout=0)
            pipe.stop.wait.side_effect = lambda _: setattr(pipe.stop.is_set, "return_value", True)
            self.assertFalse(core.Pipeline.wait_for_service(pipe))


    def test_gui_smoke_suppresses_startup_open(self):
        import sys
        import tkinter
        import mac_entry as entry
        import mac_ui_acceptance as acceptance
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "gui.json"
            with (patch.object(sys, "argv", ["app", "--gui-smoke", str(report)]),
                  patch.object(acceptance, "AppleMusicApp", wraps=acceptance.AppleMusicApp) as app,
                  patch.object(entry, "initialize_engine")):
                entry.main()
            app.assert_called_once()
            self.assertIsInstance(app.call_args.args[0], tkinter.Tk)
            self.assertEqual(app.call_args.kwargs, {"interactive": False})
            results = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(results["native_glass"]["service_operations"], 0)
            self.assertEqual(results["callback_errors"], [])

    def test_auto_open_wait_and_external_close(self):
        import music_app
        app = Mock(busy=False, tagging_busy=False, service_started_by_app=False)
        app.links.get.return_value = "https://music.apple.com/us/album/example/123"
        app.read_settings.return_value.auto_open_service_before_download = True
        with patch.object(music_app, "service_status", return_value={10020: False, 20020: False}):
            music_app.MusicApp.start_download(app)
        app.open_service.assert_called_once()
        work = app.start.call_args.args[1]
        pipe = Mock()
        pipe.wait_for_service.return_value = False
        work(pipe)
        pipe.download.assert_not_called()
        pipe.wait_for_service.return_value = True
        work(pipe)
        pipe.download.assert_called_once()
        with patch.object(service, "stop_session") as stop:
            music_app.MusicApp.close_download_service(app, pipe)
            stop.assert_not_called()
            app.service_process.terminate.assert_not_called()
            app.service_started_by_app = True
            app.service_process.poll.return_value = None
            process, session = app.service_process, app.service_session
            music_app.MusicApp.close_download_service(app, pipe)
            stop.assert_called_once_with(session)
            process.terminate.assert_called_once()
            self.assertFalse(app.service_started_by_app)

    def test_helper_reuses_external_and_cancelled_launch_never_starts(self):
        from contextlib import nullcontext
        import io
        for stream, running in ((None, False), (io.StringIO(), True)):
            with patch.object(service, "ports", return_value=[]), patch.object(service, "prepare"), \
                 patch.object(service, "locked_session", return_value=nullcontext(stream)), \
                 patch.object(service, "owned_container", return_value={"State": {"Running": running}}), \
                 patch.object(service, "call") as docker:
                service.start(Path("session"))
                docker.assert_not_called()
                if stream is not None:
                    self.assertEqual(stream.getvalue(), "")

    def test_restarted_container_is_external(self):
        state = {"name": "owned"}
        data = {"Id": "container", "State": {"Running": True, "StartedAt": "new"}}
        with patch.object(service, "read_state", return_value=state), \
             patch.object(service, "owned_container", return_value=data), patch.object(service, "call") as call:
            self.assertFalse(service.stop(["container", "old"]))
            call.assert_not_called()
            self.assertTrue(service.stop(["container", "new"]))
            call.assert_called_once_with("stop", "--time", "10", "container")


if __name__ == "__main__":
    unittest.main(verbosity=2)
