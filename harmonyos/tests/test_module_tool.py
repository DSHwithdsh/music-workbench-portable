"""Offline safety checks for the development-only, single-module HDC tool."""
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
import io
import hashlib
import tempfile
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import navidrome_module as tool  # noqa: E402


def check(action, *, present=True, pid="", support=True, changes=True, devices="test\n",
          selected=None, version="0.1.0", accepted=True, remove=False, result=None):
    installed = present
    commands = []
    uninstalls = []
    expected = ["shell", "bm", "uninstall", "-n", tool.BUNDLE, "-m", "navidrome"]

    def call(command, **kwargs):
        nonlocal installed
        assert command[:3] == ["hdc", "-t", "test"]
        command = command[3:]
        commands.append(command)
        output = ""
        if command == ["shell", "bm", "dump", "-n", tool.BUNDLE]:
            modules = ["entry", "navidrome"] if installed else ["entry"]
            output = "header\n" + json.dumps(dict(name=tool.BUNDLE, entryModuleName="entry", versionName=version,
                versionCode=10000, applicationInfo={"debug": False}, unrelated="must not be printed",
                hapModuleInfos=[{"moduleName": name} for name in modules]))
        elif command == ["shell", "pidof", tool.BUNDLE]:
            output = pid
        elif command == ["shell", "bm", "uninstall", "-h"]:
            output = "--module-name" if support else ""
        else:
            assert command == expected, command
            uninstalls.append(command)
            if changes:
                installed = False
        return subprocess.CompletedProcess(command, 0, stdout=output)

    cli = ["navidrome_module.py"] + (["--device", selected] if selected else []) + [action]
    stream = io.StringIO()
    with patch.object(sys, 'argv', cli), patch.object(tool.shutil, 'which', return_value='hdc'), \
            patch.object(tool.subprocess, 'check_output', return_value=devices), \
            patch.object(tool.subprocess, 'run', side_effect=call), redirect_stdout(stream):
        try:
            tool.main()
        except SystemExit as exc:
            assert not accepted and "must not be printed" not in str(exc), exc
        else:
            assert accepted and "must not be printed" not in stream.getvalue()
    assert uninstalls == ([expected] if remove else [])
    if result is not None:
        assert result in stream.getvalue()
    if len(devices.splitlines()) > 1 and not selected:
        assert not commands


with tempfile.TemporaryDirectory() as work:
    files = Path(work)
    release, debug = files / "test-a.hsp", files / "test-b.hsp"
    release.write_bytes(b"A" * 80000)
    debug.write_bytes(b"B" * 80000)
    sums = files / "SHA256SUMS"
    tool.check_kit_file(release, False, sums)  # fresh source build, no kit inventory
    inventory = "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {mode}/navidrome-default.hsp\n"
                        for path, mode in [(release, "release"), (debug, "debug")])
    sums.write_text(inventory)
    tool.check_kit_file(release, False, sums)
    tool.check_kit_file(debug, True, sums)
    changed = files / "test-c.hsp"
    changed.write_bytes(b"A" * 79999 + b"B")
    for file, contents in [(changed, inventory), (debug, inventory), (release, inventory * 2), (release, "")]:
        sums.write_text(contents)
        try:
            tool.check_kit_file(file, False, sums)
        except ValueError:
            pass
        else:
            raise AssertionError("unexpected input accepted by kit tool")

check("status", result="已安装")
check("remove", devices="[Empty]\n", accepted=False)
check("remove", devices="test\nanother\n", accepted=False)
check("remove", selected="missing", accepted=False)
check("remove", version="0.2.0", accepted=False)
check("remove", pid="1284", accepted=False)
check("remove", support=False, accepted=False)
check("remove", present=False, result="未安装")
check("remove", devices="test\nanother\n", selected="test", remove=True, result="未安装")
check("remove", changes=False, remove=True, accepted=False)
print("PASS HDC module selection, active process, supported syntax and no whole-app fallback")
