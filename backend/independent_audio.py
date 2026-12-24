"""Qt device I/O and mono Opus block mixing for the independent client."""
from collections import defaultdict, deque
import time
import wave

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QAudioSource, QMediaDevices

from voice_changer import VoiceChanger
from independent_dsp import Processor

RATE = 48000
SAMPLES = 1920


def sound_devices():
    rows = []
    for kind, devices in (("input", QMediaDevices.audioInputs()), ("output", QMediaDevices.audioOutputs())):
        for dev in devices:
            rows.append({"device_id": bytes(dev.id()).hex(), "name": dev.description(),
                         f"max_{kind}_channels": dev.maximumChannelCount()})
    return rows, 0, 0


def _device(kind, selected):
    inputs = kind == "input"
    devices = QMediaDevices.audioInputs() if inputs else QMediaDevices.audioOutputs()
    if selected in (None, "", 0, "0", -1, "-1"):
        dev = QMediaDevices.defaultAudioInput() if inputs else QMediaDevices.defaultAudioOutput()
    else:
        dev = next((d for d in devices if bytes(d.id()).hex() == selected), None)
        if dev is None:
            name = "microphone" if inputs else "output device"
            raise RuntimeError(f"Selected {name} unavailable. Choose a device in Sound settings.")
    fmt = QAudioFormat()
    fmt.setSampleRate(RATE)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    for channels in ((1, 2) if inputs else (2, 1)):
        fmt.setChannelCount(channels)
        if not dev.isNull() and dev.isFormatSupported(fmt):
            return dev, fmt
    raise RuntimeError(f"No compatible 48 kHz {kind} device")


def pcm16(samples):
    return np.clip(samples, -32768, 32767).astype("<i2").tobytes()


class Mixer:
    def __init__(self):
        self.samples = SAMPLES
        self.frames = defaultdict(lambda: deque(maxlen=5))
        self.levels = {}
        self.muted = set()
        self.stereo = {}
        self.sequence = {}
        self.volume = 1.0

    def push(self, packet):
        uid = packet["user_id"]
        seq = packet["sequence"]
        now = time.monotonic()
        if len(packet["pcm"]) not in (self.samples, self.samples * 2):
            return
        stream = packet.get("stream")
        previous, last, old_stream = self.sequence.get(uid, (None, 0, None))
        if old_stream != stream:
            self.frames.pop(uid, None)
            previous = None
        if previous is not None and now - last < 0.5:
            delta = (seq - previous) & 65535
            if not 0 < delta < 32768:
                return
            if delta in (2, 3):
                for _ in range(delta - 1):
                    self.frames[uid].append(np.zeros(self.samples, dtype=np.float32))
        self.sequence[uid] = seq, now, stream
        if uid not in self.muted:
            self.frames[uid].append(np.asarray(packet["pcm"], dtype=np.float32))

    def mix(self):
        output = np.zeros((self.samples, 2), dtype=np.float32)
        for uid, frames in list(self.frames.items()):
            if not frames:
                del self.frames[uid]
                continue
            frame = frames.popleft()
            if uid not in self.muted:
                left, right = self.stereo.get(uid, (True, True))
                gain = self.levels.get(uid, 1.0)
                channels = frame.reshape(self.samples, -1)
                if left:
                    output[:, 0] += channels[:, 0] * gain
                if right:
                    output[:, 1] += channels[:, -1] * gain
        return output * self.volume


