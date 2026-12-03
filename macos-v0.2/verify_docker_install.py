"""Exercise the real installer on the disposable macOS 27 runner."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import mac_docker_setup as setup


FINDER_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
BASE_IMAGE = "docker.io/library/debian:13.2"


def verify_registry_tools(app, cli, entry, directory):
    env = setup.docker_env()
    helper_name = "docker-credential-desktop"
    helper = shutil.which(helper_name, path=env["PATH"])
    if helper is None or not Path(helper).resolve().is_relative_to(app.resolve()):
        raise RuntimeError("Workbench did not resolve Docker Desktop's own credential helper")
    helper_version = subprocess.check_output([helper_name, "version"], env=env, text=True,
                                             stdin=subprocess.DEVNULL, timeout=20).strip()
    if not helper_version:
        raise RuntimeError("Docker's credential helper did not return a version")

    # An explicit empty Hub entry prevents platform keychain autodetection.
    # The manifest request thus uses anonymous access even on a signed-in host.
    config = directory / "anonymous-config"
    config.mkdir()
    (config / "config.json").write_text(json.dumps({"auths": {"https://index.docker.io/v1/": {}}}), encoding="utf-8")
    env["DOCKER_CONFIG"] = str(config)
    env.pop("DOCKER_AUTH_CONFIG", None)
    manifest = subprocess.check_output(setup.docker_command(cli, "manifest", "inspect", BASE_IMAGE),
                                       env=env, text=True, timeout=90)
    entries = json.loads(manifest).get("manifests", [])
    digest = next((item["digest"] for item in entries if item.get("platform", {}).get("os") == "linux"
                   and item["platform"].get("architecture") == "arm64"), None)
    if not digest or not digest.startswith("sha256:"):
        raise RuntimeError(f"Expected an ARM64 descriptor in {BASE_IMAGE}")

    # The packaged app must supply the helper path itself.
    doctor_env = {**env, "PATH": FINDER_PATH, "MUSIC_WORKBENCH_ROOT": str(directory / "工作台")}
    doctor_file = directory / "frozen-doctor.json"
    subprocess.run([entry, "--doctor", doctor_file], env=doctor_env, check=True, timeout=180)
    probe = json.loads(doctor_file.read_text(encoding="utf-8")).get("docker_credential_helper", {})
    if probe.get("status") != "passed":
        raise RuntimeError("The installed Workbench app failed its real Docker credential helper probe")
    return {"credential_helper_path": str(Path(helper).resolve()), "credential_helper_version": helper_version,
            "base_image": BASE_IMAGE, "anonymous_arm64_manifest": digest, "frozen_helper_verified": True}


def verify():
    version = platform.mac_ver()[0]
    if version.split(".")[0] != "27" or platform.machine() != "arm64":
        raise RuntimeError("This acceptance check requires Apple Silicon and macOS 27.")
    # Match a Finder launch without CLI symlinks or shell profile settings.
    os.environ["PATH"] = FINDER_PATH
    report = {"macOS": version, "machine": platform.machine()}
    with tempfile.TemporaryDirectory(prefix="本地 安装包-") as folder:
        image = Path(folder) / "Docker.dmg"
        setup._download_dmg(image, print, None)
        report["official_checksum_verified"] = True
        report["dmg_bytes"] = image.stat().st_size
        if setup.find_desktop() is None:
            setup.install_desktop(installer_dmg=image, terminal=True)
            report["installation"] = "installed from selected local DMG"
        else:
            report["installation"] = "existing Docker Desktop reused"
    app = setup.find_desktop()
    if app is None:
        raise RuntimeError("Docker Desktop missing after installation")
    setup._verify_app(app)
    report["installed_signature_and_arm64_verified"] = True
    cli = app / "Contents/Resources/bin/docker"
    report["cli_version"] = subprocess.check_output([str(cli), "--version"], text=True).strip()
    runner = Path(os.environ["RUNNER_TEMP"])
    entry = Path(os.environ["WORKBENCH_TEST_APP"]) / "Contents/MacOS/MusicWorkbench"
    if not entry.resolve().is_relative_to("/Volumes"):
        raise RuntimeError("Expected the packaged Workbench on the separate test volume")
    report["workbench_volume_path"] = str(entry)
    with tempfile.TemporaryDirectory(prefix="凭据助手 验证-") as folder:
        report.update(verify_registry_tools(app, cli, entry, Path(folder)))
    setup._open_desktop(app)
    report["desktop_open_requested"] = True
    for _ in range(15):
        if setup.engine_ready(cli):
            report["engine_ready"] = True
            break
        time.sleep(2)
    else:
        report["engine_ready"] = False
    report["service_provisioned"] = False
    if report["engine_ready"]:
        env = {**os.environ, "MUSIC_WORKBENCH_ROOT": str(runner / "服务 验证")}
        subprocess.run([entry, "--service", "--setup"], env=env, check=True, timeout=600)
        report["service_provisioned"] = True
    return report


if __name__ == "__main__":
    result = verify()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    Path(sys.argv[1]).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
