"""Local metadata index and an on-demand Windows audio preview."""
import ctypes
import os
from pathlib import Path
import subprocess
import tempfile
import uuid

from music_core import ffmpeg_subprocess_kwargs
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
    """MCI stays on its owning UI thread. FFmpeg decodes in a cancellable child."""
    def __init__(self, ffmpeg, *, winmm=None):
        self.ffmpeg = ffmpeg
        self.winmm = winmm
        self.alias = self.wave = self.temp = self.decoder = None
        self.opened = self.paused = False

    def _command(self, command):
        if self.winmm is None:
            self.winmm = ctypes.windll.winmm
        buffer = ctypes.create_unicode_buffer(128)
        rc = self.winmm.mciSendStringW(command, buffer, len(buffer), None)
        if rc:
            raise OSError(f"音频设备指令失败（MCI {rc}）")
        return buffer.value

    def play(self, path, *, background=False):
        self.stop()
        self.temp = tempfile.TemporaryDirectory(prefix=f"mw-preview-{os.getpid()}-", ignore_cleanup_errors=True)
        self.alias = "mw" + uuid.uuid4().hex
        self.wave = Path(self.temp.name) / "preview.wav"
        try:
            self.decoder = subprocess.Popen([str(self.ffmpeg), "-v", "error", "-nostdin", "-i", str(Path(path).resolve()),
                "-map", "0:a:0", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le", str(self.wave)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                **ffmpeg_subprocess_kwargs(self.ffmpeg))
            if not background:
                self.decoder.wait()
                self.status()
        except Exception:
            self.stop()
            raise

    def status(self):
        try:
            if self.decoder:
                rc = self.decoder.poll()
                if rc is None:
                    return "loading"
                self.decoder = None
                if rc:
                    raise ValueError("FFmpeg 无法解码这首曲目")
                self._command(f'open "{self.wave}" type waveaudio alias {self.alias}')
                self.opened = True
                self._command(f"play {self.alias}")
            if self.opened:
                mode = self._command(f"status {self.alias} mode")
                if mode != "stopped":
                    return mode
                self.stop()
            return "stopped"
        except Exception:
            self.stop()
            raise

    def pause(self):
        if self.opened:
            self._command(f"pause {self.alias}")
            self.paused = True

    def resume(self):
        if self.opened:
            self._command(f"play {self.alias}")
            self.paused = False

    def stop(self):
        try:
            if self.decoder:
                if self.decoder.poll() is None:
                    self.decoder.terminate()
                self.decoder.wait()
            if self.opened:
                try:
                    self._command(f"close {self.alias}")
                except OSError:
                    pass  # Discard the failed alias. The next play opens a new one.
        finally:
            temp, self.temp = self.temp, None
            self.opened = self.paused = False
            self.decoder = self.alias = self.wave = None
            if temp is not None:
                temp.cleanup()
