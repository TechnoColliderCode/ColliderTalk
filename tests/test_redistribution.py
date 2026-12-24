"""Synthetic dependency, notification and media checks. No device is opened."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import av
import imageio_ffmpeg

from installer import source_bundle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import sounds
import windows_media
import external_media
from independent_frames import vp8_keyframe
from independent_media import decoded_frames
from media_bot.player import AudioPlayer


class RedistributionTests(unittest.TestCase):
    def setUp(self):
        if os.environ.get("COLLIDER_CHECK_EXE") == "packaged":
            reader = ROOT / "dist/ColliderTalk-Independent/_internal/backend/collider_windows_media.exe"
            self.enterContext(patch.object(windows_media, "executable", return_value=reader))

    def test_source_hash_and_missing_files(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(source_bundle, "CACHE", cache))
        entry = {"url": "https://example.invalid/archive", "sha256": hashlib.sha256(b"test").hexdigest()}
        self.enterContext(patch.object(source_bundle, "LOCK", {"fixture": entry}))
        path = cache / "fixture"
        with self.assertRaises(ValueError):
            source_bundle.check("fixture")
        path.write_bytes(b"test")
        self.assertEqual(source_bundle.check("fixture"), path)
        path.write_bytes(b"unexpected")
        with self.assertRaises(ValueError):
            source_bundle.check("fixture")

    def test_original_event_sounds(self):
        standard = (ROOT / "dist/ColliderTalk-Independent/_internal/backend/sounds"
                    if os.environ.get("COLLIDER_CHECK_EXE") == "packaged" else ROOT / "backend/sounds")
        with patch.object(sounds, "_BUNDLED_SOUNDS_DIR", str(standard)), patch.object(sounds, "_ACTIVE_SCHEME", "bundled"):
            for event, filename in sounds._BUNDLED_EVENT_FILES.items():
                self.assertEqual(Path(sounds._resolve_sound_path(event)).read_bytes(),
                                 (ROOT / "backend/sounds" / filename).read_bytes())

    def test_local_media_inputs(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for ext, codec in (("wav", "pcm_s16le"), ("mp3", "libmp3lame"), ("ogg", "libvorbis"),
                           ("flac", "flac"), ("wma", "wmav2"), ("mp4", "aac"),
                           ("mkv", "libopus"), ("avi", "pcm_s16le")):
            with self.subTest(ext=ext):
                path = folder / ("tone." + ext)
                subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin", "-f",
                                "lavfi", "-i", "sine=frequency=440:duration=0.2", "-c:a", codec, path],
                               check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
                decoded = list(decoded_frames(path, True, False, threading.Event()))
                self.assertGreater(sum(len(data) // 2 for audio, _, data in decoded if audio), 2000)
                fallback = list(external_media.frames(path, True, False, threading.Event()))
                self.assertGreater(sum(len(data) // 2 for audio, _, data in fallback if audio), 2000)

    def test_video_media_compatibility(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for codec, pixel_format in (("libx265", "yuv420p"), ("libx265", "yuv420p10le"), ("libx264", "yuv420p10le"),
                                    ("libx264", "yuv444p")):
            with self.subTest(codec=codec, pixel_format=pixel_format):
                path = folder / f"{codec}-{pixel_format}.mp4"
                subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
                    "-f", "lavfi", "-i", "color=red:size=96x64:rate=10:duration=0.3",
                    "-c:v", codec, "-pix_fmt", pixel_format, path], check=True, timeout=20,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                pictures = [frame for audio, _, frame in decoded_frames(path, False, True, threading.Event())
                            if not audio]
                self.assertEqual(len(pictures), 3)
                self.assertGreater(pictures[0].to_ndarray(format="rgb24")[0, 0, 0], 220)
                fallback = [frame for audio, _, frame in external_media.frames(path, False, True, threading.Event()) if not audio]
                self.assertEqual(len(fallback), 3)
                self.assertGreater(fallback[0].to_ndarray(format="rgb24")[0, 0, 0], 220)

    @unittest.skipUnless(os.environ.get("COLLIDER_CHECK_EXE") == "packaged", "Frozen recorder only")
    def test_packaged_bot_formats_and_speed(self):
        binary = external_media.find_ffmpeg()
        self.assertIsNotNone(binary)
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        player = AudioPlayer(pcm_sink=object())
        self.enterContext(patch("media_bot.player.find_ffmpeg", return_value=str(binary)))
        self.enterContext(patch.object(windows_media, "executable",
                          return_value=ROOT / "dist/ColliderTalk-Independent/_internal/backend/collider_windows_media.exe"))
        for ext, codec in (("wav", "pcm_s16le"), ("mp3", "libmp3lame"), ("ogg", "libvorbis"),
                           ("flac", "flac"), ("aac", "aac"), ("m4a", "aac"), ("opus", "libopus")):
            with self.subTest(ext=ext):
                path = folder / ("test tone." + ext)
                subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin", "-f",
                    "lavfi", "-i", "sine=frequency=440:duration=1", "-c:a", codec, path],
                    check=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
                command = player._ffmpeg_cmd({"url": str(path)}, .1, 1.5)
                pcm = subprocess.check_output(command, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertAlmostEqual(len(pcm) / (48000 * 4), .6, delta=.1)
                self.assertGreater(max(memoryview(pcm).cast("h")), 1000)
                native = windows_media.audio_command(path, .1)
                if ext in ("wav", "mp3", "aac", "m4a"):
                    self.assertIsNotNone(native, ext)
                if native:
                    decoder = subprocess.Popen(native, stdout=subprocess.PIPE,
                                               creationflags=subprocess.CREATE_NO_WINDOW)
                    try:
                        filtered = subprocess.check_output(
                            player._ffmpeg_cmd({"url": str(path)}, .1, 1.5, windows_pcm=True),
                            stdin=decoder.stdout, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
                    finally:
                        decoder.stdout.close()
                        if decoder.poll() is None:
                            decoder.kill()
                        decoder.wait()
                    self.assertEqual(decoder.returncode, 0)
                    self.assertAlmostEqual(len(filtered) / (48000 * 4), .6, delta=.1)
                    self.assertGreater(max(memoryview(filtered).cast("h")), 1000)

    @unittest.skipUnless(os.environ.get("COLLIDER_CHECK_EXE") == "packaged", "Frozen recorder only")
    def test_packaged_vp8_program(self):
        binary = external_media.find_ffmpeg()
        self.assertIsNotNone(binary)
        frame = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
            "-f", "lavfi", "-i", "color=blue:size=64x32", "-frames:v", "1", "-c:v", "libvpx",
            "-f", "ivf", "pipe:1"], timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        with patch("independent_frames.find_ffmpeg", return_value=str(binary)):
            self.assertGreater(vp8_keyframe(frame[44:])["bytes"][0], 220)
