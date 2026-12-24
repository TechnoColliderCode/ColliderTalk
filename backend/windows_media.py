"""Windows Media Foundation decoding, isolated from Qt and the transport."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading


FRAME = struct.Struct("<IIIqI")
FORMATS = {".mp4", ".m4a", ".m4v", ".mov", ".aac", ".wma", ".wmv", ".avi",
           ".wav", ".mp3", ".flac", ".ogg", ".opus", ".mkv", ".webm"}


def executable():
    if os.name != "nt":
        return None
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    path = (root / "backend/collider_windows_media.exe" if getattr(sys, "frozen", False)
            else root / "build/windows_media/Release/collider_windows_media.exe")
    return path if path.is_file() else None


def command(path, mode):
    binary = executable()
    if not binary:
        return None
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() not in FORMATS or not path.is_file() or len(path.drive) != 2:
        return None
    return [str(binary), mode, str(path)]


def audio_command(path, start_sec=0):
    """Return a probed streaming WAV command for the bot's existing tempo filter."""
    try:
        probe = command(path, "probe-pcm")
        if not probe:
            return None
        position = str(max(0, round(start_sec * 10_000_000)))
        result = subprocess.run([*probe, position], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)
        if result.returncode == 0:
            return [probe[0], "wav", probe[2], position]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None


def frames(path, audio, video, token):
    args = command(path, "both" if audio and video else "audio" if audio else "video")
    if not args:
        raise OSError("Windows media decoder unavailable")
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    finished = threading.Event()

    def cancel():
        while not finished.wait(.05):
            if token.is_set():
                if process.poll() is None:
                    process.kill()
                return

    watcher = threading.Thread(target=cancel, daemon=True)
    watcher.start()
    try:
        while not token.is_set():
            header = process.stdout.read(FRAME.size)
            if not header:
                if process.wait(timeout=3):
                    raise OSError("Windows could not decode this media file")
                return
            if len(header) != FRAME.size:
                raise OSError("Incomplete Windows media frame")
            kind, width, height, timestamp, length = FRAME.unpack(header)
            if kind == 1:
                valid = width == height == 0 and 0 < length <= 2 * 48000 * 10 and length % 2 == 0
            elif kind == 2:
                valid = 0 < width <= 4096 and 0 < height <= 2160 and length == width * height * 4
            else:
                valid = False
            if not valid:
                raise OSError("Invalid Windows media frame")
            data = process.stdout.read(length)
            if len(data) != length:
                raise OSError("Incomplete Windows media sample")
            yield kind, width, height, timestamp / 10_000_000, data
    finally:
        finished.set()
        if process.poll() is None:
            process.kill()
        process.stdout.close()
        process.wait()
        watcher.join()
