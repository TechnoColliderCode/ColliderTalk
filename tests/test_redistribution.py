"""Synthetic dependency, notification and media checks. No device is opened."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import av
import imageio_ffmpeg

from installer import notification_tones, source_bundle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import sounds
from independent_frames import vp8_keyframe
from media_bot.player import AudioPlayer


class RedistributionTests(unittest.TestCase):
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

    def test_all_events_have_distinct_generated_sounds(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        notification_tones.generate(directory)
        self.enterContext(patch.object(sounds, "_BUNDLED_SOUNDS_DIR", str(directory / "standard")))
        self.enterContext(patch.object(sounds, "_SCHEME_DIRS", (str(directory / "schemes"),)))
        self.assertCountEqual(sounds.available_sound_schemes(), ["bundled", "Bell", "Soft"])
        samples = set()
        for scheme in sounds.available_sound_schemes():
            with patch.object(sounds, "_ACTIVE_SCHEME", scheme):
                for event in notification_tones.NOTES:
                    with wave.open(sounds._resolve_sound_path(event)) as tone:
                        self.assertEqual(tone.getframerate(), 24000)
                        samples.add(tone.readframes(tone.getnframes()))
        self.assertEqual(len(samples), 3 * len(notification_tones.NOTES))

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
                with path.open("rb") as src, av.open(src, options={"protocol_whitelist": "pipe",
                        "format_whitelist": "wav,mp3,ogg,flac,asf,mov,matroska,avi"}) as media:
                    self.assertGreater(sum(frame.samples for frame in media.decode(audio=0)), 2000)

    @unittest.skipUnless(os.environ.get("COLLIDER_CHECK_EXE") == "packaged", "Frozen recorder only")
    def test_packaged_bot_formats_and_speed(self):
        binary = ROOT / "dist/ColliderTalk-Independent/_internal/backend/ffmpeg.exe"
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        player = AudioPlayer(pcm_sink=object())
        self.enterContext(patch("media_bot.player.find_ffmpeg", return_value=str(binary)))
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

    @unittest.skipUnless(os.environ.get("COLLIDER_CHECK_EXE") == "packaged", "Frozen recorder only")
    def test_packaged_vp8_program(self):
        binary = ROOT / "dist/ColliderTalk-Independent/_internal/backend/ffmpeg.exe"
        frame = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
            "-f", "lavfi", "-i", "color=blue:size=64x32", "-frames:v", "1", "-c:v", "libvpx",
            "-f", "ivf", "pipe:1"], timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        with patch("independent_frames.find_ffmpeg", return_value=str(binary)):
            self.assertGreater(vp8_keyframe(frame[44:])["bytes"][0], 220)
