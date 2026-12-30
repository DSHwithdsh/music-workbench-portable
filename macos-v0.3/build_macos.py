"""Run on Apple Silicon macOS to build/test/sign an app and create its DMG."""
from pathlib import Path
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import uuid

BASE = Path(__file__).resolve().parent
RES = BASE / "resources"
APP_NAME = "MusicWorkbench"
DMG_SHA = "22e29d73bdaf6dcb851a03bfe344028e38457c85b21e7378ffac8625a8ed4f12"
DOWNLOADS = BASE / "downloads"

VERSION = "0.4.1"
BUILD_NUMBER = "401.1"
CHANGELOG = BASE.parent / f"CHANGELOG-v{VERSION}.md"


def run(args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_glass_bridge():
    binary = RES / "native/libWorkbenchGlass.dylib"
    binary.parent.mkdir(parents=True, exist_ok=True)
    run(["xcrun", "--sdk", "macosx", "clang", "-dynamiclib", "-arch", "arm64", "-mmacosx-version-min=13.0",
         "-fobjc-arc", "-O2", "-install_name", "@rpath/libWorkbenchGlass.dylib", BASE / "native_glass.m",
         BASE / "native_symbols.m", "-framework", "Cocoa", "-framework", "QuartzCore", "-framework", "CoreGraphics", "-o", binary])
    run(["lipo", binary, "-verify_arch", "arm64"])
    run(["codesign", "--force", "--sign", "-", "--timestamp=none", binary])
    return binary


def prepare_freac():
    image = DOWNLOADS / "freac-1.1.7-macos11.dmg"
    if not image.exists():
        DOWNLOADS.mkdir(exist_ok=True)
        urllib.request.urlretrieve("https://github.com/enzo1982/freac/releases/download/v1.1.7/freac-1.1.7-macos11.dmg", image)
    if sha(image) != DMG_SHA:
        raise ValueError("fre:ac DMG checksum mismatch")
    data = plistlib.loads(subprocess.check_output(["hdiutil", "attach", "-readonly", "-nobrowse", "-plist", str(image)]))
    mounts = [Path(e["mount-point"]) for e in data["system-entities"] if "mount-point" in e]
    try:
        apps = [path for mount in mounts for path in mount.glob("*.app") if (path / "Contents/MacOS/freaccmd").is_file()]
        if len(apps) != 1:
            raise RuntimeError("Expected one freac.app with CLI on DMG")
        destination = RES / "tools/freac.app"
        run(["ditto", apps[0], destination])
        return destination
    finally:
        for mount in mounts:
            run(["hdiutil", "detach", mount])


def executable_paths():
    paths = {}
    for name in ("ffmpeg", "MP4Box"):
        path = Path(shutil.which(name) or "/opt/homebrew/bin/" + name)
        if not path.is_file():
            raise RuntimeError("Missing build prerequisite: " + str(path))
        paths[name] = path
        run(["lipo", path, "-verify_arch", "arm64"])
    run(["lipo", RES / "tools/amdl/downloader", "-verify_arch", "arm64"])
    return paths


def install_fdk(freac_app):
    archive = BASE / "licenses/fdk-aac-2.0.3.tar.gz"
    if not archive.is_file():
        urllib.request.urlretrieve("https://codeload.github.com/mstorsjo/fdk-aac/tar.gz/refs/tags/v2.0.3", archive)
    if sha(archive) != "e25671cd96b10bad896aa42ab91a695a9e573395262baed4e4a2ff178d6a3a78":
        raise ValueError("FDK AAC source checksum mismatch")
    source_dir = BASE / "build/fdk-source"
    with tarfile.open(archive) as tar:
        tar.extractall(source_dir, filter="data")
    project = source_dir / "fdk-aac-2.0.3"
    build_dir = BASE / "build/fdk-build"
    run(["cmake", "-S", project, "-B", build_dir, "-DCMAKE_OSX_ARCHITECTURES=arm64",
         "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=ON", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"])
    run(["cmake", "--build", build_dir, "--parallel", "3"])
    codec = freac_app / "Contents/Resources/codecs/fdk-aac.dylib"
    shutil.copy2(build_dir / "libfdk-aac.dylib", codec)
    codec.chmod(0o755)
    run(["lipo", codec, "-verify_arch", "arm64"])
    run(["install_name_tool", "-id", "@loader_path/fdk-aac.dylib", codec])
    run(["codesign", "--force", "--sign", "-", codec])
    run(["codesign", "--force", "--deep", "--sign", "-", freac_app])
    shutil.copy2(project / "NOTICE", BASE / "licenses/fdk-aac-NOTICE.txt")


def package_portable_app(app):
    # PyInstaller and the embedded frameworks use POSIX links. Keep their signed
    # layout on a Mac-format image; only regular files travel on the user's disk.
    with tempfile.TemporaryDirectory(dir=BASE / "build", prefix="runtime-stage-") as temp:
        inner = Path(temp) / app.name
        app.rename(inner)
        contents = app / "Contents"
        tools = contents / "MacOS"
        resources = contents / "Resources"
        tools.mkdir(parents=True)
        resources.mkdir()
        info = plistlib.loads((inner / "Contents/Info.plist").read_bytes())
        signing = run(["codesign", "--display", "--verbose=4", "--arch", "arm64", inner],
                      capture_output=True, text=True).stderr
        match = re.search(r"^CDHash=([0-9a-fA-F]{40})$", signing, re.MULTILINE)
        if not match:
            raise RuntimeError("Missing ARM64 CodeDirectory hash for the signed runtime")
        info["MusicWorkbenchRuntimeCDHash"] = match[1].lower()
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        icon = Path(info["CFBundleIconFile"])
        if not icon.suffix:
            icon = icon.with_suffix(".icns")
        if icon.name != str(icon):
            raise ValueError("Unexpected icon location in generated app")
        shutil.copyfile(inner / "Contents/Resources" / icon, resources / icon)
        pkg = inner / "Contents/PkgInfo"
        if pkg.is_file():
            shutil.copyfile(pkg, contents / "PkgInfo")
        run(["hdiutil", "create", "-fs", "HFS+", "-volname", "MusicWorkbench Runtime",
             "-srcfolder", temp, "-format", "UDZO", resources / "WorkbenchRuntime.dmg"])
        helper = tools / "UpdateHelper"
        run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=13.0", "-fobjc-arc", "-O2",
             BASE / "native_update.m", "-framework", "Foundation", "-o", helper])
        run(["codesign", "--force", "--sign", "-", "--timestamp=none", helper])
        launcher = tools / APP_NAME
        run(["xcrun", "clang", "-arch", "arm64", "-mmacosx-version-min=13.0", "-fobjc-arc", "-O2",
             BASE / "launcher.m", "-framework", "Foundation", "-framework", "AppKit", "-framework", "Security",
             "-o", launcher])
        run(["lipo", launcher, "-verify_arch", "arm64"])
        # Strip build-host metadata (including hdiutil's FinderInfo) from this
        # newly generated outer bundle before signing its ordinary files.
        run(["/usr/bin/xattr", "-cr", app])
        run(["codesign", "--force", "--sign", "-", "--timestamp=none", app])
        run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])
        for item in app.rglob("*"):
            if item.is_symlink() or not (item.is_file() or item.is_dir()):
                raise RuntimeError("Non-portable item in outer app: " + str(item))


