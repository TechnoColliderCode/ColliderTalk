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

    def test_channel_gain_is_optional_and_remutes(self):
        from independent_client import IndependentClient, DEFAULT_OPUS
        client = IndependentClient(Mock(), Mock())
        self.addCleanup(client.stop)
        client.notice = Mock()
        device = self.enterContext(patch("independent_audio._device"))
        client._dispatch("connect_success", dict(user_id=7, voice=True, reason=""))
        room = dict(channel_id=2, audiocodec=DEFAULT_OPUS, audiocfg=(1, 12000), voice_samples=1920)
        client._dispatch("channels", [room])
        client._dispatch("membership", (2, 1920, []))
        client.apply_audio_settings(dict(agc=True))
        self.assertEqual(client.audio.agc_target, 10000)
        client.apply_audio_settings(dict(follow_channel_agc=True))
        self.assertEqual(client.audio.agc_target, 12000)
        client.audio.enabled = True
        client.outgoing.append([0] * 1920)
        client._dispatch("channels", [dict(room, audiocfg=(1, 8000))])
        self.assertEqual(client.audio.agc_target, 8000)
        self.assertFalse(client.audio.enabled)
        self.assertFalse(client.outgoing)
        self.assertIn("muted", client.notice.call_args.args[0])
        client._dispatch("channels", [dict(room, audiocfg=(1, 50000))])
        self.assertEqual(client.audio.agc_target, 10000)
        client._dispatch("channels", [room])
        client.apply_audio_settings(dict(agc=False))
        self.assertEqual(client.audio.agc_target, 10000)
        client.apply_audio_settings(dict(agc=True))
        client._dispatch("membership", (0, 0, []))
        self.assertEqual(client.audio.agc_target, 10000)
        device.assert_not_called()

    def test_pending_subscriptions_are_per_user_and_rollback_on_rejection(self):
        from independent_client import IndependentClient
        from teamtalk_values import SUBSCRIBE_ALL, SUBSCRIBE_MEDIAFILE
        client = IndependentClient(Mock(), Mock())
        self.addCleanup(client.stop)
        client._users = {uid: dict(user_id=uid, username="shared", local_subscriptions=SUBSCRIBE_ALL)
                         for uid in (1, 2)}
        self.assertTrue(client.unsubscribe_user(1, SUBSCRIBE_MEDIAFILE))
        token = client._subscription_token
        self.assertFalse(client.subscription_mask(1) & SUBSCRIBE_MEDIAFILE)
        self.assertTrue(client.subscription_mask(2) & SUBSCRIBE_MEDIAFILE)
        client._dispatch("subscription_result", (token, False))
        self.assertTrue(client.subscription_mask(1) & SUBSCRIBE_MEDIAFILE)
        self.assertTrue(client.unsubscribe_user(1, SUBSCRIBE_MEDIAFILE))
        first = client._subscription_token
        self.assertTrue(client.subscribe_user(1, SUBSCRIBE_MEDIAFILE))
        second = client._subscription_token
        self.assertTrue(client.subscription_mask(1, requested=True) & SUBSCRIBE_MEDIAFILE)
        self.assertFalse(client.subscription_mask(1) & SUBSCRIBE_MEDIAFILE)
        client._dispatch("subscription_result", (first, True))
        self.assertFalse(client.subscription_mask(1) & SUBSCRIBE_MEDIAFILE)
        client._dispatch("subscription_result", (second, True))
        self.assertTrue(client.subscription_mask(1) & SUBSCRIBE_MEDIAFILE)
        self.assertTrue(client.subscription_mask(2) & SUBSCRIBE_MEDIAFILE)
        self.assertTrue(client.unsubscribe_user(1, SUBSCRIBE_MEDIAFILE))
        stale = client._subscription_token
        client._dispatch("loggedout", dict(user_id=1))
        client._dispatch("loggedin", dict(user_id=1, username="shared", local_subscriptions=SUBSCRIBE_ALL))
        client._dispatch("subscription_result", (stale, True))
        self.assertTrue(client.subscription_mask(1) & SUBSCRIBE_MEDIAFILE)

    def test_speex_gain_target_applied(self):
        import ctypes as ct
        from independent_dsp import Processor
        for target in (1, 9600, 32000):
            processor = Processor(False, True, False, target=target)
            self.addCleanup(processor.close)
            value = ct.c_int()
            # SPEEX_PREPROCESS_GET_AGC_TARGET in speex_preprocess.h
            self.assertEqual(processor.dll.speex_preprocess_ctl(processor.pre, 47, ct.byref(value)), 0)
            self.assertEqual(value.value, target)
        for target in (0, 32001, -1):
            with self.assertRaises(ValueError):
                Processor(False, True, False, target=target)

    def test_mic_gate_and_late_room_metadata(self):
        from independent_client import IndependentClient, DEFAULT_OPUS
        client = IndependentClient(Mock(), Mock())
        self.addCleanup(client.stop)
        client.audio.notice = client.notice = Mock()
        client._dispatch("connect_success", dict(user_id=7, voice=True, reason=""))
        self.enterContext(patch("independent_audio._device", side_effect=RuntimeError("No input device")))
        def blocked(reason):
            client.notice.reset_mock()
            self.assertFalse(client.set_mic_enabled(True))
            message = client.notice.call_args.args[0]
            self.assertIn(reason, message)
            if reason != "Deafen":
                self.assertNotIn("deafen", message.lower())
            self.assertIsNone(client.audio.source)

        blocked("No voice channel")
        client._dispatch("membership", (1, 0, []))
        blocked("Waiting for the server")
        room = dict(channel_id=1, channel_type=0, audiocodec="[1,0,1,2]", voice_samples=0)
        def update(**fields):
            room.update(fields)
            client._dispatch("channels", [room.copy()])
        update()
        blocked("Speex")
        update(audiocodec="[3,48000,2,2049,10,1,0,128000,1,0,960,8]")
        blocked("8 frames per packet")
        update(audiocodec=DEFAULT_OPUS, voice_samples=1920)
        self.assertTrue(client.audio.active)
        self.assertFalse(client.audio.enabled)
        client.set_output_muted(True)
        blocked("Deafen")
        client.set_output_muted(False)
        client._account = dict(user_type=1, user_rights=0)
        blocked("server account")
        client._account["user_rights"] = 4096
        update(voiceusers=(7,))
        blocked("operator")
        update(channel_type=4, voiceusers=())
        blocked("classroom")
        update(voiceusers=(4095,))
        blocked("No input device")
        client._dispatch("voice_unavailable", "UDP send failed")
        blocked("UDP send failed")
        client._dispatch("connect_success", dict(user_id=7, voice=False, reason="Encrypted voice unavailable"))
        blocked("Encrypted voice")

    def test_stereo_mixer_preserves_channels(self):
        mixer = Mixer()
        mixer.push(dict(user_id=1, sequence=1, pcm=[4000, -2000] * mixer.samples))
        self.assertEqual(mixer.mix()[0].tolist(), [4000, -2000])

    def test_new_stream_resets_queued_audio(self):
        mixer = Mixer()
        mixer.push(dict(user_id=1, stream=1, sequence=80, pcm=[5000]*mixer.samples))
        mixer.push(dict(user_id=1, stream=2, sequence=0, pcm=[1000]*mixer.samples))
        self.assertEqual(mixer.mix()[0].tolist(), [1000, 1000])
        self.assertFalse(mixer.mix().any())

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

    def test_synthetic_speech_processing(self):
        from independent_dsp import Processor
        rng = np.random.default_rng(42)
        for mode in ("denoise", "agc", "echo"):
            with self.subTest(mode=mode):
                processor = Processor(mode == "denoise", mode == "agc", mode == "echo")
                self.addCleanup(processor.close)
                raw, result = [], []
                previous = np.zeros(480)
                for _ in range(400):
                    samples = rng.normal(0, 1000, 480).astype(np.int16)
                    if mode == "agc":
                        samples = (600*np.sin(np.arange(480)*np.pi/48)).astype(np.int16)
                    elif mode == "echo":
                        processor.playback(np.repeat(samples, 2).tobytes(), 2)
                        samples, previous = previous, samples * .55
                    result.append(processor.process(samples))
                    raw.append(samples)
                ratio = np.std(result[-80:]) / np.std(raw[-80:])
                if mode == "agc":
                    self.assertGreater(ratio, 1.2)
                    self.assertLess(ratio, 8)
                else:
                    self.assertLess(ratio, .5)

    def test_device_removal_and_recovery(self):
        from independent_audio import _device
        from PySide6.QtCore import QObject, Signal
        from types import SimpleNamespace

        with patch("independent_audio.QMediaDevices") as devices:
            devices.audioInputs.return_value = []
            with self.assertRaisesRegex(RuntimeError, "Selected microphone"):
                _device("input", "deadbeef")
            devices.defaultAudioInput.assert_not_called()

        class Source(QObject):
            stateChanged = Signal(object)
            start = Mock()
            stop = Mock()

        source, notice, mute = Source(), Mock(), Mock()
        audio = Audio(Mock(), notice, mute)
        self.addCleanup(audio.joined, False)
        fmt = Mock()
        fmt.channelCount.return_value = 1
        self.enterContext(patch("independent_audio._device", return_value=(None, fmt)))
        self.enterContext(patch("independent_audio.QAudioSource", return_value=source))
        audio.joined(True, 960)
        self.assertTrue(audio.mic(True))
        audio.capture.extend(b"partial")
        source.stateChanged.emit(SimpleNamespace(name="StoppedState"))
        mute.assert_called_once()
        self.assertFalse(audio.enabled)
        self.assertFalse(audio.capture)
        self.assertIsNone(audio.source)
        notice.reset_mock()
        sink = self.enterContext(patch("independent_audio.QAudioSink")).return_value
        writer = Mock()
        writer.write.side_effect = len
        sink.start.side_effect = [None, None, writer]
        sink.bytesFree.return_value = 10000
        sink.format.return_value = fmt
        clock = self.enterContext(patch("independent_audio.time.monotonic"))
        for seq, now in enumerate((10, 11, 12, 13, 14)):
            clock.return_value = now
            audio.mixer.push(dict(user_id=1, sequence=seq, pcm=[1]*960))
            audio.play()
            if now < 14:
                self.assertIsNone(audio.sink)
        notice.assert_called_once()
        self.assertEqual(sink.start.call_count, 3)
        writer.write.assert_called_once()
        self.assertFalse(audio.enabled)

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
        speaker.start.return_value.write.side_effect = len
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
