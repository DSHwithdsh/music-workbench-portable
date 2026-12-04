"""Collect page-level evidence after a combined preview failure."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    output = Path(sys.argv[1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    failed = False
    # Each process owns its Tk/AppKit event loop and its own diagnostic data.
    # Run in order because the macOS runner has one desktop and one clipboard.
    for page in ("queue", "tags", "library", "forms", "window_restore"):
        report = output / f"probe-{page}.json"
        log = output / f"probe-{page}.log"
        report.unlink(missing_ok=True)
        env = {**os.environ, "MUSIC_WORKBENCH_ROOT": str(Path(os.environ["MUSIC_WORKBENCH_ROOT"]) / page)}
        command = [sys.executable, "-c",
                   "import sys; from mac_ui_acceptance import run_gui_smoke; run_gui_smoke(sys.argv[1], sys.argv[2])",
                   str(report), page]
        with log.open("w", encoding="utf-8") as stream:
            try:
                code = subprocess.run(command, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=95).returncode
            except subprocess.TimeoutExpired:
                code = 124
        if not report.is_file():
            # A native abort or timeout can occur before Python can write its report.
            report.write_text(json.dumps({"probe_page": page, "status": "process ended without a report",
                                          "exit_code": code, "log": log.name}) + "\n", encoding="utf-8")
            failed = True
        failed |= code != 0
        print(f"{page}: exit={code}, report={report.name}", flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
