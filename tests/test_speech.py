"""Exercise reader selection without contacting a running screen reader."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import prism
from ui import speech


class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, QT_QPA_PLATFORM="windows"))
        self.enterContext(patch.object(speech, "reader_backend", return_value=("NVDA", "NVDA")))
        self.enterContext(patch.object(speech, "target", return_value="windows"))
        self.enterContext(patch.object(speech, "_state", SimpleNamespace()))
        self.context = self.enterContext(patch.object(prism, "Context")).return_value
        self.reader = self.context.create.return_value
        self.reader.features.is_supported_at_runtime = True
        self.reader.output.return_value = None
        self.qt = self.enterContext(patch.object(speech, "_speak_qt", return_value=True))

    def test_speech_and_braille_use_nvda_only(self):
        self.assertTrue(speech.nvda_running())
        self.assertTrue(speech.speak("  Cafe\u0301 ", interrupt=True))
        self.context.create.assert_called_once_with(prism.BackendId.NVDA)
        self.reader.output.assert_called_once_with("Cafe\u0301", interrupt=True)
        self.qt.assert_not_called()
        self.context.create_best.assert_not_called()

    def test_reader_stops_then_restarts(self):
        self.reader.features.is_supported_at_runtime = False
        self.assertTrue(speech.speak("First"))
        self.qt.assert_called_once_with("First", False)
        self.reader.output.assert_not_called()
        self.reader.features.is_supported_at_runtime = True
        self.assertTrue(speech.speak("Next"))
        self.reader.output.assert_called_once_with("Next", interrupt=False)
        self.assertEqual(self.context.create.call_count, 2)
        self.qt.assert_called_once()

    def test_failure_releases_backend_and_retries(self):
        self.reader.output.side_effect = RuntimeError()
        self.assertTrue(speech.speak("Event", True))
        self.qt.assert_called_once_with("Event", True)
        self.context.create.side_effect = ValueError()
        self.assertFalse(speech.nvda_running())
        self.assertEqual(self.context.create.call_count, 2)
        self.context.create_best.assert_not_called()

    def test_empty_and_offscreen_do_not_contact_reader(self):
        self.assertFalse(speech.speak(" "))
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        self.assertFalse(speech.nvda_running())
        self.assertFalse(speech.speak("Private"))
        self.context.create.assert_not_called()
        self.qt.assert_not_called()
