"""Run the packaged application with system and external music libraries on macOS 27."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys


def filesystem(path):
    device = subprocess.check_output(["/bin/df", "-P", path], text=True).splitlines()[-1].split()[0]
    info = plistlib.loads(subprocess.check_output(["/usr/sbin/diskutil", "info", "-plist", device]))
    return info["FilesystemType"].lower()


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
    results = []
    for app_fs, app in apps.items():
        exe = app / "Contents/MacOS/MusicWorkbench"
        subprocess.run(["codesign", "--verify", "--strict", "--deep", app], check=True)
        subprocess.run(["lipo", exe, "-verify_arch", "arm64"], check=True)
        prefix = "" if app_fs == "exfat" else "system-"
        env = {**os.environ, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
               "MUSIC_WORKBENCH_ROOT": str(Path(os.environ["RUNNER_TEMP"]) / ("用户 测试 " + app_fs))}
        gui = reports / (prefix + "gui-smoke.json")
        subprocess.run(["/usr/bin/open", "-n", "-W", "-a", app, "--env", "PATH=" + env["PATH"],
                        "--env", "MUSIC_WORKBENCH_ROOT=" + env["MUSIC_WORKBENCH_ROOT"],
                        "--args", "--gui-smoke", gui], env=env, check=True, timeout=240)
        assert not json.loads(gui.read_text())["callback_errors"]
        doctor = reports / (prefix + "doctor.json")
        subprocess.run([exe, "--doctor", doctor], env=env, check=True, timeout=240)
        assert Path(json.loads(doctor.read_text())["launch_executable"]).resolve() == exe.resolve()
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
