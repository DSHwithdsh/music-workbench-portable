"""Destructive only on a disposable GitHub Windows runner, never part of discovery."""

import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


def main():
    if not all(
        os.environ.get(k) == v
        for k, v in {
            "RUNNER_ENVIRONMENT": "github-hosted",
            "RUNNER_OS": "Windows",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_ACTIONS": "true",
            "GITHUB_REPOSITORY": "DSHwithdsh/music-workbench-portable",
            "GITHUB_REF": "refs/heads/dev/windows-0.4.3",
            "MW_DISPOSABLE_SERVICE": "yes",
        }.items()
    ):
        raise SystemExit("Only the opt-in hosted Windows job may install a service.")
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(root / p) for p in ("src", "extensions/navidrome")]
    import nd_service as svc
    import nd_release as rel
    from navidrome_server import Server

    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as temp:
        temp = Path(temp)
        app, data, vault = svc.layout()
        # Log only the names of MSI actions, never full MSI logs or account data.
        native_install = svc.checked_install

        def instrument(*args):
            import ctypes

            api = ctypes.WinDLL("msi")
            log = temp / ("qa-" + str(time.time_ns()) + ".txt")
            print("MSI begin", args[0].name)
            api.MsiEnableLogW(0x410, str(log), 2)
            try:
                native_install(*args)
            finally:
                api.MsiEnableLogW(0, None, 0)
                if log.is_file():
                    raw = log.read_bytes().replace(b"\x00", b"").decode("utf8", errors="ignore")
                    steps = re.findall(r"Action start [0-9:]+: ([a-zA-Z0-9_]+)\.", raw)
                    print("MSI last actions", steps[-10:])
                    print("MSI status registered", bool(svc.registry(svc.SERVICE)))

        svc.checked_install = instrument
        port = 23831
        music = temp / "曲库 Test & Music"
        music.mkdir()
        assert svc.probe(port, str(music))["mode"] == "new"
        print("PASS clean runner, local path and disk checks")
        packages = []
        for version in (rel.OLDER, rel.BASE):
            msi = rel.fetch(rel.release(version), temp, lambda: False, lambda p: None)
            rel.inspect_msi(msi, version)
            packages.append(msi)
        print("PASS two official MSI downloads, hashes and table checks")

        def guard():
            assert svc.registry(svc.SERVICE)
            assert svc.probe(port)["owned"]
            assert test.api("ping")["status"] == "ok"
            assert svc.digest(song) == original
            assert len(svc.user_ids(app)) == 1
            assert test.api("getPlaylists")["playlists"]["playlist"][0]["name"] == "QAList"
            assert test.api("getStarred2")["starred2"]["song"][0]["userRating"] == 4
            assert (app / "navidrome.ini").read_bytes() == ini
            assert (data / "navidrome.db").exists()

        svc.install(packages[0], port, music, rel.OLDER)
        try:
            test = Server(app / "Navidrome.exe", temp / "case")
            test.url = "http://127.0.0.1:" + str(port)
            assert svc.probe(port)["mode"] == "existing"
            assert svc.owned()["version"] == rel.OLDER
            assert svc.listeners(port) == [["127.0.0.1", str(port)]]
            with svc.exclusive():
                assert svc.elevated(["stop", str(port), "", "", rel.BASE]) == 36
            assert svc.service_status()[0] == 4
            assert svc.elevated(["lan", str(port), "", "", rel.BASE]) == 37
            print("PASS fresh local-only service, ownership and maintenance exclusion")
            try:
                svc.apply("lan", port)
            except ValueError:
                pass
            else:
                raise AssertionError("Missing initial admin guard")
            test.web(
                "/auth/createAdmin",
                {
                    "username": test.user,
                    "password": test.password,
                    "name": "QA",
                    "email": "qa@example.invalid",
                },
            )
            song = music / "测试 & Album.flac"
            subprocess.run(
                [
                    app / "ffmpeg.exe",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=duration=3",
                    "-metadata",
                    "title=Sample",
                    song,
                ],
                check=True,
                timeout=18,
                stdin=subprocess.DEVNULL,
            )
            original = svc.digest(song)
            ini = (app / "navidrome.ini").read_bytes()
            assert test.api("startScan")["status"] == "ok"
            for i in range(60):
                if test.api("search3", query="Sample").get("searchResult3", {}).get("song"):
                    break
                time.sleep(1)
            else:
                raise AssertionError("Service cannot read the fixture")
            sid = test.api("search3", query="Sample")["searchResult3"]["song"][0]["id"]
            for method, kw in (
                ("createPlaylist", dict(name="QAList", songId=sid)),
                ("star", dict(id=sid)),
                ("setRating", dict(id=sid, rating=4)),
            ):
                assert test.api(method, **kw)["status"] == "ok"
            guard()
            svc.apply("backup", port)
            assert list(vault.glob("snapshot-*/*.db"))
            guard()
            print("PASS admin, scan, synthetic FLAC, independent database backup")
            with patch.object(svc, "verify_new", side_effect=ValueError("QA post-install failure")) as fail:
                try:
                    svc.apply("upgrade", port, "", packages[1], rel.BASE)
                except svc.Restored:
                    fail.assert_called_once()
                else:
                    raise AssertionError("Missing rollback")
            guard()
            assert svc.owned()["version"] == rel.OLDER
            print("PASS real rollback after injected verification failure")
            svc.apply("stop", port)
            svc.apply("backup", port)
            assert svc.service_status()[0] == 1
            svc.apply("upgrade", port, "", packages[1], rel.BASE)
            assert svc.service_status()[0] == 1
            svc.apply("start", port)
            print("PASS backup and upgrade preserved the stopped state")
            guard()
            assert svc.owned()["version"] == rel.BASE
            print("PASS in-place official server upgrade and account/config/music retention")
            try:
                svc.apply("upgrade", port, "", packages[0], rel.OLDER)
            except ValueError:
                pass
            else:
                raise AssertionError("Unexpected server downgrade")
            svc.apply("stop", port)
            svc.apply("start", port)
            svc.apply("restart", port)
            guard()
            print("PASS restart and downgrade rejection")
            svc.apply("lan", port)
            rule = svc.owned()["rule"]
            assert svc.owned()["lan"]
            svc.run(
                r"WindowsPowerShell\v1.0\powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$r=Get-NetFirewallRule -DisplayName '" + rule + "';"
                "if (!$r -or $r.Profile -ne 'Private' -or ($r|Get-NetFirewallAddressFilter).RemoteAddress -ne 'LocalSubnet'){exit 1}",
            )
            svc.apply("local", port)
            assert not svc.owned()["lan"]
            svc.run(
                r"WindowsPowerShell\v1.0\powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "if(Get-NetFirewallRule -DisplayName '"
                + rule
                + "' -ErrorAction SilentlyContinue){exit 1}; exit 0",
            )
            print("PASS scoped firewall and return to local-only")
        finally:
            if svc.probe(port)["owned"]:
                svc.apply("remove", port)
                assert not svc.registry(svc.SERVICE)
                assert svc.digest(song) == original and (data / "navidrome.db").exists()
                assert list(vault.glob("snapshot-*/*.db"))
                assert svc.probe(port)["mode"] == "blocked"
                print("PASS uninstall preserved database, backup and music")


if __name__ == "__main__":
    main()
