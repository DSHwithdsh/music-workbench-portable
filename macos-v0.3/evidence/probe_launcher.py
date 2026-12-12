"""Debug a launcher's installed behaviour on disposable GitHub-hosted macOS 27 runners."""
import ctypes
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
import uuid

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from build_macos import package_portable_app, run
from verify_mac_storage import filesystem, image_attachment, verify_normal_quit


@contextmanager
def mounted(image, point, readonly=False):
    point.mkdir()
    run(["hdiutil", "attach", "-nobrowse", *(["-readonly"] if readonly else []), "-mountpoint", point, image])
    try:
        yield point
    finally:
        detach(point)


def detach(point):
    for _ in range(5):
        if not os.path.ismount(point):
            return
        if subprocess.run(["hdiutil", "detach", point]).returncode == 0:
            return
        time.sleep(1)
    run(["hdiutil", "detach", "-force", point])


def clean_install(app):
    # Stop processes belonging to this test copy, even if LaunchServices spawned
    # another GUI or the test failed before the normal quit. Match real executable
    # paths, as command lines can contain paths to unrelated processes.
    image = (app / "Contents/Resources/WorkbenchRuntime.dmg").resolve()
    launcher = (app / "Contents/MacOS/MusicWorkbench").resolve()
    info = image_attachment(image) or {}
    mounts = [Path(item["mount-point"]).resolve() for item in info.get("system-entities", []) if item.get("mount-point")]
    inner = [point / "MusicWorkbench.app" for point in mounts]
    pidpath = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidpath
    pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    def pids():
        listing = subprocess.check_output(["/bin/ps", "-axo", "pid="], text=True)
        for pid in map(int, listing.split()):
            buffer = ctypes.create_string_buffer(4096)
            if pidpath(pid, buffer, len(buffer)) > 0:
                path = Path(os.fsdecode(buffer.value))
                if path == launcher or any(path.is_relative_to(folder) for folder in inner):
                    yield pid
    for sig in (signal.SIGTERM, signal.SIGKILL):
        owned = list(pids())
        if not owned:
            break
        for pid in owned:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        time.sleep(1)
    for point in mounts:
        detach(point)
    assert not list(pids()) and image_attachment(image) is None, f"Debug copy still active: {app}"


def inner_fixture(work):
    run([sys.executable, "-m", "PyInstaller", "--windowed", "--onedir", "--target-architecture", "arm64",
         "--name", "MusicWorkbench", "--osx-bundle-identifier", "io.github.dshwithdsh.musicworkbench",
         "--codesign-identity", "-", "--paths", BASE / "src", "--distpath", work / "dist",
         "--workpath", work / "build", "--specpath", work, BASE / "evidence/launcher_gui_fixture.py"])
    app = work / "dist/MusicWorkbench.app"
    plist = app / "Contents/Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info["MusicWorkbenchRuntimeID"] = str(uuid.uuid4())
    plist.write_bytes(plistlib.dumps(info))
    run(["codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", app])
    (BASE / "build").mkdir(exist_ok=True)
    package_portable_app(app)
    return app


def baseline_image(baseline):
    # The selected run may precede this checkout. Never silently choose one of
    # several archives or assume its version is the current source version.
    import re
    images = [p for p in (baseline / "dist").glob("MusicWorkbench-*-arm64.dmg")
              if p.is_file() and re.fullmatch(r"MusicWorkbench-\d+\.\d+\.\d+-arm64\.dmg", p.name)]
    if len(images) != 1:
        raise ValueError(f"Expected one release DMG from the selected run; found {len(images)}")
    return images[0]


def rebuilt_outer(work, baseline):
    dmg = baseline_image(baseline)
    with dmg.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == dmg.with_suffix(".dmg.sha256").read_text().split()[0]
    app = work / "MusicWorkbench.app"
    with mounted(dmg, work / "baseline-mount", readonly=True) as volume:
        run(["ditto", volume / app.name, app])
    run(["codesign", "--verify", "--deep", "--strict", app])
    launcher = app / "Contents/MacOS/MusicWorkbench"
    run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=13.0", "-fobjc-arc", "-O2", BASE / "launcher.m",
         "-framework", "Foundation", "-framework", "AppKit", "-framework", "Security", "-o", launcher])
    run(["xattr", "-cr", app])
    run(["codesign", "--force", "--sign", "-", "--timestamp=none", app])
    return app


def main():
    assert os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("WORKBENCH_RUNNER_KIND") == "github-hosted"
    assert sys.platform == "darwin" and platform.machine() == "arm64" and platform.mac_ver()[0].split(".")[0] == "27"
    temp = Path(os.environ["RUNNER_TEMP"]).resolve()
    work = Path(tempfile.mkdtemp(prefix="launcher-debug-", dir=temp))
    reports = temp / "launcher-reports"
    reports.mkdir()
    source_run = os.environ.get("WORKBENCH_PROBE_RUN", "")
    if source_run and (not source_run.isascii() or not source_run.isdecimal()):
        raise ValueError("Expected a numeric run ID")
    result = {"debug_only": True, "runtime": source_run or "minimal Tk fixture", "source": os.environ["GITHUB_SHA"],
              "macOS": platform.mac_ver()[0], "disks": {}}
    try:
        candidate = rebuilt_outer(work, temp / "launcher-baseline") if source_run else inner_fixture(work)
        external = work / "external.sparseimage"
        run(["hdiutil", "create", "-size", "2g", "-type", "SPARSE", "-fs", "ExFAT", "-volname", "MWProbe", external])
        with mounted(external, work / "external-mount") as volume:
            for fs, parent in (("apfs", work / "系统盘 Applications"), ("exfat", volume / "外置盘 Applications")):
                parent.mkdir()
                app = parent / "MusicWorkbench.app"
                try:
                    run(["ditto", candidate, app])
                    assert filesystem(app) == fs
                    assert (parent.stat().st_dev == Path("/System/Volumes/Data").stat().st_dev) == (fs == "apfs")
                    run(["codesign", "--verify", "--deep", "--strict", app])
                    run(["lipo", app / "Contents/MacOS/MusicWorkbench", "-verify_arch", "arm64"])
                    gui = reports / (fs + "-gui.json")
                    env = {**os.environ, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "MUSIC_WORKBENCH_ROOT": str(work / ("state-" + fs))}
                    quit_result = verify_normal_quit(app, env, gui, reports / (fs + "-doctor.json"))
                    assert not (parent / "unexpected-second-gui.json").exists()
                    assert not gui.with_name(gui.stem + "-duplicate-launch.json").exists()
                    result["disks"][fs] = quit_result
                except Exception:
                    result["disks"][fs] = {"error": traceback.format_exc()}
                finally:
                    clean_install(app)
        if any("error" in record for record in result["disks"].values()):
            raise RuntimeError(json.dumps(result["disks"], ensure_ascii=False))
    finally:
        (reports / "debug-launcher.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
        if not (work / "external-mount").is_mount() and not (work / "baseline-mount").is_mount():
            shutil.rmtree(work)


if __name__ == "__main__":
    main()
