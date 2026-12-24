"""Locate a separately installed FFmpeg and decode local files through pipes."""
import functools
import os
from pathlib import Path
import subprocess
import sys
import threading

import av

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INPUT_FORMATS = "wav,mp3,ogg,flac,asf,mov,matroska,avi,aac"


def candidates():
    # Only use absolute executable paths. Never search the working directory
    # or the frozen application directory for this separately installed tool.
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for item in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(item.strip('"'))
        if folder.is_absolute():
            yield folder / name
    if sys.platform == "darwin":
        # Finder-launched applications do not inherit a shell's Homebrew PATH.
        for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
            yield Path(folder) / name
    if os.name == "nt":
        for key in ("LOCALAPPDATA", "ProgramFiles"):
            value = os.environ.get(key)
            if not value:
                continue
            base = Path(value)
            yield base / "Microsoft/WinGet/Links/ffmpeg.exe"
            yield base / "WinGet/Links/ffmpeg.exe"
            for root in (base / "Microsoft/WinGet/Packages", base / "WinGet/Packages"):
                yield from root.glob("Gyan.FFmpeg_*/*/bin/ffmpeg.exe")
            yield from (base / "Programs").glob("ColliderTalk-FFmpeg-*/bin/ffmpeg.exe")


@functools.lru_cache(maxsize=1)
def find_ffmpeg():
    seen = set()
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])).resolve()
    for item in candidates():
        try:
            path = item.resolve(strict=True)
            if path in seen or not path.is_file() or path.is_relative_to(bundled):
                continue
            seen.add(path)
            # The recorder, advanced decoder and bot all depend on these features.
            required = {
                "-encoders": ("ffv1", "pcm_s16le", "h264_mf", "aac_mf") if os.name == "nt"
                             else ("ffv1", "pcm_s16le", "libx264", "aac"),
                "-decoders": ("h264", "hevc", "aac", "vp8"),
                "-filters": ("atempo", "scale"),
            }
            if os.name == "nt":
                required["-devices"] = ("gdigrab",)
            for flag, names in required.items():
                report = subprocess.check_output([str(path), "-hide_banner", flag],
                    stderr=subprocess.STDOUT, timeout=5, creationflags=CREATE_NO_WINDOW).decode(errors="replace")
                if any(not any(name in line.split()[1:3] for line in report.splitlines()) for name in names):
                    break
            else:
                return str(path)
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return None


class ReadOnlyPipe:
    """Expose a non-seekable byte stream to PyAV."""
    def __init__(self, stream):
        self.stream = stream

    def read(self, size):
        return self.stream.read(size)


def frames(path, audio, video, token):
    binary = find_ffmpeg()
    if not binary:
        raise OSError("The separate FFmpeg installation is missing or incomplete.")
    source = Path(path).resolve(strict=True)
    if not source.is_file():
        raise OSError("Select a local media file.")
    command = [binary, "-hide_banner", "-loglevel", "error", "-nostdin",
               "-protocol_whitelist", "file,pipe", "-format_whitelist", INPUT_FORMATS,
               "-i", str(source)]
    if video:
        command += ["-map", "0:v:0?", "-vf", "scale=320:240",
                    "-c:v", "ffv1", "-pix_fmt", "bgra"]
    else:
        command += ["-vn"]
    if audio:
        command += ["-map", "0:a:0?", "-c:a", "pcm_s16le", "-ac", "1", "-ar", "48000"]
    else:
        command += ["-an"]
    command += ["-f", "matroska", "pipe:1"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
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
        with av.open(ReadOnlyPipe(process.stdout), format="matroska", options={"protocol_whitelist": "pipe"}) as container:
            for frame in container.decode():
                if token.is_set():
                    return
                if isinstance(frame, av.AudioFrame):
                    yield True, frame.time, frame.to_ndarray().tobytes()
                elif isinstance(frame, av.VideoFrame):
                    yield False, frame.time, frame
        if process.wait(timeout=3) and not token.is_set():
            raise OSError("The separate FFmpeg decoder could not complete playback.")
    finally:
        finished.set()
        if process.poll() is None:
            process.kill()
        process.stdout.close()
        process.wait()
        watcher.join()
