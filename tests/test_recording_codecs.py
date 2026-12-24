"""Offline recording compatibility. No recording device or desktop is opened."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import screen_recorder


class RecordingCodecs(unittest.TestCase):
    def test_synthetic_h264_aac_recording(self):
        if os.environ.get("COLLIDER_CHECK_EXE") == "packaged":
            root = Path(__file__).resolve().parents[1] / "dist/ColliderTalk-Independent/_internal"
            ffmpeg, = (root / "imageio_ffmpeg/binaries").glob("ffmpeg*.exe")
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
                        *screen_recorder.VIDEO_OPTIONS, "-an", video], input=frames.tobytes(),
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
