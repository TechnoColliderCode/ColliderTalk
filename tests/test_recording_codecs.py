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

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import screen_recorder
import windows_media


class RecordingCodecs(unittest.TestCase):
    def test_synthetic_h264_aac_recording(self):
        self.enterContext(patch.dict(os.environ, COLLIDERTALK_INDEPENDENT="1"))
        if os.environ.get("COLLIDER_CHECK_EXE") == "packaged":
            root = Path(__file__).resolve().parents[1] / "dist/ColliderTalk-Independent/_internal"
            ffmpeg = root / "backend/ffmpeg.exe"
        else:
            import imageio_ffmpeg
            ffmpeg = Path(imageio_ffmpeg.get_ffmpeg_exe())
        self.enterContext(patch.object(screen_recorder, "find_ffmpeg", return_value=str(ffmpeg)))
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        video, sound, output = (folder / name for name in ("video.mp4", "tone.wav", "combined.mp4"))
        # List compiled input formats only. Never open the gdigrab input.
        devices = subprocess.check_output([ffmpeg, "-hide_banner", "-devices"], timeout=10,
                                          creationflags=screen_recorder._CREATE_NO_WINDOW)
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
        with av.open(str(output)) as movie:
            self.assertEqual(movie.streams.video[0].codec_context.name, "h264")
            self.assertEqual(movie.streams.audio[0].codec_context.name, "aac")
            pixels, audio = [], []
            for frame in movie.decode():
                if isinstance(frame, av.VideoFrame):
                    pixels.append(frame.to_ndarray(format="rgb24")[0, 0, 0])
                else:
                    audio.append(frame.to_ndarray().flatten())
            self.assertEqual(len(pixels), 10)
            self.assertGreater(int(pixels[-1]) - int(pixels[0]), 190)
            samples = np.concatenate(audio)[:48000]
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
