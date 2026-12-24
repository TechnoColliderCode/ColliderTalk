"""Screen video recording helpers for ColliderTalk.

Uses an ffmpeg executable to capture one window with GDI and mux
the TeamTalk channel audio into an MP4 file.
"""

import glob
import os
import shutil
import subprocess
import sys
import time

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Shared with the synthetic recording check. Keep the production encoder and
# pixel format identical when evaluating a different FFmpeg distribution.
VIDEO_OPTIONS = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")
MF_VIDEO_OPTIONS = ("-c:v", "h264_mf", "-b:v", "4M", "-pix_fmt", "nv12")


def recording_video_options():
    if os.name == "nt" and os.environ.get("COLLIDERTALK_INDEPENDENT") == "1":
        return MF_VIDEO_OPTIONS
    return VIDEO_OPTIONS


def recording_audio_encoder():
    if os.name == "nt" and os.environ.get("COLLIDERTALK_INDEPENDENT") == "1":
        return "aac_mf"
    return "aac"


def find_ffmpeg():
    """Return the path to a usable ffmpeg executable, or None."""
    if os.environ.get("COLLIDERTALK_INDEPENDENT") == "1":
        from external_media import find_ffmpeg as find_external
        return find_external()
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "backend", "ffmpeg.exe"))
        candidates.extend(glob.glob(os.path.join(meipass, "backend", "ffmpeg*.exe")))
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(here, "ffmpeg.exe"))
    candidates.extend(glob.glob(os.path.join(here, "ffmpeg*.exe")))
    try:
        import imageio_ffmpeg
        candidates.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        pass
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(found)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        candidates.extend(glob.glob(os.path.join(
            local, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "*", "bin", "ffmpeg.exe")))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def window_capture_region(hwnd):
    """Return (x, y, width, height) of a window in physical screen pixels."""
    if not hwnd:
        return None
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return None
    rect = wintypes.RECT()
    ok = False
    try:
        # DWMWA_EXTENDED_FRAME_BOUNDS gives the visible window frame,
        # without the invisible resize border around the window.
        res = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), wintypes.DWORD(9),
            ctypes.byref(rect), ctypes.sizeof(rect))
        ok = (res == 0)
    except Exception:
        ok = False
    if not ok:
        try:
            ok = bool(ctypes.windll.user32.GetWindowRect(
                wintypes.HWND(hwnd), ctypes.byref(rect)))
        except Exception:
            return None
    if not ok:
        return None
    x, y = int(rect.left), int(rect.top)
    w, h = int(rect.right) - x, int(rect.bottom) - y
    if w < 2 or h < 2 or w > 20000 or h > 20000:
        return None
    if x < -10000 or y < -10000:
        # Minimized windows report off-screen coordinates.
        return None
    return (x, y, w, h)


class ScreenRecorder:
    """Captures one screen region (a window) to an H.264 MP4 file."""

    def __init__(self, out_path, fps=15, region=None):
        self.out_path = out_path
        self.fps = int(fps)
        self.region = region
        self._proc = None

    def start(self):
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("ffmpeg was not found")
        capture_args = []
        if self.region:
            try:
                x, y, w, h = [int(v) for v in self.region]
                # yuv420p needs an even width and height.
                w -= w % 2
                h -= h % 2
                if w >= 2 and h >= 2:
                    capture_args = [
                        "-offset_x", str(x), "-offset_y", str(y),
                        "-video_size", f"{w}x{h}",
                    ]
            except Exception:
                capture_args = []
        args = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "gdigrab", "-framerate", str(self.fps),
        ] + capture_args + [
            "-i", "desktop",
            *recording_video_options(),
            "-an", self.out_path,
        ]
        self._proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        time.sleep(0.4)
        if self._proc.poll() is not None:
            self._proc = None
            raise RuntimeError("screen capture did not start")

    def stop(self, timeout=20):
        proc = self._proc
        self._proc = None
        if not proc:
            return
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.write(b"q\n")
                proc.stdin.flush()
        except Exception:
            pass
        try:
            proc.wait(timeout=timeout)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=3)
            except Exception:
                pass


