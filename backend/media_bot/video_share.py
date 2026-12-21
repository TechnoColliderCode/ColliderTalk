"""Video sharing for the media bot.

Decodes video frames from the current track with ffmpeg and sends them as a
TeamTalk shared desktop window, so TeamTalk clients show the video while the
bot plays the audio.
"""

import os
import subprocess
import tempfile
import threading
import time

from media_bot import sources
from screen_recorder import find_ffmpeg

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

WIDTH = 320
HEIGHT = 180
FPS = 5
FRAME_BYTES = WIDTH * HEIGHT * 3  # RGB24


class VideoShare:
    """One running video share for one track."""

    def __init__(self, client, track, log=None, start_sec=0.0,
                 width=WIDTH, height=HEIGHT, fps=FPS):
        self.client = client
        self.track = track
        self._log = log or (lambda msg: None)
        self.start_sec = max(0.0, float(start_sec or 0.0))
        self.width = int(width)
        self.height = int(height)
        self.fps = int(fps)
        self._frame_bytes = self.width * self.height * 3
        self._stop = threading.Event()
        self._thread = None
        self._proc = None
        self._sent = False
        self._error_logged = False

    def start(self):
        if self._thread is not None:
            return True
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="MediaBotVideoShare")
        self._thread.start()
        return True

    def stop(self, timeout=1.5):
        self._stop.set()
        proc = self._proc
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=float(timeout))
        self._thread = None
        self._proc = None
        if self._sent:
            self._sent = False
            try:
                self.client.close_desktop_window()
            except Exception:
                pass

    def _command(self, source, headers):
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("ffmpeg was not found.")
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
        if headers:
            lines = "".join(f"{k}: {v}\r\n" for k, v in headers.items() if k and v)
            if lines:
                cmd += ["-headers", lines]
        lower = str(source or "").lower()
        if lower.startswith(("http://", "https://")):
            cmd += ["-re", "-reconnect", "1", "-reconnect_streamed", "1",
                    "-reconnect_delay_max", "5"]
        if self.start_sec > 0.05:
            cmd += ["-ss", f"{self.start_sec:.3f}"]
        vf = (f"fps={self.fps},scale={self.width}:{self.height}:"
              "force_original_aspect_ratio=decrease,"
              f"pad={self.width}:{self.height}:(ow-iw)/2:(oh-ih)/2:color=black")
        cmd += ["-i", source, "-an", "-sn", "-dn", "-vf", vf,
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        return cmd

    def _wait_tx_done(self, limit=4.0):
        start = time.monotonic()
        while not self._stop.is_set():
            if not self.client.desktop_tx_active():
                return True
            if time.monotonic() - start > limit:
                return False
            self._stop.wait(0.02)
        return False

    @staticmethod
    def _error_line(err_file):
        try:
            err_file.seek(0)
            data = err_file.read()[-4000:].decode("utf-8", "replace")
            lines = [ln.strip() for ln in data.splitlines() if ln.strip()]
            return lines[-1] if lines else ""
        except Exception:
            return ""

    def _run(self):
        proc = None
        err_file = None
        try:
            self._log(f"Video share: finding video stream for {self.track.get('name')}")
            source, headers = sources.resolve_video_stream(self.track)
            self._log("Video share: video stream ready.")
            cmd = self._command(source, headers)
            err_file = tempfile.TemporaryFile()
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=err_file,
                stdin=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            self._proc = proc
            if self._stop.is_set():
                try:
                    proc.kill()
                except Exception:
                    pass
                return
            while not self._stop.is_set():
                frame = proc.stdout.read(self._frame_bytes)
                if not frame or len(frame) < self._frame_bytes:
                    if frame:
                        frame = frame + b"\x00" * (self._frame_bytes - len(frame))
                    else:
                        if not self._stop.is_set():
                            rc = proc.poll()
                            if rc is None:
                                try:
                                    rc = proc.wait(timeout=1.5)
                                except Exception:
                                    rc = None
                            detail = self._error_line(err_file)
                            if detail:
                                self._log(f"Video share stopped: FFmpeg error: {detail}")
                            else:
                                self._log(f"Video share stopped: FFmpeg gave no frames (code {rc}).")
                        break
                if not self._wait_tx_done():
                    if self._stop.is_set():
                        break
                    continue
                if self._stop.is_set():
                    break
                res = self.client.send_desktop_frame(
                    frame, self.width, self.height,
                    source_format=3, transmit_format=2)
                if res is not None and int(res) >= 0:
                    if not self._sent:
                        self._log(f"Video desktop share started (result {res}).")
                    self._sent = True
                elif not self._error_logged:
                    self._error_logged = True
                    self._log(f"Video share: TeamTalk did not accept the desktop frame (result {res}).")
                # ffmpeg -re + fps filter already paces the frames. Keep a
                # small wait so a fast source cannot flood the desktop queue.
                self._stop.wait(1.0 / max(1, self.fps) * 0.5)
        except Exception as exc:
            self._log(f"Video share stopped: {exc}")
        finally:
            if proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            if err_file is not None:
                try:
                    err_file.close()
                except Exception:
                    pass
            if self._proc is proc:
                self._proc = None
