"""Linux playback selection and fail-closed screen-reader handling using fake inventories."""
import unittest
from unittest.mock import patch

from backend.platforms import linux_audio
from backend.platforms import macos_audio
from backend.platforms import linux_reader_audio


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
        self.list_inventory = self.enterContext(patch.object(linux_audio, "_list",
                                                side_effect=lambda kind, timeout=1: self.inventory[kind]))

    def test_application_monitor_does_not_capture_other_streams(self):
        commands = linux_audio.capture_commands("application", 90001, False)
        self.assertEqual(len(commands), 1)
        self.assertIn("--monitor-stream=5", commands[0])
        self.assertIn("--device=fixture.monitor", commands[0])
        self.assertNotIn("--monitor-stream=6", commands[0])
        self.assertTrue(all(call.kwargs.get("timeout") == 3 for call in self.list_inventory.call_args_list))
        self.inventory["sink-inputs"].clear()
        with self.assertRaisesRegex(RuntimeError, "playback streams"):
            linux_audio.capture_commands("application", 90001, False)

    def test_no_unverified_monitor_or_reader_exclusion_fallback(self):
        with patch.object(linux_audio, "exclusion_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "Screen-reader exclusion"):
                linux_audio.capture_commands("desktop", None, True)
        self.inventory["sinks"][0]["monitor_source"] = 4
        with self.assertRaisesRegex(RuntimeError, "verified playback monitor"):
            linux_audio.capture_commands("application", 90001, False)
        with patch.object(linux_audio, "application_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "isolated application"):
                linux_audio.capture_commands("application", 90001, False)

    def test_protected_plan_only_includes_attributed_non_reader_streams(self):
        def identity(stream):
            return (90001, 10) if stream["index"] == 5 else None
        with patch.object(linux_audio, "exclusion_available", return_value=True), \
                patch.object(linux_audio, "playback_identity", side_effect=identity):
            plan = linux_audio.protected_commands()
        self.assertEqual(len(plan), 1)
        self.assertIn("--monitor-stream=5", next(iter(plan.values())))
        self.assertNotIn("--monitor-stream=6", next(iter(plan.values())))

    def test_pipewire_stream_may_be_advertised_before_linked(self):
        stream = self.inventory["sink-inputs"][0]
        stream["sink"] = 4294967295
        with patch.object(linux_audio, "exclusion_available", return_value=True), \
                patch.object(linux_audio, "playback_identity", side_effect=lambda item: (90001, 1) if item is stream else None):
            self.assertEqual(linux_audio.protected_commands(), {})
        with patch.object(linux_audio.time, "sleep", side_effect=lambda _: stream.update(sink=2)) as wait:
            commands = linux_audio.capture_commands("application", 90001, False)
            wait.assert_called_once()
            self.assertIn("--monitor-stream=5", commands[0])
            self.assertIn("--device=fixture.monitor", commands[0])

    def test_reader_process_names(self):
        for name in ("/usr/bin/orca", "Speech Dispatcher", "/usr/lib/speech-dispatcher-modules/sd_espeak-ng", "espeakup", "spd-say"):
            self.assertTrue(linux_reader_audio.is_reader_name(name), name)
        for name in ("Firefox", "Music Player", "/usr/bin/pacat"):
            self.assertFalse(linux_reader_audio.is_reader_name(name), name)

    def test_reader_descendant_and_unidentified_process_are_omitted(self):
        processes = {7: (1000, 8, 100, ["/usr/bin/pacat"]),
                     8: (1000, 1, 90, ["/usr/lib/speech-dispatcher-modules/sd_espeak-ng"]),
                     9: (1000, 1, 99, ["/usr/bin/player"])}
        def stream(pid):
            return {"properties": {"application.process.id": str(pid)}}
        with patch.object(linux_reader_audio.os, "getuid", return_value=1000, create=True), \
                patch.object(linux_reader_audio, "_owner", return_value=1000), \
                patch.object(linux_reader_audio, "_process", side_effect=processes.__getitem__):
            self.assertIsNone(linux_reader_audio.playback_identity(stream(7), own_pid=99))
            self.assertEqual(linux_reader_audio.playback_identity(stream(9), own_pid=99), (9, 99))
        with patch.object(linux_reader_audio.os, "getuid", return_value=1000, create=True), \
                patch.object(linux_reader_audio, "_owner", side_effect=OSError):
            self.assertIsNone(linux_reader_audio.playback_identity(stream(7), own_pid=99))

    def test_remote_playback_identity_is_not_treated_as_local(self):
        stream = {"properties": {"application.process.id": "9", "application.process.host": "some-remote-host"}}
        with patch.object(linux_reader_audio.socket, "gethostname", return_value="local-host"):
            self.assertIsNone(linux_reader_audio.playback_identity(stream))


class MacAudioTests(unittest.TestCase):
    def test_screen_reader_exclusion_requires_verified_support(self):
        with patch.object(macos_audio, "available", return_value=True), \
                patch.object(macos_audio, "list_audio_apps", return_value=[{"pid": 42, "title": "Player"}]):
            self.assertEqual(macos_audio.capture_commands("application", 42, False)[0][-2:], ["application", "42"])
            self.assertEqual(macos_audio.capture_commands("desktop", None, False)[0][-2:], ["capture", "default"])
            with patch.object(macos_audio, "exclusion_available", return_value=False):
                with self.assertRaises(RuntimeError):
                    macos_audio.capture_commands("desktop", None, True)
            with patch.object(macos_audio, "exclusion_available", return_value=True):
                self.assertEqual(macos_audio.capture_commands("desktop", None, True)[0][-2:], ["capture", "protected"])
            with self.assertRaises(RuntimeError):
                macos_audio.capture_commands("application", 43, False)
