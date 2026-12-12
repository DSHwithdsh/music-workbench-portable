"""Play synthetic WAV and decoded Opus through the real macOS audio device."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import time

from music_library import AudioPreviewPlayer


def verify(ffmpeg, source):
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=2", "-af", "volume=0.1", source], check=True)
    player = AudioPreviewPlayer(ffmpeg)
    try:
        player.play(source)
        time.sleep(0.3)
        player.pause()
        if player.status() != "paused":
            raise RuntimeError("afplay did not remain active for pause")
        player.resume()
        start = time.monotonic()
        while player.status() == "playing":
            if time.monotonic() - start > 10:
                raise TimeoutError("Playback did not finish")
            time.sleep(0.05)
        if player.source is not None or player.temp is not None or time.monotonic() - start < 1:
            raise RuntimeError("Unexpected playback duration, fallback or incomplete cleanup")
        return {"format": source.suffix, "pause_resume": True, "finished": True}
    finally:
        player.stop()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps([verify(sys.argv[1], Path(folder) / ("合成 试听." + ext))
                          for ext in ("wav", "opus")], ensure_ascii=False))
