"""Render short, sample-free notification sounds without opening an audio device."""
import ast
import math
from pathlib import Path
import struct
import wave

ROOT = Path(__file__).resolve().parents[1]
RATE = 24000
# Pairs use opposite contours for on/off, join/leave and start/stop.
NOTES = {
    "login": (0, 4, 7), "logout": (7, 4, 0), "join_channel": (2, 9), "leave_channel": (9, 2),
    "private_message": (7, 12), "channel_message": (7,), "message_self": (2,),
    "file_tx_complete": (4, 7, 12), "file_update": (4, 7), "connection_lost": (2, -3, -6),
    "question_mode": (0, 7, 9), "mute_all": (4, -3), "unmute_all": (-3, 4),
    "voiceact_on": (7, 11), "voiceact_off": (11, 7), "mic_tx_on": (0, 4),
    "mic_tx_off": (4, 0), "stream_start": (-3, 2, 7), "stream_stop": (7, 2, -3),
}


def render(path, notes, pitch, harmonic):
    path.parent.mkdir(parents=True, exist_ok=True)
    length = RATE // 12
    samples = bytearray()
    for note in notes:
        step = math.tau * pitch * 2 ** (note / 12) / RATE
        for i in range(length):
            envelope = min(1, i / 120) * (1 - i / length) ** 2
            value = math.sin(step * i) + harmonic * math.sin(step * i * 2)
            samples.extend(struct.pack("<h", round(7200 * envelope * value)))
    with wave.open(str(path), "wb") as sound:
        sound.setparams((1, 2, RATE, 0, "NONE", ""))
        sound.writeframes(samples)


def generate(folder):
    tree = ast.parse((ROOT / "backend/sounds.py").read_text(encoding="utf-8"))
    maps = {node.targets[0].id: ast.literal_eval(node.value) for node in tree.body
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)}
    standard, schemes = maps["_BUNDLED_EVENT_FILES"], maps["_SCHEME_EVENT_FILES"]
    if standard.keys() != NOTES.keys() or schemes.keys() != NOTES.keys():
        raise ValueError("Every sound event needs a matching notification")
    for event, notes in NOTES.items():
        render(folder / "standard" / Path(standard[event]).with_suffix(".wav"), notes, 440, .12)
        for name, pitch, harmonic in (("Bell", 554, .38), ("Soft", 330, 0)):
            render(folder / "schemes" / name / schemes[event][0], notes, pitch, harmonic)


if __name__ == "__main__":
    generate(ROOT / "build/notification-tones")
