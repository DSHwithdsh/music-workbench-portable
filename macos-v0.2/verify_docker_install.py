"""Exercise the real installer on the disposable macOS 27 runner."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
import mac_docker_setup as setup


def verify():
    version = platform.mac_ver()[0]
    if version.split(".")[0] != "27" or platform.machine() != "arm64":
        raise RuntimeError("This acceptance check requires Apple Silicon and macOS 27.")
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
        runner = Path(os.environ["RUNNER_TEMP"])
        entry = runner / "Applications/MusicWorkbench.app/Contents/MacOS/MusicWorkbench"
        env = {**os.environ, "MUSIC_WORKBENCH_ROOT": str(runner / "服务 验证")}
        subprocess.run([entry, "--service", "--setup"], env=env, check=True, timeout=600)
        report["service_provisioned"] = True
    return report


if __name__ == "__main__":
    result = verify()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    Path(sys.argv[1]).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