def detach_test_image(mount):
    # The last launcher may still be ejecting its inner image.
    deadline = time.monotonic() + 60
    while True:
        result = subprocess.run(["hdiutil", "detach", str(mount)], capture_output=True, text=True,
                                env={**os.environ, "LC_ALL": "C"})
        if result.returncode == 0:
            return
        # Disk Arbitration can localize "resource busy" even with LC_ALL=C.
        # Retry only while this staging directory is still a mount point.
        if time.monotonic() >= deadline or not Path(mount).is_mount():
            raise RuntimeError("Cannot eject test volume: " + result.stdout + result.stderr)
        time.sleep(1)


def mac_changelog():
    # Package the same platform section for both the dialog and the DMG.
    sys.path.insert(0, str(BASE / "src"))
    try:
        from release_notice import platform_notes
        notes = platform_notes(CHANGELOG.read_text(encoding="utf-8-sig"), VERSION, "darwin")
    finally:
        sys.path.pop(0)
    if not notes or "## Apple Silicon Mac" not in notes:
        raise ValueError("Missing Mac release notes")
    path = BASE / "build/notes" / CHANGELOG.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(notes + "\n", encoding="utf-8")
    return path


def freeze_app(glass, freac_app, tools, *, python=sys.executable, extra_args=(), candidate=False):
    command = [python, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
               "--target-architecture", "arm64", "--name", APP_NAME, "--osx-bundle-identifier", "io.github.dshwithdsh.musicworkbench",
               "--distpath", str(BASE / "dist"), "--workpath", str(BASE / "build/pyinstaller"), "--specpath", str(BASE / "build"),
               "--hidden-import", "tarfile", "--hidden-import", "ipaddress", "--hidden-import", "tomllib",
               "--hidden-import", "fcntl", "--hidden-import", "plistlib", "--hidden-import", "sqlite3", "--hidden-import", "secrets", "--copy-metadata", "cryptography",
               "--collect-submodules", "mutagen", "--copy-metadata", "mutagen", "--codesign-identity", "-"]
    command += list(extra_args)
    for name, path in tools.items():
        command += ["--add-binary", str(path) + ":tools/bin"]
    command += ["--add-binary", str(glass) + ":native",
                "--add-binary", str(RES / "tools/amdl/downloader") + ":tools/amdl",
                "--add-data", str(RES / "tools/amdl/config.yaml") + ":defaults",
                "--add-data", str(RES / "service") + ":service",
                "--add-data", str(mac_changelog()) + ":.",
                "--add-data", str(BASE / "licenses") + ":licenses", str(BASE / "src/mac_entry.py")]
    run(command, cwd=BASE)
    app = BASE / "dist" / (APP_NAME + ".app")
    plist_path = app / "Contents/Info.plist"
    info = plistlib.loads(plist_path.read_bytes())
    info.update(CFBundleVersion=BUILD_NUMBER, CFBundleShortVersionString=VERSION, MusicWorkbenchRuntimeID=str(uuid.uuid4()),
                NSHighResolutionCapable=True)
    if candidate:
        info["MusicWorkbenchBuildChannel"] = "local-candidate"
    plist_path.write_bytes(plistlib.dumps(info))
    helpers = app / "Contents/Helpers"
    helpers.mkdir(exist_ok=True)
    run(["ditto", freac_app, helpers / "freac.app"])
    run(["codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", app])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app])
    # Reject accidentally retained Homebrew load paths. System /usr/lib paths are fine.
    for path in (app / "Contents").rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as stream:
            magic = stream.read(4)
        if magic not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
            continue
        commands = subprocess.check_output(["otool", "-l", str(path)], text=True)
        command = ""
        for raw in commands.splitlines():
            line = raw.strip()
            if line.startswith("cmd "):
                command = line[4:]
            elif command in {"LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB", "LC_REEXPORT_DYLIB",
                             "LC_LAZY_LOAD_DYLIB", "LC_LOAD_UPWARD_DYLIB"}:
                if line.startswith(("name /opt/homebrew/", "name /usr/local/")):
                    raise RuntimeError("Unbundled dependency: " + str(path) + "\n" + line)
    return app


