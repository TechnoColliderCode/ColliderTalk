"""Offline recording compatibility. No recording device or desktop is opened."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
import threading

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import screen_recorder
import windows_media
import external_media


class RecordingCodecs(unittest.TestCase):
    def test_qt_window_recorder_with_synthetic_frames(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPixmap
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from types import SimpleNamespace

        app = QApplication.instance() or QApplication([])
        self.enterContext(patch.dict(os.environ, COLLIDERTALK_INDEPENDENT="1"))
        ffmpeg = external_media.find_ffmpeg()
        self.assertIsNotNone(ffmpeg)
        self.enterContext(patch.object(screen_recorder, "find_ffmpeg", return_value=ffmpeg))
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        video = folder / "window.mp4"
        image = QPixmap(96, 64)
        image.fill(Qt.GlobalColor.red)
        recorder = screen_recorder.WindowRecorder(SimpleNamespace(grab=lambda: image), video, fps=10)
        recorder.start()
        try:
            QTest.qWait(550)
        finally:
            recorder.stop()
        decoded = list(external_media.frames(video, False, True, threading.Event()))
        self.assertGreaterEqual(len(decoded), 5)
        self.assertEqual(len(decoded), recorder.frames)
        pixel = decoded[-1][2].to_ndarray(format="rgb24")[0, 0]
        self.assertGreater(int(pixel[0]), 200)
        self.assertLess(int(pixel[1]), 30)

    def test_synthetic_h264_aac_recording(self):
        self.enterContext(patch.dict(os.environ, COLLIDERTALK_INDEPENDENT="1"))
        root = Path(__file__).resolve().parents[1] / "dist/ColliderTalk-Independent/_internal"
        ffmpeg = external_media.find_ffmpeg()
        self.assertIsNotNone(ffmpeg)
        self.enterContext(patch.object(screen_recorder, "find_ffmpeg", return_value=str(ffmpeg)))
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        video, sound, output = (folder / name for name in ("video.mp4", "tone.wav", "combined.mp4"))
        # List compiled input formats only. Never open the gdigrab input.
        devices = subprocess.check_output([ffmpeg, "-hide_banner", "-devices"], timeout=10,
                                          creationflags=screen_recorder._CREATE_NO_WINDOW)
        if os.name == "nt":
            self.assertIn(b"gdigrab", devices)
        frames = np.zeros((10, 64, 96, 3), np.uint8)
        frames[:, :, :, 0] = np.arange(10, dtype=np.uint8)[:, None, None] * 24
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-s", "96x64", "-framerate", "10", "-i", "pipe:0",
                        *screen_recorder.recording_video_options(), "-an", video], input=frames.tobytes(),
                       check=True, timeout=15, creationflags=screen_recorder._CREATE_NO_WINDOW)
        with wave.open(str(sound), "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            tone = 6000 * np.sin(2 * np.pi * np.arange(48000) * 440 / 48000)
            wav.writeframes(tone.astype("<i2").tobytes())
        self.assertTrue(screen_recorder.mux_video_audio(str(video), str(sound), str(output)))
        decoded = list(external_media.frames(output, True, True, threading.Event()))
        pixels = [frame.to_ndarray(format="rgb24")[0, 0, 0] for audio, _, frame in decoded if not audio]
        self.assertEqual(len(pixels), 10)
        self.assertGreater(int(pixels[-1]) - int(pixels[0]), 190)
        samples = np.frombuffer(b"".join(data for audio, _, data in decoded if audio), dtype="<i2")
        self.assertGreater(len(samples), 47000)
        self.assertAlmostEqual(np.argmax(abs(np.fft.rfft(samples))) * 48000 / len(samples), 440, delta=2)
        if os.environ.get("COLLIDER_CHECK_EXE") == "packaged":
            reader = root / "backend/collider_windows_media.exe"
        else:
            reader = windows_media.executable()
        if os.name == "nt":
            self.assertTrue(reader and reader.is_file())
            with patch.object(windows_media, "executable", return_value=reader):
                decoded = list(windows_media.frames(output, True, True, threading.Event()))
            pictures = [data for kind, _, _, _, data in decoded if kind == 2]
            self.assertEqual(len(pictures), 10)
            self.assertGreater(pictures[-1][2] - pictures[0][2], 190)
            pcm = np.frombuffer(b"".join(data for kind, _, _, _, data in decoded if kind == 1), dtype="<i2")
            self.assertGreater(len(pcm), 47000)
            self.assertAlmostEqual(np.argmax(abs(np.fft.rfft(pcm))) * 48000 / len(pcm), 440, delta=2)
