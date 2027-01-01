"""Source and frozen entry point, including target-Mac acceptance checks."""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import traceback

from mac_runtime import ROOT, RESOURCES, initialize_engine, launch_executable


def docker_helper_probe():
    from mac_docker_setup import docker_env, find_desktop
    desktop = find_desktop()
    if desktop is None:
        return {"status": "Docker Desktop not installed"}
    env = docker_env()
    name = "docker-credential-desktop"
    executable = shutil.which(name, path=env["PATH"])
    if not executable or not Path(executable).resolve().is_relative_to(desktop.resolve()):
        return {"status": "bundled helper unavailable"}
    try:
        result = subprocess.run([name, "version"], env=env, capture_output=True, text=True,
                                errors="replace", timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "failed", "error": str(exc)}
    return {"status": "passed" if result.returncode == 0 else "failed",
            "executable": executable, "version": result.stdout.strip()[:256], "exit_code": result.returncode}


def doctor(report):
    from music_core import Settings
    settings = Settings.load()
    settings.check(download=True)
    probes = {}
    commands = {"ffmpeg": [str(settings.ffmpeg), "-version"],
                "freac_fdkaac": [settings.freac, "--help=fdkaac"],
                "downloader_flags": [str(settings.downloader), "-h"]}
    from mac_runtime import tool, process_env
    commands["MP4Box"] = [str(tool("MP4Box")), "-version"]
    for name, command in commands.items():
        result = subprocess.run(command, capture_output=True, timeout=60, env=process_env(settings.ffmpeg))
        output = (result.stdout + result.stderr).decode("utf-8", "replace")
        probes[name] = {"executable": str(Path(command[0]).resolve()), "exit_code": result.returncode, "output": output[-12000:]}
        if getattr(sys, "frozen", False) and name != "downloader_flags":
            app_root = Path(sys.executable).resolve().parents[2]
            assert Path(command[0]).resolve().is_relative_to(app_root), "Tool escaped app bundle: " + name
        if name == "downloader_flags":
            assert all(flag in output for flag in ("codec-preference", "alac-save-folder", "storefront", "song"))
        else:
            assert result.returncode == 0, name + " probe failed: " + output[-1500:]
        if name == "freac_fdkaac":
            assert "AAC" in output and "bitrate" in output.lower(), "FDK AAC support not reported: " + output[-1500:]
    data = {"platform": sys.platform, "machine": platform.machine(), "macOS": platform.mac_ver()[0],
            "frozen": bool(getattr(sys, "frozen", False)), "probes": probes, "status": "passed",
            "launch_executable": launch_executable(),
            "docker_credential_helper": docker_helper_probe()}
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


OFFLINE_TESTS = (
    "test_mac_update", "test_ui_ctrl034", "test_native_bridge034", "test_app_updater", "test_music_catalog",
    "test_pipeline.ProcessLifetimeTests", "test_v030_workflows.QueueTests",
    "test_pipeline.UnicodeFilesystemTests", "test_pipeline.PublicationTests", "test_pipeline.SidecarRetryTests",
    "test_freac_engine.ProfileTests", "test_mac_exit.ExitSessionTests",
    "test_cache_manager", "test_music_library.PollTests", "test_music_library.DeleteTests",
    "test_music_tags.TrackLockTests", "test_music_tags.TransactionRecoveryTests",
    "test_music_tags.DisplayedFrameTests", "test_v030_workflows.PublicationTests",
    "test_mac_service_input.VerificationInputTests.test_only_interactive_otp_requests_match",
    "test_mac_service_input.VerificationInputTests.test_non_auth_codes",
    "test_music_tags.ReceiptScanTests", "test_music_tags.LyricsSourcesTests",
    "test_mac_port.MacPortTests.test_frozen_tools_cannot_fall_back_to_build_host_installations",
    "test_mac_port.MacPortTests.test_settings_defaults_legacy_and_boolean_roundtrip",
    "test_mac_port.MacPortTests.test_ignore_legacy_tools_and_preserve_library_and_transcode_paths",
)