def main():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise SystemExit("This build must run on native Apple Silicon macOS; Windows cannot freeze the Mac Python runtime.")
    # Official builds only use the originals restored from the pinned BuildKit.
    # Signed tool bytes recovered from a published DMG belong to the separate
    # candidate recipe, never to the raw BuildKit provenance chain.
    from restore_release_inputs import INPUTS
    for name, expected in INPUTS.items():
        if not (BASE / name).is_file() or sha(BASE / name) != expected:
            raise RuntimeError("Restore the pinned BuildKit input: " + name)
    from build_extension import build as build_extension
    build_extension(BASE / "dist")
    glass = build_glass_bridge()
    freac_app = prepare_freac()
    install_fdk(freac_app)
    tools = executable_paths()
    run(["lipo", freac_app / "Contents/MacOS/freaccmd", "-verify_arch", "arm64"])
    env = os.environ.copy()
    env["MUSIC_WORKBENCH_FFMPEG"] = str(tools["ffmpeg"])
    env["MUSIC_WORKBENCH_MP4BOX"] = str(tools["MP4Box"])
    env["MUSIC_WORKBENCH_ROOT"] = str(BASE / "build/source-test-state")
    reports = BASE / "build/reports"
    reports.mkdir(parents=True, exist_ok=True)
    run([sys.executable, BASE / "src/mac_entry.py", "--doctor", reports / "source-doctor.json"], env=env)
    run([sys.executable, BASE / "src/mac_entry.py", "--offline-self-test", reports / "offline-tests.json"], env=env)
    run([sys.executable, BASE / "src/mac_entry.py", "--self-test", reports / "source-tests.json"], env=env)
    app = freeze_app(glass, freac_app, tools)
    package_portable_app(app)
    bundled_env = os.environ.copy()
    for name in ("MUSIC_WORKBENCH_FFMPEG", "MUSIC_WORKBENCH_MP4BOX", "MUSIC_WORKBENCH_FREAC", "PYTHONPATH"):
        bundled_env.pop(name, None)
    bundled_env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    bundled_env["MUSIC_WORKBENCH_ROOT"] = str(BASE / "build/frozen-test-state")
    executable = app / "Contents/MacOS" / APP_NAME
    for mode in ("doctor", "self-test", "gui-smoke"):
        run([executable, "--" + mode, reports / ("frozen-" + mode + ".json")], env=bundled_env)
    stage = BASE / "build" / ("dmg-stage-" + uuid.uuid4().hex[:10])
    stage.mkdir()
    run(["ditto", app, stage / app.name])
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", stage / app.name])
    if not (stage / "Applications").exists():
        (stage / "Applications").symlink_to("/Applications", target_is_directory=True)
    shutil.copy2(BASE / "Mac安装说明.txt", stage / "Mac安装说明.txt")
    shutil.copy2(BASE / "Mac使用说明.txt", stage / "Mac使用说明.txt")
    changelog = mac_changelog()
    shutil.copy2(changelog, stage / "更新日志.md")
    disk = BASE / f"dist/MusicWorkbench-{VERSION}-arm64.dmg"
    run(["hdiutil", "create", "-volname", f"MusicWorkbench v{VERSION}", "-srcfolder", stage, "-ov", "-format", "UDZO", disk])
    mount = BASE / "build" / ("mounted-" + uuid.uuid4().hex[:10])
    mount.mkdir()
    run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, disk])
    try:
        installed = mount / app.name
        assert (mount / "更新日志.md").read_bytes() == changelog.read_bytes()
        run(["codesign", "--verify", "--deep", "--strict", installed])
        entry = installed / "Contents/MacOS" / APP_NAME
        run(["lipo", entry, "-verify_arch", "arm64"])
        bundled_env["MUSIC_WORKBENCH_ROOT"] = str(BASE / "build/mounted-test-state")
        run([entry, "--gui-smoke", reports / "mounted-gui.json"], env=bundled_env)
        run([entry, "--doctor", reports / "mounted-tools.json"], env=bundled_env)
    finally:
        detach_test_image(mount)
    disk.with_suffix(".dmg.sha256").write_text(sha(disk) + "  " + disk.name + "\n", encoding="ascii")
    print("Built and tested on " + platform.platform() + ": " + str(disk))


if __name__ == "__main__":
    main()
