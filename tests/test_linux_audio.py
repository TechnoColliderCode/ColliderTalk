"""Linux playback selection and fail-closed screen-reader handling using fake inventories."""
import unittest
from unittest.mock import patch

from backend.platforms import linux_audio


class LinuxAudioTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(linux_audio, "available", return_value=True))
        self.enterContext(patch.object(linux_audio, "application_available", return_value=True))
        self.inventory = {
            "sinks": [{"index": 2, "name": "fixture", "monitor_source": 3}],
            "sources": [{"index": 3, "name": "fixture.monitor", "monitor_of_sink": 2},
                        {"index": 4, "name": "microphone"}],
            "sink-inputs": [{"index": 5, "sink": 2, "properties": {"application.process.id": "90001"}},
                            {"index": 6, "sink": 2, "properties": {"application.process.id": "90002"}}],
        }
        self.enterContext(patch.object(linux_audio, "_list", side_effect=self.inventory.__getitem__))

    def test_application_monitor_does_not_capture_other_streams(self):
        commands = linux_audio.capture_commands("application", 90001, False)
        self.assertEqual(len(commands), 1)
        self.assertIn("--monitor-stream=5", commands[0])
        self.assertIn("--device=fixture.monitor", commands[0])
        self.assertNotIn("--monitor-stream=6", commands[0])
        self.inventory["sink-inputs"].clear()
        with self.assertRaisesRegex(RuntimeError, "playback streams"):
            linux_audio.capture_commands("application", 90001, False)

    def test_no_unverified_monitor_or_reader_exclusion_fallback(self):
        with self.assertRaisesRegex(RuntimeError, "screen reader"):
            linux_audio.capture_commands("desktop", None, True)
        self.inventory["sinks"][0]["monitor_source"] = 4
        with self.assertRaisesRegex(RuntimeError, "verified playback monitor"):
            linux_audio.capture_commands("application", 90001, False)
        with patch.object(linux_audio, "application_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "isolated application"):
                linux_audio.capture_commands("application", 90001, False)
