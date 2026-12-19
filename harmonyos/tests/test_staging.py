"""Check the external-volume build script using disposable directories, before any SDK command."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

script = Path(__file__).resolve().parents[1] / "tools/build.sh"
with tempfile.TemporaryDirectory() as td:
    root = Path(td).resolve()
    sdk = root / "sdk/default"
    sdk.mkdir(parents=True)
    (sdk / "sdk-pkg.json").write_text("{}")
    src = root / "source"
    (src / "tools").mkdir(parents=True)
    shutil.copyfile(script, src / "tools/build.sh")
    (src / "tools/prepare.py").write_text("raise SystemExit(47)\n")  # End right after rsync.
    profile = src / "build-profile.json5"
    profile.write_text("{}")
    (src / "example.p12").touch()
    (src / "local.properties").touch()

    def build(where, code, source=src):
        env = dict(os.environ, MWB_BUILD_ROOT=str(where), DEVECO_SDK_HOME=str(sdk.parent))
        result = subprocess.run(["bash", str(source / "tools/build.sh")], env=env, capture_output=True, text=True)
        assert result.returncode == code, (result.returncode, result.stderr)

    build(src / "sub", 2)
    other = root / "other"
    other.mkdir()
    keep = other / "keep"
    keep.write_text("retained")
    location = root / "cache"
    location.mkdir()
    stage = location / "project"
    stage.symlink_to(other)
    build(location, 2)
    stage.unlink()
    stage.mkdir()
    (stage / "unrelated").write_text("retained")
    build(location, 2)
    assert (stage / "unrelated").read_text() == "retained"
    (stage / ".mwb-staged").symlink_to(keep)
    build(location, 2)
    assert keep.read_text() == "retained"

    clean = root / "build"
    for key in ['"signingConfigs": []', "signingConfig: 'local'", "'signingConfigs' : []"]:
        profile.write_text("{" + key + "}")
        build(clean, 2)
        assert not clean.exists()
    profile.write_text("{}")
    build(clean, 47)
    copy = clean / "project"
    assert (copy / "build-profile.json5").exists()
    assert not (copy / "example.p12").exists() and not (copy / "local.properties").exists()
    build(clean, 2, copy)
    (copy / "stale").touch()
    build(clean, 47)
    assert not (copy / "stale").exists()
print("PASS external staging · symlink and overlap rejection · signing exclusion · dedicated repeat build")
