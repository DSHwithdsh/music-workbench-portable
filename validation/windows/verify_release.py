"""Exercise a Windows ZIP, an actual Inno upgrade, and both installed executables in a new workspace."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packaging/windows"))
sys.path.insert(0, str(ROOT / "src"))
from build_installer import manifest_files
from build_portable import sha256
from app_updater import APP_VERSION

PREVIOUS_HASH = "cdfae4babc8e1ea07856a52fede7a43a915f31a2bb121ace61d55e4fa5879bd2"
REQUIRED_TESTS = ("test_wsl_denial_never_offers_feature_installation",
                  "test_platform_feed_and_staggered_releases",
                  "test_translation_described_frames_back_cover_and_pcm_survive_edit",
                  "test_automatic_matching_keeps_translation_only_and_timed_id3_frames",
                  "test_resolve_lrc_conflicts",
                  "test_late_lyric_conflict_rolls_back_track_without_overwriting",
                  "test_unrelated_receipt_cannot_be_restored",
                  "test_orphan_receipt_and_exclusive_publication",
                  "test_silent_child_times_out_and_next_command_runs",
                  "test_unexpected_probe_failure_is_not_a_missing_component",
                  "test_automatic_completion_preserves_raw_tags_and_all_covers",
                  "test_automatic_completion_respects_wav_info_with_no_id3",
                  "test_edit_during_tag_read_is_preserved",
                  "test_only_matching_sections_and_version_are_shown",
                  "test_close_mute_and_reenable_across_versions")


def run(command, directory, env, log, timeout):
    with log.open("wb") as stream:
        result = subprocess.run(command, env=env, cwd=directory, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{Path(command[0]).name} exited with {result.returncode}. See {log}")


def test_summary(log):
    executed = re.findall(r"^Ran (\d+) tests? in ", log, re.MULTILINE)
    assert len(executed) == 1 and re.search(r"^OK(?: \(skipped=\d+\))?\s*$", log, re.MULTILINE)
    for name in REQUIRED_TESTS:
        assert re.search(r"^" + name + r" [^\n]*\.\.\. ok\s*$", log, re.MULTILINE), name
    skipped = re.findall(r"^(test_\w+) [^\n]*\.\.\. skipped ", log, re.MULTILINE)
    return {"run": int(executed[0]), "skipped": skipped}


def variant(path, work, previous, env):
    from normal_launch import check as check_normal_launch
    from release_notice import platform_notes

    entries = manifest_files(path)
    workspace = work / "reports"
    workspace.mkdir(parents=True)
    packaged = json.loads((path / "BUILD-INFO.json").read_text(encoding="utf-8"))
    sources = {p.name: sha256(p) for p in (ROOT / "src").glob("*.py")}
    assert packaged["version"] == APP_VERSION and sources == packaged["source_sha256"]
    assert all(sources[name] == sha256(path / "source" / name) for name in sources)
    name = f"CHANGELOG-v{APP_VERSION}.md"
    notes = platform_notes((ROOT / name).read_text(encoding="utf-8-sig"), APP_VERSION, "win32")
    quiet = {**env, "MUSIC_WORKBENCH_ROOT": str(path), "PATH": str(Path(os.environ["SystemRoot"]) / "System32")}
    assert notes and (path / "_internal" / name).read_bytes() == (path / "更新日志.md").read_bytes() == (notes + "\n").encode("utf-8")
    exe = path / "MusicWorkbench.exe"
    reports = {}
    for flag in ("gui-smoke", "self-test", "tag-self-test"):
        target = workspace / (flag + ".json")
        run([exe, "--" + flag, target], path, quiet, workspace / (flag + ".log"), 600)
        reports[flag] = json.loads(target.read_text(encoding="utf-8"))
    gui = reports["gui-smoke"]
    assert gui["bundled"] and gui["changelog_visible"] and not gui["tk_callback_errors"]
    assert gui["changelog_text"] == re.sub(r"^#{1,3} ", "", notes, flags=re.MULTILINE)
    assert reports["self-test"]["python_bundled"] and len(reports["self-test"]["results"]) == 2
    tags = reports["tag-self-test"]
    assert tags["frozen"] and tags["success"]
    return {"manifest_files": len(entries), "source_files": len(sources), "gui_pages": gui["pages"],
            "codec_outputs": len(reports["self-test"]["results"]), "frozen_tests": test_summary(tags["output"]),
            "normal_launch": check_normal_launch(exe, workspace / "isolated-user", previous, APP_VERSION, quiet)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", type=Path, required=True, help="Current portable ZIP, with .zip.sha256 beside it")
    parser.add_argument("--setup", type=Path, required=True, help="Current installer, with .exe.sha256 beside it")
    parser.add_argument("--previous-setup", type=Path, required=True)
    parser.add_argument("--previous-version", default="0.3.4")
    parser.add_argument("--previous-sha256", default=PREVIOUS_HASH)
    parser.add_argument("--output", type=Path, required=True, help="New, disposable directory for both installations")
    args = parser.parse_args()
    if sys.platform != "win32" or not __debug__:
        parser.error("Use Windows Python with assertions enabled")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.previous_version) or args.previous_version == APP_VERSION:
        parser.error("Specify a different, numeric three-part previous version")
    setup, archive, old, out = (p.resolve() for p in (args.setup, args.zip, args.previous_setup, args.output))
    if sha256(old) != args.previous_sha256.lower():
        parser.error("Previous installer checksum mismatch")
    artifacts = {}
    for asset in (setup, archive):
        digest = sha256(asset)
        if asset.with_suffix(asset.suffix + ".sha256").read_text(encoding="utf-8-sig").split() != [digest, asset.name]:
            parser.error(f"Checksum mismatch: {asset.name}")
        artifacts[asset.name] = {"bytes": asset.stat().st_size, "sha256": digest}
    out.mkdir(parents=True, exist_ok=False)
    temp = out / "temp"
    temp.mkdir()
    env = {**os.environ, "TMP": str(temp), "TEMP": str(temp), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "MUSIC_WORKBENCH_CRED_DIR": str(temp / "profile")}
    env.pop("MW_TEST_WSL_DISTRO", None)
    installed = out / "验收 安装升级"
    switches = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/PORTABLE=1", "/DIR=" + str(installed)]
    run([old, *switches], out, env, out / "install-previous.log", 300)
    marker = installed / ".music-workbench-installer"
    assert marker.read_text().strip() == args.previous_version
    seen = installed / ".release-notices" / (args.previous_version + ".seen")
    seen.parent.mkdir()
    seen.touch()
    config = installed / "settings.json"
    config.write_bytes(b'{"remember_service_credentials":false,"auto_open_service_on_startup":false}')
    saved = sha256(config)
    run([setup, *switches, "/LOG=" + str(out / "upgrade.log")], out, env, out / "install-current.log", 300)
    assert marker.read_text().strip() == APP_VERSION and sha256(config) == saved and seen.exists()
    assert not seen.with_name(APP_VERSION + ".seen").exists()
    extracted = out / "验收 便携副本"
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.testzip() is None
        bundle.extractall(extracted)
    portable = extracted / "MusicWorkbench"
    variants = {key: variant(app, out / key, args.previous_version, env)
                for key, app in (("installer", installed), ("portable", portable))}
    source_log = out / "source-tests.log"
    run([sys.executable, "-m", "unittest", "discover", "-v"], ROOT / "src",
        {**env, "MUSIC_WORKBENCH_ROOT": str(portable)}, source_log, 900)
    report = {"version": APP_VERSION, "upgrade_from": args.previous_version, "archives": artifacts,
              "settings_preserved": True, "variants": variants, "source_tests": test_summary(source_log.read_text(encoding="utf-8"))}
    target = out / "validation-windows.json"
    target.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(target)


if __name__ == "__main__":
    main()
