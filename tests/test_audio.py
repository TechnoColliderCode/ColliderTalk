"""Synthetic independent audio checks. All hardware access is replaced with fakes."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from independent_audio import Audio, Mixer, pcm16


class SyntheticAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_gap_duplicate_wrap_and_mix(self):
        mixer = Mixer()
        mixer.samples = 480
        tone = [20000] * 480
        for seq in (65535, 65535, 1, 0):
            mixer.push(dict(user_id=2, sequence=seq, pcm=tone))
        mixer.push(dict(user_id=3, sequence=0, pcm=tone))
        mixer.stereo[3] = (False, True)
        frame = np.frombuffer(pcm16(mixer.mix()), "<i2").reshape(-1, 2)
        self.assertEqual(frame[0].tolist(), [20000, 32767])
        self.assertFalse(mixer.mix().any())
        self.assertEqual(mixer.mix()[0].tolist(), [20000, 20000])
        self.assertFalse(mixer.mix().any())

    def test_capture_effect_output_and_recording(self):
        send = Mock()
        notice = Mock()
        audio = Audio(send, notice)
        self.addCleanup(audio.joined, False)
        fmt = Mock()
        fmt.channelCount.return_value = 2
        self.enterContext(patch("independent_audio._device", return_value=(None, fmt)))
        self.enterContext(patch("independent_audio.QAudioSource"))
        speaker = self.enterContext(patch("independent_audio.QAudioSink")).return_value
        speaker.format.return_value = fmt
        speaker.bytesFree.return_value = 100000
        audio.joined(True, 960)
        self.assertEqual(audio.timer.interval(), 20)
        audio.changer.set_effect("robot")
        self.assertTrue(audio.mic(True))
        raw = pcm16(np.tile([12000, 8000], 960))
        audio.reader.readAll.side_effect = [raw[:31], raw[31:]]
        audio.read_input()
        send.assert_not_called()
        audio.read_input()
        block, = send.call_args.args
        self.assertEqual(len(block), 960)
        self.assertGreater(max(block) - min(block), 100)
        audio.mixer.push(dict(user_id=1, sequence=1, pcm=block))
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "capture.wav"
        self.assertTrue(audio.start_recording(path))
        audio.play()
        data, = speaker.start.return_value.write.call_args.args
        audio.joined(False)
        self.assertFalse(audio.timer.isActive())
        self.assertIsNone(audio.source)
        self.assertIsNone(audio.sink)
        with wave.open(str(path)) as recording:
            self.assertEqual(recording.getnframes(), 960)
            self.assertEqual(recording.readframes(960), data)
        notice.assert_not_called()