def write_self_test(suite, report, *, offline):
    import unittest
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps({"tests": result.testsRun, "success": result.wasSuccessful(),
         "offline": offline, "host": platform.platform(), "machine": platform.machine(),
         "skipped": [{"test": case.id(), "reason": reason} for case, reason in result.skipped],
         "failures": [case.id() for case, _ in result.failures],
         "errors": [case.id() for case, _ in result.errors],
         "expected_failures": [case.id() for case, _ in result.expectedFailures],
         "unexpected_successes": [case.id() for case in result.unexpectedSuccesses],
         "output": stream.getvalue()}, ensure_ascii=False, indent=2), encoding="utf-8")
    if not result.wasSuccessful():
        raise RuntimeError(stream.getvalue())


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--doctor", type=Path)
    modes.add_argument("--self-test", type=Path)
    modes.add_argument("--offline-self-test", type=Path, help="运行不打开窗口、不调用音频工具的回归测试")
    modes.add_argument("--gui-smoke", type=Path)
    modes.add_argument("--extension-worker", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--service", action="store_true")
    modes.add_argument("--prepare-download-env", action="store_true", help="准备本机 Docker 并启动下载服务")
    parser.add_argument("--docker-dmg", type=Path, help="使用已有的 Docker Desktop 安装包")
    options, remaining = parser.parse_known_args()
    if options.docker_dmg is not None and not options.prepare_download_env:
        parser.error("--docker-dmg 需要与 --prepare-download-env 一起使用")
    if options.service:
        from mac_service import main as service_main
        service_main(remaining)
        return
    if remaining:
        parser.error("unknown arguments: " + " ".join(remaining))
    if options.extension_worker:
        # Keep runtime errors and all request data out of the GUI startup log.
        try:
            from extension_host import run_worker
            run_worker()
        except Exception:
            raise SystemExit(1) from None
        return
    if options.prepare_download_env:
        from mac_docker_setup import prepare_docker
        from mac_service import ports, start
        try:
            if not ports():
                prepare_docker(installer_dmg=options.docker_dmg, terminal=True)
            start()
        except (OSError, RuntimeError, ValueError) as error:
            raise SystemExit(str(error)) from None
        return
    if options.offline_self_test:
        import unittest
        suite = unittest.defaultTestLoader.loadTestsFromNames(OFFLINE_TESTS)
        write_self_test(suite, options.offline_self_test, offline=True)
        return
    initialize_engine()
    if options.doctor:
        doctor(options.doctor)
    elif options.self_test:
        import unittest
        import test_cache_manager
        import test_music_catalog
        import test_music_tags
        import test_pipeline
        import test_mac_port
        import test_mac_docker_setup
        import test_mac_update
        import test_app_updater
        import test_freac_engine
        import test_music_library
        import test_music_organizer
        import test_v030_workflows
        import test_mac_ui_v030
        import test_mac_service_input
        import test_mac_exit
        import test_release_notice
        import test_ui_ctrl034
        import test_native_bridge034
        modules = (test_cache_manager, test_mac_update, test_ui_ctrl034, test_native_bridge034, test_music_catalog, test_music_tags, test_pipeline, test_mac_port, test_mac_docker_setup,
                   test_app_updater, test_freac_engine, test_music_library, test_music_organizer,
                   test_v030_workflows, test_mac_ui_v030, test_mac_service_input, test_mac_exit, test_release_notice)
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(m) for m in modules)
        write_self_test(suite, options.self_test, offline=False)
    elif options.gui_smoke:
        from mac_ui_acceptance import run_gui_smoke
        run_gui_smoke(options.gui_smoke)
    else:
        from apple_music_ui import main as ui_main
        ui_main()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        error = traceback.format_exc()
        (ROOT / "startup-error.log").write_text(error, encoding="utf-8")
        if len(sys.argv) == 1:
            from tkinter import messagebox
            messagebox.showerror("Music 工作台 Mac", "启动失败，详见 " + str(ROOT / "startup-error.log") + "\n" + error[-1000:])
        else:
            print(error, file=sys.stderr)
        raise SystemExit(1)
