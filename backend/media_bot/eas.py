"""EAS alert sound helpers for the media bot."""

import math
import os
import struct
import sys
import wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

LEVEL_KEYS = {
    "warning": "eas_warning",
    "watch": "eas_watch",
    "advisory": "eas_advisory",
}

LEVEL_NAMES = {
    "warning": "Warning",
    "watch": "Watch",
    "advisory": "Advisory/Statement",
}

# Attention-signal style tone frequencies (Hz).
_TONES = {
    "warning": (1050.0, 1050.0, 2.2),
    "watch": (853.0, 960.0, 1.4),
    "advisory": (800.0, 800.0, 1.0),
}


def default_tone_path(level):
    """Create (once) a short default alert tone WAV for the level."""
    level = level if level in _TONES else "warning"
    folder = config.DATA_DIR
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception:
        pass
    path = os.path.join(folder, f"eas_default_{level}.wav")
    if os.path.isfile(path) and os.path.getsize(path) > 100:
        return path
    f1, f2, secs = _TONES[level]
    rate = 48000
    frames = int(rate * secs)
    try:
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            data = bytearray()
            for i in range(frames):
                t = i / float(rate)
                freq = f1 if (int(t * 4) % 2 == 0) else f2
                val = int(18000 * math.sin(2 * math.pi * freq * t))
                data += struct.pack("<h", val)
            w.writeframes(bytes(data))
        return path
    except Exception:
        return None


def alert_sound(store, level):
    """Return the uploaded alert sound for the level or a default tone."""
    level = level if level in LEVEL_KEYS else "warning"
    key = LEVEL_KEYS[level]
    try:
        path = str(store.get(key) or "").strip().strip('"')
    except Exception:
        path = ""
    if path and os.path.isfile(path):
        return path
    return default_tone_path(level)


def describe_settings(store):
    out = []
    for level in ("warning", "watch", "advisory"):
        key = LEVEL_KEYS[level]
        try:
            path = str(store.get(key) or "").strip()
        except Exception:
            path = ""
        mark = "set" if path and os.path.isfile(path) else "default tone"
        out.append(f"{LEVEL_NAMES[level]}: {mark}")
    return "; ".join(out)
