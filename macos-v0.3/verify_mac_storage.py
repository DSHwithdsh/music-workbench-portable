"""Run the packaged application with system and external music libraries on macOS 27."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time


def filesystem(path):
    device = subprocess.check_output(["/bin/df", "-P", path], text=True).splitlines()[-1].split()[0]
    info = plistlib.loads(subprocess.check_output(["/usr/sbin/diskutil", "info", "-plist", device]))
    return info["FilesystemType"].lower()


def image_attachment(image):
    data = plistlib.loads(subprocess.check_output(["/usr/bin/hdiutil", "info", "-plist"], timeout=15))
    matches = [entry for entry in data["images"] if entry.get("image-path") and
               Path(entry["image-path"]).resolve() == image]
    assert len(matches) <= 1, f"Duplicate runtime image attachments for {image}"
    return matches[0] if matches else None


def monitor_for_volume(mount):
    flag = "--musicworkbench-runtime-lease"
    found = subprocess.run(["/usr/bin/pgrep", "-f", "[m]usicworkbench-runtime-lease"], capture_output=True, text=True)
    if found.returncode == 1:
        return None
    found.check_returncode()
    rows = subprocess.run(["/bin/ps", "-ww", "-p", ",".join(found.stdout.split()), "-o", "pid=,ppid=,command="],
                          capture_output=True, text=True, errors="replace")
    if rows.returncode == 1:  # A short-lived monitor can exit between pgrep and ps.
        return None
    rows.check_returncode()
    for line in rows.stdout.splitlines():
        pid, parent, args = line.split(None, 2)
        _, marker, monitor_args = args.partition(f" {flag} ")
        parts = monitor_args.rsplit(maxsplit=2)
        if marker and len(parts) == 3 and Path(parts[0]).resolve() == mount.parent and parts[2] == parent:
            return int(pid), int(parent)
    return None


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def verify_normal_quit(app, env, gui, doctor):
    image = (app / "Contents/Resources/WorkbenchRuntime.dmg").resolve()
    assert image_attachment(image) is None, f"Unexpected runtime mount before launch: {image}"
    command = ["/usr/bin/open", "-W", "-a", app, "--env", "PATH=" + env["PATH"],
               "--env", "MUSIC_WORKBENCH_ROOT=" + env["MUSIC_WORKBENCH_ROOT"],
               "--env", "MUSIC_WORKBENCH_TEST_LS_REOPEN=1", "--args", "--gui-smoke", gui]
    deadline = time.monotonic() + 240
    mount = monitor = None
    with subprocess.Popen(command, env=env) as launch:
        try:
            while launch.poll() is None and time.monotonic() < deadline and monitor is None:
                if mount is None:
                    attachment = image_attachment(image) or {}
                    for entity in attachment.get("system-entities", []):
                        if entity.get("mount-point"):
                            volume = Path(entity["mount-point"]).resolve()
                            if (volume / "MusicWorkbench.app/Contents/MacOS/MusicWorkbench").is_file():
                                mount = volume
                                break
                if mount:
                    monitor = monitor_for_volume(mount)
                if monitor is None:
                    time.sleep(.3)
            assert monitor and launch.poll() is None
            exe = app / "Contents/MacOS/MusicWorkbench"
            subprocess.run([exe, "--doctor", doctor], env=env, check=True, timeout=120)
            assert Path(json.loads(doctor.read_text())["launch_executable"]).resolve() == exe.resolve()
            launch.wait(timeout=max(.1, deadline - time.monotonic()))
        except BaseException:
            launch.kill()
            raise
        assert launch.returncode == 0, f"LaunchServices exited with {launch.returncode}"
    smoke = json.loads(gui.read_text())
    assert not smoke["callback_errors"], smoke.get("traceback", smoke["callback_errors"])
    quit_info = smoke["normal_quit"]
    assert quit_info["route"] == "WM_DELETE_WINDOW" and quit_info["window_destroyed"], quit_info
    assert mount and monitor, f"No active runtime image and matching launcher monitor observed for {image}"
    monitor_pid, launcher_pid = monitor
    gui_pid = quit_info["gui_pid"]
    assert gui_pid == launcher_pid, "Bundle executable and actual GUI lost their shared process identity"
    started = time.monotonic()
    while time.monotonic() - started < 45:
        if not any(process_exists(pid) for pid in (gui_pid, launcher_pid, monitor_pid)) and not mount.is_mount():
            if image_attachment(image) is None:
                break
        time.sleep(.3)
    else:
        raise AssertionError(f"Runtime did not close: {[(pid, process_exists(pid)) for pid in (gui_pid, launcher_pid, monitor_pid)]}, "
                             f"mounted={mount.is_mount()}, attached={image_attachment(image) is not None}, {mount}")
    assert app.is_dir() and (app / "Contents/MacOS/MusicWorkbench").is_file(), f"App volume lost: {app}"
    return {**quit_info, "launcher_pid": launcher_pid, "monitor_pid": monitor_pid, "runtime_mount": str(mount),
            "explicit_doctor_with_running_gui": True,
            "app_exited": True, "monitor_exited": True, "runtime_unmounted": True, "runtime_image_detached": True,
            "app_volume_available": True, "cleanup_wait_seconds": round(time.monotonic() - started, 2)}


def main():
    reports = Path(sys.argv[1]).resolve()
    reports.mkdir(exist_ok=True)
    apps = {"exfat": Path(os.environ["WORKBENCH_TEST_APP"]), "apfs": Path(os.environ["WORKBENCH_SYSTEM_APP"])}
    libraries = {"exfat": apps["exfat"].parent / "离线音乐库", "apfs": Path.home() / "Music/工作台 验证音乐库"}
    system_device = Path("/System/Volumes/Data").stat().st_dev
    for fs, app in apps.items():
        libraries[fs].mkdir(parents=True, exist_ok=True)
        for path in (app, libraries[fs]):
            assert filesystem(path) == fs and (path.stat().st_dev == system_device) == (fs == "apfs"), path
    results, exits = [], {}
    for app_fs, app in apps.items():
        exe = app / "Contents/MacOS/MusicWorkbench"
        subprocess.run(["codesign", "--verify", "--strict", "--deep", app], check=True)
        subprocess.run(["lipo", exe, "-verify_arch", "arm64"], check=True)
        prefix = "" if app_fs == "exfat" else "system-"
        env = {**os.environ, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
               "MUSIC_WORKBENCH_ROOT": str(Path(os.environ["RUNNER_TEMP"]) / ("用户 测试 " + app_fs))}
        gui = reports / (prefix + "gui-smoke.json")
        doctor = reports / (prefix + "doctor.json")
        exits[app_fs] = verify_normal_quit(app, env, gui, doctor)
        (reports / "launcher-exit.json").write_text(json.dumps(exits, indent=2, ensure_ascii=False) + "\n")
        for library_fs, directory in libraries.items():
            print(f"Checking app on {app_fs} with music library on {library_fs}", flush=True)
            name = prefix + "self-test.json" if app_fs == library_fs else f"{app_fs}-to-{library_fs}.json"
            test = reports / name
            test_env = {**env, "MUSIC_WORKBENCH_TEST_OUTPUT": str(directory),
                        "MUSIC_WORKBENCH_TEST_CROSS_DEVICE": "1" if library_fs == "exfat" else "0"}
            subprocess.run([exe, "--self-test", test], env=test_env, check=True, timeout=600)
            result = json.loads(test.read_text())
            assert result["success"] and result["machine"] == "arm64"
            results.append({"app_filesystem": app_fs, "app": str(app), "library_filesystem": library_fs,
                            "library": str(directory), "tests": result["tests"], "report": name})
    (reports / "storage-matrix.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
