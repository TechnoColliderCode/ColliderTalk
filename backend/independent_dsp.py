"""SpeexDSP 1.2.1 processor for 10 ms, 48 kHz mono capture blocks."""
from collections import deque
import ctypes as ct
from functools import lru_cache
from pathlib import Path
import sys

import numpy as np

from backend.platforms.runtime import native_library_path

RATE = 48000
FRAME = RATE // 100
# speex_preprocess.h and speex_echo.h
DENOISE, AGC, MAX_GAIN, TARGET = 0, 2, 30, 46
ECHO_RATE = 24


@lru_cache(maxsize=1)
def library():
    path = native_library_path("collider_dsp", Path(__file__).resolve().parents[1],
                               getattr(sys, "_MEIPASS", None))
    dll = ct.CDLL(str(path))
    p, i = ct.c_void_p, ct.c_int
    for name, result, args in (
        ("preprocess_state_init", p, [i, i]), ("echo_state_init", p, [i, i]),
        ("preprocess_state_destroy", None, [p]), ("echo_state_destroy", None, [p]),
        ("preprocess_ctl", i, [p, i, p]), ("echo_ctl", i, [p, i, p]),
        ("preprocess_run", i, [p, p]), ("echo_cancellation", None, [p, p, p, p]),
    ):
        func = getattr(dll, "speex_" + name)
        func.argtypes, func.restype = args, result
    return dll


class Processor:
    def __init__(self, denoise, agc, echo, target=10000):
        if type(target) is not int or not 1 <= target <= 32000:
            raise ValueError("Invalid automatic gain target")
        self.dll = library()
        self.references = deque(maxlen=12)
        self.pre = self.echo = None
        self.silence = np.zeros(FRAME, dtype=np.int16)
        try:
            if denoise or agc:
                self.pre = self.dll.speex_preprocess_state_init(FRAME, RATE)
                if not self.pre:
                    raise RuntimeError("Speech processor unavailable")
                for control, value in ((DENOISE, denoise), (AGC, agc), (MAX_GAIN, 18), (TARGET, target)):
                    if self.dll.speex_preprocess_ctl(self.pre, control, ct.byref(ct.c_int(value))):
                        raise RuntimeError("Speech processor setting unavailable")
            if echo:
                self.echo = self.dll.speex_echo_state_init(FRAME, RATE // 4)
                if not self.echo or self.dll.speex_echo_ctl(self.echo, ECHO_RATE, ct.byref(ct.c_int(RATE))):
                    raise RuntimeError("Echo cancellation unavailable")
        except Exception:
            self.close()
            raise

    def close(self):
        if self.pre:
            self.dll.speex_preprocess_state_destroy(self.pre)
            self.pre = None
        if self.echo:
            self.dll.speex_echo_state_destroy(self.echo)
            self.echo = None
        self.references.clear()

    def playback(self, data, channels):
        if self.echo:
            samples = np.frombuffer(data, dtype="<i2").reshape(-1, channels)
            mono = samples.mean(axis=1).astype(np.int16)
            self.references.extend(mono.reshape(-1, FRAME))

    def process(self, samples):
        data = np.clip(samples, -32768, 32767).astype(np.int16, order="C")
        for block in data.reshape(-1, FRAME):
            if self.echo:
                reference = self.references.popleft() if self.references else self.silence
                output = np.empty_like(block)
                self.dll.speex_echo_cancellation(self.echo, block.ctypes.data,
                                                 reference.ctypes.data, output.ctypes.data)
                block[:] = output
            if self.pre:
                self.dll.speex_preprocess_run(self.pre, block.ctypes.data)
        return data.astype(np.float32)