class Audio(QObject):
    """All Qt objects live on the GUI thread. The worker owns the sockets."""

    def __init__(self, transmit, notice, input_failed=None):
        super().__init__()
        self.transmit, self.notice = transmit, notice
        self.input_failed = input_failed
        self.mixer = Mixer()
        self.changer = VoiceChanger(channels=1)
        self.source = self.sink = self.recording = None
        self.input_id = self.output_id = 0
        self.enabled = self.active = self.deaf = self.activation = False
        self.threshold, self.gain = 0.05, 1.0
        self.capture = bytearray()
        self.processor = None
        self.processing = (False, False, False)
        self.agc_target = 10000
        self.retry_at = 0.0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(SAMPLES * 1000 // RATE)
        self.timer.timeout.connect(self.play)

    def set_processing(self, settings):
        options = tuple(bool(settings.get(k, old)) for k, old in zip(
            ("denoise", "agc", "echo_cancellation"), self.processing))
        if options != self.processing:
            self.processing = options
            if self.source:
                self._reset_processor()

    def _reset_processor(self):
        if self.processor:
            self.processor.close()
            self.processor = None
        if self.source and any(self.processing):
            try:
                self.processor = Processor(*self.processing, target=self.agc_target)
            except (OSError, RuntimeError, AttributeError):
                self.notice("Speech processing unavailable. Using unprocessed microphone audio.")

    def configure(self, input_id, output_id):
        self.input_id, self.output_id = input_id, output_id
        self._stop_devices()
        self.retry_at = 0.0
        return self.mic(self.enabled)

    def _stop_devices(self):
        self.mic(False, remember=False)
        self._stop_output()

    def _stop_output(self):
        if self.processor:
            self.processor.references.clear()
        sink, self.sink = self.sink, None
        self.writer = None
        if sink:
            sink.stop()
            sink.deleteLater()

    def _output_failure(self, message):
        self._stop_output()
        if not self.retry_at:
            self.notice(message)
        self.retry_at = time.monotonic() + 2

    def _state_changed(self, state):
        if state.name != "StoppedState":
            return
        device = self.sender()
        if device is not None and device is self.source:
            self._input_failure("Microphone stopped. Check Sound settings and unmute to retry.")
        elif device is not None and device is self.sink:
            self._output_failure("Playback stopped. Retrying when audio arrives.")

    def _input_failure(self, message):
        self.mic(False)
        if self.input_failed:
            self.input_failed()
        self.notice(message)

    def joined(self, active, samples=SAMPLES):
        self.active = active
        self.retry_at = 0.0
        self._stop_devices()
        self.mixer.frames.clear()
        self.mixer.sequence.clear()
        if active:
            self.mixer.samples = samples
            self.timer.setInterval(samples * 1000 // RATE)
            self.timer.start()
            self.mic(self.enabled)
        else:
            self.timer.stop()
            self.stop_recording()

    def mic(self, enabled, remember=True):
        if remember:
            self.enabled = bool(enabled)
        if not enabled or not self.active or self.deaf:
            if self.source:
                source, self.source = self.source, None
                self.reader = None
                source.stop()
                source.deleteLater()
            self._reset_processor()
            self.capture.clear()
            return True
        if self.source:
            return True
        try:
            dev, fmt = _device("input", self.input_id)
            self.channels = fmt.channelCount()
            self.source = QAudioSource(dev, fmt, self)
            self.reader = self.source.start()
            if not self.reader:
                raise RuntimeError("Unable to open microphone")
            self._reset_processor()
            self.source.stateChanged.connect(self._state_changed)
            self.reader.readyRead.connect(self.read_input)
            return True
        except RuntimeError as exc:
            self._input_failure(str(exc))
            return False

    def read_input(self):
        if not self.source or not self.enabled or self.deaf:
            return
        try:
            raw = bytes(self.reader.readAll())
        except RuntimeError as exc:
            self._input_failure(str(exc))
            return
        if not self.source:
            return
        self.capture.extend(raw)
        count = self.mixer.samples * self.channels * 2
        while len(self.capture) >= count:
            data = bytes(self.capture[:count])
            del self.capture[:count]
            samples = np.frombuffer(data, dtype="<i2").reshape(-1, self.channels).mean(axis=1) * self.gain
            if self.processor:
                samples = self.processor.process(samples)
            if self.activation and np.max(np.abs(samples)) < self.threshold * 32768:
                continue
            processed = self.changer.process_bytes(pcm16(samples), RATE, 1)
            self.transmit(np.frombuffer(processed, dtype="<i2").tolist())

    def play(self):
        if not self.mixer.frames and not self.recording:
            return
        stereo = self.mixer.mix()
        if self.recording:
            try:
                self.recording.writeframesraw(pcm16(stereo))
            except OSError:
                self.stop_recording()
                self.notice("Recording stopped because the audio file could not be written.")
        if self.deaf or time.monotonic() < self.retry_at:
            return
        try:
            if not self.sink:
                dev, fmt = _device("output", self.output_id)
                self.sink = QAudioSink(dev, fmt, self)
                self.sink.setBufferSize(4 * self.mixer.samples * fmt.channelCount() * 2)
                self.writer = self.sink.start()
                if not self.writer:
                    raise RuntimeError("Unable to open speakers")
                self.sink.stateChanged.connect(self._state_changed)
            channels = self.sink.format().channelCount()
            data = pcm16(stereo if channels == 2 else stereo.mean(axis=1))
            if self.sink.bytesFree() >= len(data):
                written = self.writer.write(data)
                if written != len(data):
                    raise RuntimeError("Audio output write failed")
                if self.processor:
                    self.processor.playback(data, channels)
                self.retry_at = 0.0
        except RuntimeError as exc:
            self._output_failure(str(exc))

    def start_recording(self, path):
        if self.recording or not self.active:
            return False
        try:
            self.recording = wave.open(str(path), "wb")
            self.recording.setparams((2, 2, RATE, 0, "NONE", ""))
            return True
        except OSError:
            self.recording = None
            return False

    def stop_recording(self):
        if self.recording:
            file, self.recording = self.recording, None
            try:
                file.close()
            except OSError:
                self.notice("Could not finish writing the recording.")
                return False
        return True
