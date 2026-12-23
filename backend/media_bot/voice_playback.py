"""Audio bridge for a dedicated independent media bot session.

The FFmpeg player produces 20 ms stereo frames. Only the network session
owner calls pump(), preventing the decoder thread from touching sockets.
"""
import threading
import time

import numpy as np

from .player import AudioPlayer, FRAME_BYTES, SAMPLE_RATE


class VoicePlayback:
    def __init__(self, session):
        self.session = session
        self.channel = session.channel_id
        self.samples = self._check_room()
        self.period = self.samples / SAMPLE_RATE
        self._lock = threading.Lock()
        self._buffer = bytearray()
        self._due = 0.0
        self._finished = False
        self._blocked = False
        self.player = AudioPlayer(pcm_sink=self)
        self.player.on_finished = self._finish

    def _check_room(self):
        room = next((c for c in self.session.channels() if c["channel_id"] == self.channel), {})
        if not self.channel or self.channel != self.session.channel_id or not room.get("voice_samples"):
            raise RuntimeError("Playback requires a supported voice room.")
        account = self.session.account
        if account.get("user_type") != 2 and not account.get("user_rights", 0) & 0x1000:
            raise RuntimeError("Voice transmission permission is required.")
        users = room.get("voiceusers", ())
        classroom = bool(room.get("channel_type", 0) & 4)
        listed = self.session.user_id in users or (classroom and 4095 in users)
        if listed != classroom:
            raise RuntimeError("Voice transmission is restricted in this channel.")
        return room["voice_samples"]

    def offer(self, pcm):
        if len(pcm) != FRAME_BYTES:
            raise ValueError("Expected 20 ms of stereo PCM16.")
        with self._lock:
            if self._blocked or len(self._buffer) >= SAMPLE_RATE:
                return False
            if self.player.volume() == 0:
                self._buffer.extend(bytes(FRAME_BYTES // 2))
                return True
            stereo = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2)
            self._buffer.extend(stereo.mean(axis=1).astype("<i2").tobytes())
            return True

    def silence(self):
        # Prevent queued audio escaping after a live mute.
        with self._lock:
            self._buffer[:] = bytes(len(self._buffer))

    def clear(self):
        with self._lock:
            self._buffer.clear()
            self._due = 0.0
            self._finished = False
            self._blocked = False

    def _finish(self, track):
        with self._lock:
            self._finished = True

    def drained(self):
        with self._lock:
            return self._finished and not self._buffer

    def pump(self):
        """Send at most one due packet, padding the final partial block."""
        now = time.monotonic()
        size = self.samples * 2
        with self._lock:
            if now < self._due or not self._buffer:
                return False
            if len(self._buffer) < size and not self._finished:
                return False
            try:
                if self._check_room() != self.samples:
                    raise RuntimeError("Channel packet duration changed.")
                data = self._buffer[:size].ljust(size, b"\0")
                self.session.send_voice(np.frombuffer(data, dtype="<i2").tolist())
            except Exception:
                self._blocked = True
                self._buffer.clear()
                raise
            del self._buffer[:size]
            self._due = max(self._due + self.period, now + self.period * 0.75) if self._due else now + self.period
            return True