class WindowRecorder:
    """Record only the application's Qt window on Unix desktop systems."""

    def __init__(self, window, out_path, fps=15):
        from PySide6.QtCore import QProcess, QTimer
        self.window = window
        self.out_path = os.fspath(out_path)
        self.fps = int(fps)
        self.process = QProcess()
        self.timer = QTimer()
        self.timer.timeout.connect(self._capture)
        self.error = None
        self.frames = 0

    def _image(self):
        from PySide6.QtGui import QImage
        return self.window.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)

    def start(self):
        from PySide6.QtCore import QProcess, Qt
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("The separate FFmpeg installation is missing or incomplete.")
        image = self._image()
        self.width = image.width() & ~1
        self.height = image.height() & ~1
        if self.width < 2 or self.height < 2 or self.fps < 1:
            raise RuntimeError("The application window is unavailable for recording.")
        self.frame_bytes = self.width * self.height * 4
        self.process.setStandardOutputFile(QProcess.nullDevice())
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.start(ffmpeg, ["-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
            "-pix_fmt", "rgba", "-video_size", f"{self.width}x{self.height}",
            "-framerate", str(self.fps), "-i", "pipe:0", *recording_video_options(), "-an", self.out_path])
        if not self.process.waitForStarted(3000):
            raise RuntimeError("Screen recording encoder could not start.")
        self.started = time.monotonic()
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._capture()
        if self.error:
            self.stop()
            raise RuntimeError(self.error)
        self.timer.start(max(1, 500 // self.fps))

    def _capture(self):
        from PySide6.QtCore import QProcess, Qt
        count = 1 + int((time.monotonic() - self.started) * self.fps) - self.frames
        if count <= 0:
            return
        # Bound the encoder queue and account for elapsed time to keep channel
        # audio and window video aligned. Stop if the encoder cannot keep up.
        if (self.process.state() != QProcess.ProcessState.Running or count > 4 or
                self.process.bytesToWrite() + count * self.frame_bytes > 4 * self.frame_bytes):
            self.error = "The window recording encoder could not keep up."
            self.timer.stop()
            self.process.closeWriteChannel()
            return
        image = self._image()
        if image.isNull():
            self.error = "The application window is unavailable for recording."
            self.timer.stop()
            self.process.closeWriteChannel()
            return
        image = image.scaled(self.width, self.height, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        data = bytes(image.constBits())
        if len(data) != self.frame_bytes or self.process.write(data * count) != len(data) * count:
            self.error = "Could not write window recording frames."
            self.timer.stop()
            self.process.closeWriteChannel()
            return
        self.frames += count

    def stop(self, timeout=20):
        from PySide6.QtCore import QProcess
        self.timer.stop()
        self.process.closeWriteChannel()
        if (self.process.state() != QProcess.ProcessState.NotRunning and
                not self.process.waitForFinished(int(timeout * 1000))):
            self.process.kill()
            self.process.waitForFinished(3000)
            self.error = "The window recording encoder did not finish."
        if self.process.exitCode() or self.process.exitStatus() != QProcess.ExitStatus.NormalExit:
            self.error = "The window recording encoder failed."
        if self.error:
            raise RuntimeError(self.error)


def mux_video_audio(video_path, audio_path, out_path):
    """Combine the screen video and channel audio into one MP4 file."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False
    if not (os.path.isfile(video_path) and os.path.isfile(audio_path)):
        return False
    args = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", video_path, "-i", audio_path,
        "-c:v", "copy", "-c:a", recording_audio_encoder(), "-b:a", "128k",
        "-shortest", "-movflags", "+faststart", out_path,
    ]
    try:
        result = subprocess.run(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
            timeout=180,
        )
    except Exception:
        return False
    return (result.returncode == 0 and os.path.isfile(out_path)
            and os.path.getsize(out_path) > 0)
