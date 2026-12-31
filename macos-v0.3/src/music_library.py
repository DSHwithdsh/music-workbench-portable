"""Local metadata index and Apple Silicon audio preview."""
import signal
import os
from pathlib import Path
import subprocess
import tempfile

from music_tags import SUPPORTED, first, mutagen, read_audio_fields


def quality_badge(fmt, sample_rate, bit_depth):
    if fmt in ("ALAC", "FLAC", "WavPack", "WAV"):
        if bit_depth > 16 or sample_rate > 48000:
            return "Hi-Res Lossless"
        return "WAV" if fmt == "WAV" else "Lossless"
    return fmt


def scan_music_library(root_dir, *, cancel=None):
    tracks = []
    for folder, dirs, files in os.walk(root_dir):
        if cancel is not None and cancel.is_set():
            return tracks
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "tag-backups"
                         and not os.path.islink(os.path.join(folder, d)) and not os.path.isjunction(os.path.join(folder, d)))
        for name in sorted(files):
            if cancel is not None and cancel.is_set():
                return tracks
            path = Path(folder, name)
            if name.startswith(".") or path.suffix.lower() not in SUPPORTED or path.is_symlink():
                continue
            try:
                audio = mutagen.File(path)
                if audio is None or audio.info.length <= 0:
                    continue
                fields = read_audio_fields(audio)
                info = audio.info
                codec = getattr(info, "codec", "").lower()
                ext = path.suffix.lower()
                if ext in (".m4a", ".mp4"):
                    fmt = "ALAC" if codec == "alac" else "AAC" if codec.startswith("mp4a") else codec.upper()
                else:
                    fmt = {".wv": "WavPack", ".opus": "Opus"}.get(ext, ext[1:].upper())
                rate = getattr(info, "sample_rate", 48000 if fmt == "Opus" else 0)
                bits = getattr(info, "bits_per_sample", 0) if fmt in ("ALAC", "WAV", "FLAC", "WavPack") else 0
                tags = audio.tags or {}
                adam = next((first(tags[k]) for k in ("cnID", "adamId", "TXXX:adamId") if k in tags), "")
                tracks.append(dict(fields, path=str(path.resolve()), title=fields["title"] or path.stem,
                                   album=fields["album"] or path.parent.name, album_artist=fields["album_artist"] or fields["artist"],
                                   adamId=adam, format=fmt, duration=float(info.length), sample_rate=rate, bit_depth=bits,
                                   channels=getattr(info, "channels", 0), quality=quality_badge(fmt, rate, bits)))
            except (OSError, ValueError, TypeError, IndexError, mutagen.MutagenError):
                continue
    return tracks


def group_by_album(tracks):
    albums = {}
    for item in tracks:
        albums.setdefault((item["album_artist"], item["album"]), []).append(item)
    for songs in albums.values():
        def order(item):
            numbers = [str(item.get(k, "")).partition("/")[0] for k in ("disc", "track")]
            return (*(int(n) if n.isdecimal() else 0 for n in numbers), item["title"].casefold())
        songs.sort(key=order)
    return albums


def filter_tracks(tracks, query="", artist="", fmt=""):
    words = query.casefold().split()
    return [t for t in tracks if (not artist or artist in (t["artist"], t["album_artist"]))
            and (not fmt or fmt == t["format"])
            and all(w in " ".join(t[k] for k in ("artist", "album_artist", "album", "title")).casefold() for w in words)]


class AudioPreviewPlayer:
    """Play native formats directly and decode the remaining formats to a temporary WAV."""
    def __init__(self, ffmpeg):
        self.ffmpeg = ffmpeg
        self.source = self.temp = self.wave = self.decoder = self.player = None
        self.paused = False

    def _start_player(self, path):
        self.player = subprocess.Popen(["/usr/bin/afplay", str(path)], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _decode(self):
        self.temp = tempfile.TemporaryDirectory(prefix=f"mw-preview-{os.getpid()}-")
        self.wave = Path(self.temp.name) / "preview.wav"
        self.decoder = subprocess.Popen(
            [str(self.ffmpeg), "-v", "error", "-nostdin", "-i", str(self.source),
             "-map", "0:a:0", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(self.wave)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def play(self, path, *, background=False):
        self.stop()
        self.source = Path(path).resolve(strict=True)
        try:
            if self.source.suffix.lower() in {".wv", ".opus"}:
                self._decode()
                if not background:
                    self.decoder.wait()
                    self.status()
            else:
                self._start_player(self.source)
        except Exception:
            self.stop()
            raise

    def status(self):
        try:
            if self.decoder is not None:
                code = self.decoder.poll()
                if code is None:
                    return "loading"
                self.decoder = None
                if code:
                    raise ValueError("FFmpeg 无法解码这首曲目")
                self._start_player(self.wave)
            if self.player is None:
                return "stopped"
            code = self.player.poll()
            if code is None:
                return "paused" if self.paused else "playing"
            self.player = None
            if code and self.temp is None:
                self._decode()
                return "loading"
            if code:
                raise OSError("macOS 无法播放这首曲目，请检查音频输出设备")
            self.stop()
            return "stopped"
        except Exception:
            self.stop()
            raise

    def pause(self):
        if self.player is not None and self.player.poll() is None and not self.paused:
            self.player.send_signal(signal.SIGSTOP)
            self.paused = True

    def resume(self):
        if self.player is not None and self.player.poll() is None and self.paused:
            self.player.send_signal(signal.SIGCONT)
            self.paused = False

    def stop(self):
        for process in (self.player, self.decoder):
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
        self.player = self.decoder = None
        self.source = None
        self.paused = False
        if self.temp is not None:
            self.temp.cleanup()
            self.temp = None
