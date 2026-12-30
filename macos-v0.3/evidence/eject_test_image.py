"""Eject an image attached under RUNNER_TEMP. Never force an unmount."""
import os
from pathlib import Path
import sys


def main():
    if (len(sys.argv) != 2 or sys.platform != "darwin"
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.getenv("GITHUB_ACTIONS") != "true" or not os.getenv("RUNNER_TEMP")):
        raise SystemExit("Expected a disposable Mac and one mounted test image")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    original = Path(sys.argv[1])
    mount = original.resolve(strict=True)
    if original.is_symlink() or root not in mount.parents or not mount.is_mount():
        raise SystemExit("Expected an image mounted inside the job temporary directory")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from build_macos import detach_test_image

    # Disk Arbitration may briefly keep a volume busy after ditto exits.
    # The builder retries only while this path remains an active mount.
    detach_test_image(mount)
    if mount.is_mount():
        raise SystemExit("Test image is still mounted")
    print("Ejected the temporary test image", mount.name)


if __name__ == "__main__":
    main()
