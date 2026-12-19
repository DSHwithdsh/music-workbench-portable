"""Verify the unmodified 0.4.1 catalogue suites and the shared rules with no service."""
from pathlib import Path
import argparse
import json
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import reuse_rules as export  # noqa: E402

RUN = """import sys, unittest
sys.path.insert(0, sys.argv[1])

def offline(event, args):
    if event.startswith(("socket.connect", "socket.getaddrinfo", "subprocess.Popen",
                         "os.system", "os.posix_spawn", "urllib.Request")):
        raise RuntimeError("Offline tests only")

sys.addaudithook(offline)
suite = unittest.defaultTestLoader.loadTestsFromName("test_music_catalog")
assert suite.countTestCases() == 18
sys.exit(int(not unittest.TextTestRunner().run(suite).wasSuccessful()))
"""


def prepare(directory):
    # Run these suites separately so identical Python module names cannot mask version differences.
    for name in export.RELEASES:
        target = directory / name
        target.mkdir()
        modules = ["music_matching", "music_catalog", "test_music_catalog"]
        if name.startswith("windows"):
            modules.extend(["music_core", "freac_engine"])
        for filename in modules:
            obj = export.origin(name, filename)
            data = subprocess.check_output(["git", "show", obj], cwd=export.ROOT)
            (target / f"{filename}.py").write_bytes(data)
    (directory / "offline.py").write_text(RUN, encoding="utf-8")
    export.generate(directory / "portable")


def run(directory):
    for name in export.RELEASES:
        print("Unmodified tests", name, flush=True)
        subprocess.run([sys.executable, "-I", "-B", "offline.py", str(directory / name)],
                       cwd=directory, check=True)
    output = directory / "portable"
    manifest = json.loads((output / "origins.json").read_text(encoding="utf-8"))
    assert sum(len(manifest["modules"][k]["selected_lines"]) for k in export.PARTS) == 36
    subprocess.run([sys.executable, "-I", "-B", str(output / "verify.py")], cwd=directory, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", type=Path, help="new, external test directory for an offline guest")
    args = parser.parse_args()
    if args.prepare:
        root = args.prepare.resolve()
        if root == export.ROOT or export.ROOT in root.parents:
            parser.error("use an empty external directory")
        root.mkdir(parents=True, exist_ok=False)
        prepare(root)
    else:
        with tempfile.TemporaryDirectory() as test:
            prepare(Path(test))
            run(Path(test))
