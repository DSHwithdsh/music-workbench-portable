"""Exercise Foundation Trash only on a disposable GitHub-hosted Mac."""
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid
import wave


def main():
    if (os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("MW_RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("RUNNER_OS") != "macOS"):
        raise SystemExit("Requires a disposable GitHub-hosted Mac")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from music_library_ui import _file_identity, _move_to_trash

    with tempfile.TemporaryDirectory(dir=Path.home()) as tmp:
        root = Path(tmp).resolve()
        source = root / ("测试 ' " + uuid.uuid4().hex + ".wav")
        with wave.open(str(source), "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", ""))
            audio.writeframes(bytes(16000))
        side = source.with_suffix(".lrc")
        side.write_text("fixture")
        expected = _file_identity(source)
        staged = root / "replacement.wav"
        staged.write_bytes(source.read_bytes())
        staged.replace(source)
        try:
            _move_to_trash(expected)
        except OSError as error:
            assert "更改" in str(error)
        else:
            raise AssertionError("Replaced file moved")
        destination = Path(_move_to_trash(_file_identity(source)))
        assert not source.exists() and destination.name == source.name and destination.parent != root
        assert side.read_text() == "fixture"
    report = dict(status="passed", real_trash=True, rejected_replacement=True, sidecar_preserved=True)
    Path("build/reports/trash.json").write_text(json.dumps(report, indent=2))
    print("PASS Foundation Trash, replacement guard and untouched lyrics")


if __name__ == "__main__":
    main()
