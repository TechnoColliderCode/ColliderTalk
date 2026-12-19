"""Real-time voice changer DSP ported from TeamTalk X.

TeamTalk X ships 25 voice effects plus an Echo & Reverb settings dialog.
The original app is closed-source, so the effect list, names and settings
are ported 1:1 and the audio processing is implemented here from scratch
using numpy (pitch shifting, ring modulation, filters, echo, reverb, ...).

The module processes raw PCM16 audio blocks as delivered by the TeamTalk5
SDK (TT_EnableAudioBlockEvent with TT_LOCAL_USERID).
"""

import math

import numpy as np


# Same order and labels as TeamTalk X's "Voice Effects" dialog.
VOICE_EFFECTS = [
    ("normal", "Normal"),
    ("echo_reverb", "Echo & Reverb"),
    ("deep_voice", "Deep Voice"),
    ("chipmunk", "Chipmunk"),
    ("robot", "Robot"),
    ("walkie_talkie", "Walkie Talkie"),
    ("megaphone", "Megaphone"),
    ("monster", "Monster"),
    ("alien", "Alien"),
    ("underwater", "Underwater"),
    ("chorus", "Chorus"),
    ("telephone", "Telephone"),
    ("ghost", "Ghost"),
    ("whisper", "Whisper"),
    ("harmony", "Harmony"),
    ("vibrato", "Vibrato"),
    ("flanger", "Flanger"),
    ("old_tape", "Old Tape"),
    ("eight_bit", "8 Bit"),
    ("titan", "Titan"),
    ("cyber_droid", "Cyber Droid"),
    ("crystal_fairy", "Crystal Fairy"),
    ("dark_choir", "Dark Choir"),
    ("space_comms", "Space Comms"),
    ("glitch", "Glitch"),
]

EFFECT_LABELS = dict(VOICE_EFFECTS)

# Old ColliderTalk effect keys -> TeamTalk X effect keys.
_ALIASES = {
    "none": "normal",
    "deep": "deep_voice",
    "pitch_up": "chipmunk",
    "pitch_down": "deep_voice",
    "echo": "echo_reverb",
}

DEFAULT_ECHO_REVERB = {
    "voice_echo_enabled": True,
    "voice_reverb_enabled": True,
    "voice_echo_level": 100,
    "voice_reverb_level": 100,
    "voice_reverb_room_size": 100,
}


def normalize_effect(name):
    name = (name or "normal").strip().lower()
    name = _ALIASES.get(name, name)
    if name not in EFFECT_LABELS:
        name = "normal"
    return name


_POW_CACHE = {}


def _pow_table(base, length):
    key = (round(base, 9), int(length))
    arr = _POW_CACHE.get(key)
    if arr is None:
        arr = np.power(base, np.arange(int(length), dtype=np.float64))
        if len(_POW_CACHE) > 256:
            _POW_CACHE.clear()
        _POW_CACHE[key] = arr
    return arr


def _one_pole_lowpass(x, cutoff, sr, state=None):
    """Streaming one-pole low-pass via truncated impulse response (FFT-free).

    y[n] = (1-a) * x[n] + a * y[n-1]. The impulse response h[k] = (1-a)a^k
    is truncated where its tail is below 1e-5 and applied per block with
    overlap carried in `state` (last K-1 input samples).
    """
    n, ch = x.shape
    cutoff = max(10.0, min(float(cutoff), sr * 0.45))
    a = math.exp(-2.0 * math.pi * cutoff / sr)
    if a < 1e-6:
        return x.copy(), state
    if a > 0.999999:
        k_len = 1
    else:
        k_len = int(math.ceil(math.log(1e-5) / math.log(a)))
        k_len = max(1, min(4096, k_len))
    if k_len == 1:
        return (x * (1.0 - a)).astype(np.float32), state
    h = ((1.0 - a) * np.power(a, np.arange(k_len, dtype=np.float64))).astype(np.float32)
    tail_len = k_len - 1
    prev = state
    if prev is None or prev.shape[0] != tail_len or prev.shape[1] != ch:
        prev = np.zeros((tail_len, ch), dtype=np.float32)
    full = np.vstack([prev, x]).astype(np.float32)
    out = np.empty_like(x)
    if k_len > 64:
        total_len = full.shape[0] + k_len - 1
        nfft = 1 << (total_len - 1).bit_length()
        h_f = np.fft.rfft(h.astype(np.float64), nfft)
        for c in range(ch):
            conv = np.fft.irfft(np.fft.rfft(full[:, c].astype(np.float64), nfft) * h_f, nfft)
            out[:, c] = conv[tail_len:tail_len + n]
    else:
        for c in range(ch):
            out[:, c] = np.convolve(full[:, c], h, mode="valid")
    return out, full[-tail_len:].copy()


def _highpass(x, cutoff, sr, state=None):
    low, st = _one_pole_lowpass(x, cutoff, sr, state)
    return x - low, st


class _PitchShifter:
    """Vectorised dual-tap granular pitch shifter (duration preserved)."""

    def __init__(self, channels, sr):
        self.channels = channels
        self.sr = sr
        self.ratio = 1.0
        self.phase = 0.0
        self.grain = max(64, int(sr * 0.045))
        self.hist = np.zeros((self.grain + 2, channels), dtype=np.float32)

    def set_ratio(self, ratio):
        ratio = max(0.25, min(4.0, float(ratio)))
        if abs(ratio - self.ratio) > 1e-6:
            self.ratio = ratio
            self.phase = 0.0
            self.hist = np.zeros((self.grain + 2, self.channels), dtype=np.float32)

    def process(self, x):
        if abs(self.ratio - 1.0) < 1e-4:
            return x
        n, ch = x.shape
        grain = self.grain
        H = grain + 2
        combined = np.vstack([self.hist, x]).astype(np.float32)
        total = combined.shape[0]
        w = (H + np.arange(n, dtype=np.float64))[:, None]
        cycle = max(16.0, grain / abs(self.ratio - 1.0))
        dphase = 1.0 / cycle
        t = np.arange(n, dtype=np.float64)
        p0 = self.phase
        up = self.ratio > 1.0
        out = np.zeros_like(x)
        max_pos = total - 1.0001
        for offset in (0.0, 0.5):
            tp = (p0 + offset + dphase * t) % 1.0
            wgt = (0.5 - 0.5 * np.cos(2.0 * math.pi * tp)).astype(np.float32)
            delay = grain * (1.0 - tp) if up else grain * tp
            pos = np.clip(w - delay[:, None], 0.0, max_pos)
            i0 = pos.astype(np.int64)
            frac = (pos - i0).astype(np.float32)
            i1 = np.minimum(i0 + 1, total - 1)
            vals = combined[i0[:, 0]] * (1.0 - frac) + combined[i1[:, 0]] * frac
            out += wgt[:, None] * vals
        self.hist = combined[-H:].copy()
        self.phase = float((p0 + dphase * n) % 1.0)
        return out


class _ModDelay:
    """Vectorised modulated fractional delay line."""

    def __init__(self, channels, sr, max_ms=80.0):
        self.sr = sr
        self.channels = channels
        self.cap = max(64, int(sr * max_ms / 1000.0) + 8)
        self.hist = np.zeros((self.cap, channels), dtype=np.float32)
        self.phase = 0.0

    def reset(self):
        self.hist = np.zeros((self.cap, self.channels), dtype=np.float32)
        self.phase = 0.0

    def process(self, x, base_ms, depth_ms, rate_hz, mix, feedback=0.0,
                wet_only=False):
        n, ch = x.shape
        H = self.cap
        combined = np.vstack([self.hist, x]).astype(np.float32)
        total = combined.shape[0]
        sr = self.sr
        base = base_ms * sr / 1000.0
        depth = depth_ms * sr / 1000.0
        tp = self.phase + (2.0 * math.pi * rate_hz / sr) * np.arange(n, dtype=np.float64)
        delay = base + depth * np.sin(tp)
        w = H + np.arange(n, dtype=np.float64)
        max_pos = total - 1.0001

        def _read(pos):
            pos = np.clip(pos, 0.0, max_pos)
            i0 = pos.astype(np.int64)
            frac = (pos - i0).astype(np.float32)
            i1 = np.minimum(i0 + 1, total - 1)
            return (combined[i0] * (1.0 - frac[:, None])
                    + combined[i1] * frac[:, None])

        wet = _read(w - delay)
        if feedback:
            wet = wet + float(feedback) * _read(w - delay * 0.5)
        if wet_only:
            out = wet
        else:
            out = x * (1.0 - mix * 0.5) + wet * mix
        self.hist = combined[-H:].copy()
        self.phase = float((self.phase + (2.0 * math.pi * rate_hz / sr) * n) % (2.0 * math.pi * 1000.0))
        return out.astype(np.float32)


class _Comb:
    """Block-vectorised feedback comb filter."""

    def __init__(self, delay, feedback, channels):
        self.d = max(1, int(delay))
        self.fb = float(feedback)
        self.channels = channels
        self.hist = np.zeros((self.d, channels), dtype=np.float32)

    def process(self, x):
        n, ch = x.shape
        D = self.d
        ext = np.empty((D + n, ch), dtype=np.float32)
        ext[:D] = self.hist
        out = ext[D:]
        for o in range(0, n, D):
            L = min(D, n - o)
            d = ext[o:o + L]
            out[o:o + L] = x[o:o + L] + self.fb * d
            ext[D + o:D + o + L] = out[o:o + L]
        self.hist = ext[n:D + n].copy()
        return out


class _Allpass:
    """Block-vectorised Schroeder all-pass filter."""

    def __init__(self, delay, gain, channels):
        self.d = max(1, int(delay))
        self.g = float(gain)
        self.channels = channels
        self.hist = np.zeros((self.d, channels), dtype=np.float32)

    def process(self, x):
        n, ch = x.shape
        D = self.d
        ext = np.empty((D + n, ch), dtype=np.float32)
        ext[:D] = self.hist
        out = np.empty_like(x)
        for o in range(0, n, D):
            L = min(D, n - o)
            d = ext[o:o + L]
            v = x[o:o + L] + self.g * d
            out[o:o + L] = d - self.g * v
            ext[D + o:D + o + L] = v
        self.hist = ext[n:D + n].copy()
        return out


class _Echo:
    """Block-vectorised feedback echo."""

    def __init__(self, channels, sr, delay_ms=260.0, feedback=0.4):
        self.sr = sr
        self.d = max(16, int(sr * delay_ms / 1000.0))
        self.fb = float(feedback)
        self.channels = channels
        self.hist = np.zeros((self.d, channels), dtype=np.float32)

    def process(self, x, wet):
        n, ch = x.shape
        D = self.d
        ext = np.empty((D + n, ch), dtype=np.float32)
        ext[:D] = self.hist
        out = np.empty_like(x)
        for o in range(0, n, D):
            L = min(D, n - o)
            d = ext[o:o + L]
            v = x[o:o + L] + self.fb * d
            out[o:o + L] = x[o:o + L] + wet * d
            ext[D + o:D + o + L] = v
        self.hist = ext[n:D + n].copy()
        return out


class _Reverb:
    """Small Schroeder reverb: 4 vectorised combs + 2 all-pass filters."""

    COMB_MS = (29.7, 37.1, 41.1, 43.7)
    ALLPASS_MS = (5.0, 1.7)

    def __init__(self, channels, sr, room=0.5):
        self.channels = channels
        self.sr = sr
        self._build(room)

    def _build(self, room):
        room = max(0.0, min(1.0, room))
        scale = 0.55 + 0.95 * room
        fb = 0.70 + 0.24 * room
        self.combs = [_Comb(max(8, int(self.sr * ms * scale / 1000.0)), fb, self.channels)
                      for ms in self.COMB_MS]
        self.allpasses = [_Allpass(max(4, int(self.sr * ms * scale / 1000.0)), 0.5, self.channels)
                          for ms in self.ALLPASS_MS]

    def process(self, x):
        acc = np.zeros_like(x)
        for comb in self.combs:
            acc += comb.process(x)
        acc *= 0.25
        for ap in self.allpasses:
            acc = ap.process(acc)
        return acc


class VoiceChanger:
    """Stateful mono/stereo voice effect processor."""

    def __init__(self, effect="normal", echo_reverb=None, sample_rate=48000, channels=2):
        self.effect = "normal"
        self.echo_reverb = dict(DEFAULT_ECHO_REVERB)
        if echo_reverb:
            self.echo_reverb.update(echo_reverb)
        self.sample_rate = int(sample_rate)
        self.channels = int(channels)
        self._pitch = None
        self._mods = {}
        self._echo = None
        self._reverb = None
        self._filters = {}
        self._ring_phase = 0.0
        self._lfo_phase = 0.0
        self._noise_rng = np.random.default_rng(12345)
        self._last_effect = None
        self.set_effect(effect, self.echo_reverb)

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    def set_effect(self, effect, echo_reverb=None):
        effect = normalize_effect(effect)
        if echo_reverb is not None:
            self.echo_reverb.update({k: echo_reverb.get(k, v)
                                     for k, v in self.echo_reverb.items()})
        if effect != self.effect or effect != self._last_effect:
            self._reset_state()
        self.effect = effect
        self._last_effect = effect

    def set_echo_reverb(self, cfg):
        changed = False
        for key in list(self.echo_reverb.keys()):
            if key in cfg and cfg[key] != self.echo_reverb[key]:
                self.echo_reverb[key] = cfg[key]
                changed = True
        if changed and self.effect == "echo_reverb":
            self._reset_state()

    def is_active(self):
        return self.effect != "normal"

    def _reset_state(self):
        self._pitch = None
        self._mods = {}
        self._echo = None
        self._reverb = None
        self._filters = {}
        self._ring_phase = 0.0
        self._lfo_phase = 0.0

    def _ensure_state(self, sr, ch):
        if sr != self.sample_rate or ch != self.channels:
            self.sample_rate = sr
            self.channels = ch
            self._reset_state()

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    def process_bytes(self, pcm_bytes, sample_rate=48000, channels=2):
        """PCM16 little endian in -> PCM16 little endian out, same length."""
        if not pcm_bytes:
            return b""
        sr = int(sample_rate or 48000)
        ch = max(1, int(channels or 1))
        self._ensure_state(sr, ch)
        n_frames = len(pcm_bytes) // (2 * ch)
        if n_frames <= 0:
            return pcm_bytes
        raw = np.frombuffer(pcm_bytes[:n_frames * 2 * ch], dtype="<i2")
        x = (raw.reshape(-1, ch).astype(np.float32)) / 32768.0
        y = self.process_array(x, sr)
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
        y = np.clip(y, -1.0, 1.0)
        out = (y * 32767.0).astype("<i2")
        tail = pcm_bytes[n_frames * 2 * ch:]
        return out.tobytes() + bytes(tail)

    def process_array(self, x, sample_rate=None):
        sr = int(sample_rate or self.sample_rate)
        ch = x.shape[1]
        self._ensure_state(sr, ch)
        fx = self.effect
        if fx == "normal":
            return x
        if fx == "echo_reverb":
            return self._fx_echo_reverb(x)
        if fx == "deep_voice":
            return self._fx_pitch(x, 0.82, lowpass=4200.0, gain=1.05)
        if fx == "chipmunk":
            return self._fx_pitch(x, 1.38)
        if fx == "robot":
            return self._fx_robot(x)
        if fx == "walkie_talkie":
            return self._fx_walkie(x)
        if fx == "megaphone":
            return self._fx_megaphone(x)
        if fx == "monster":
            return self._fx_monster(x)
        if fx == "alien":
            return self._fx_alien(x)
        if fx == "underwater":
            return self._fx_underwater(x)
        if fx == "chorus":
            return self._fx_chorus(x)
        if fx == "telephone":
            return self._fx_telephone(x)
        if fx == "ghost":
            return self._fx_ghost(x)
        if fx == "whisper":
            return self._fx_whisper(x)
        if fx == "harmony":
            return self._fx_harmony(x)
        if fx == "vibrato":
            return self._fx_vibrato(x)
        if fx == "flanger":
            return self._fx_flanger(x)
        if fx == "old_tape":
            return self._fx_old_tape(x)
        if fx == "eight_bit":
            return self._fx_eight_bit(x)
        if fx == "titan":
            return self._fx_titan(x)
        if fx == "cyber_droid":
            return self._fx_cyber_droid(x)
        if fx == "crystal_fairy":
            return self._fx_crystal_fairy(x)
        if fx == "dark_choir":
            return self._fx_dark_choir(x)
        if fx == "space_comms":
            return self._fx_space_comms(x)
        if fx == "glitch":
            return self._fx_glitch(x)
        return x

    # ------------------------------------------------------------------
    # Building blocks
    # ------------------------------------------------------------------
    def _band(self, x, lo, hi, tag="b"):
        sr = self.sample_rate
        fkey = ("hp", tag)
        out, self._filters[fkey] = _highpass(x, lo, sr, self._filters.get(fkey))
        lkey = ("lp", tag)
        out, self._filters[lkey] = _one_pole_lowpass(out, hi, sr, self._filters.get(lkey))
        return out

    def _lowpass(self, x, cutoff):
        key = ("lp", "single")
        out, self._filters[key] = _one_pole_lowpass(x, cutoff, self.sample_rate,
                                                    self._filters.get(key))
        return out

    def _highpass(self, x, cutoff):
        key = ("hp", "single")
        out, self._filters[key] = _highpass(x, cutoff, self.sample_rate,
                                            self._filters.get(key))
        return out

    def _pitch_shift(self, x, ratio):
        if self._pitch is None:
            self._pitch = _PitchShifter(x.shape[1], self.sample_rate)
        self._pitch.set_ratio(ratio)
        return self._pitch.process(x)

    def _pitch_voice(self, x, ratio):
        """Extra independent pitch shifter (for multi-voice effects)."""
        key = ("pitch", ratio)
        ps = self._mods.get(key)
        if ps is None:
            ps = _PitchShifter(x.shape[1], self.sample_rate)
            ps.set_ratio(ratio)
            self._mods[key] = ps
        else:
            ps.set_ratio(ratio)
        return ps.process(x)

    def _ring(self, x, freq_hz, depth=0.85):
        n, ch = x.shape
        sr = self.sample_rate
        inc = 2.0 * math.pi * freq_hz / sr
        p = self._ring_phase
        phases = p + inc * np.arange(n, dtype=np.float64)
        carrier = np.sin(phases).astype(np.float32)
        self._ring_phase = float((p + inc * n) % (2.0 * math.pi))
        return x * (1.0 - depth) + x * carrier[:, None] * depth

    def _saturate(self, x, drive=1.0):
        return np.tanh(x * drive).astype(np.float32)

    def _apply_echo(self, x, wet, delay_ms=260.0, feedback=0.42):
        if self._echo is None:
            self._echo = _Echo(x.shape[1], self.sample_rate, delay_ms, feedback)
        return self._echo.process(x, max(0.0, min(1.0, float(wet))))

    def _apply_reverb(self, x, wet, room=None):
        if self._reverb is None:
            if room is None:
                room = float(self.echo_reverb.get("voice_reverb_room_size", 100)) / 100.0
            self._reverb = _Reverb(x.shape[1], self.sample_rate, room)
        rev = self._reverb.process(x)
        return x + rev * wet

    def _mod_delay_fx(self, x, base_ms, depth_ms, rate_hz, mix,
                      feedback=0.0, wet_only=False, slot=0):
        key = ("mod", slot)
        md = self._mods.get(key)
        if md is None:
            md = _ModDelay(x.shape[1], self.sample_rate, max_ms=80.0)
            self._mods[key] = md
        return md.process(x, base_ms, depth_ms, rate_hz, mix, feedback, wet_only)

    # ------------------------------------------------------------------
    # TeamTalk X effects
    # ------------------------------------------------------------------
    def _fx_echo_reverb(self, x):
        cfg = self.echo_reverb
        y = x
        if cfg.get("voice_echo_enabled", True):
            echo_level = max(0.0, min(100.0, float(cfg.get("voice_echo_level", 100)))) / 100.0
            y = self._apply_echo(y, wet=0.65 * echo_level, feedback=0.30 + 0.25 * echo_level)
        if cfg.get("voice_reverb_enabled", True):
            rev_level = max(0.0, min(100.0, float(cfg.get("voice_reverb_level", 100)))) / 100.0
            y = self._apply_reverb(y, wet=0.55 * rev_level)
        return y

    def _fx_pitch(self, x, ratio, lowpass=None, gain=1.0, reverb=0.0):
        y = self._pitch_shift(x, ratio)
        if lowpass:
            y = self._lowpass(y, lowpass)
        if reverb:
            y = self._apply_reverb(y, reverb)
        return y * gain

    def _fx_robot(self, x):
        y = self._band(x, 160.0, 4200.0)
        y = self._ring(y, 62.0, depth=0.9)
        y = self._mod_delay_fx(y, base_ms=1.8, depth_ms=0.2, rate_hz=0.1,
                               mix=0.35, feedback=0.55, slot=1)
        return self._saturate(y, 1.6) * 1.25

    def _fx_walkie(self, x):
        y = self._band(x, 420.0, 2600.0, tag="a")
        y = self._band(y, 420.0, 2600.0, tag="b")
        y = self._saturate(y, 2.6)
        noise = self._noise_rng.normal(0.0, 1.0, x.shape).astype(np.float32)
        return y * 1.35 + noise * 0.006

    def _fx_megaphone(self, x):
        y = self._band(x, 500.0, 3600.0)
        y = self._saturate(y, 2.4) * 1.6
        return self._apply_echo(y, wet=0.16, delay_ms=110.0, feedback=0.22)

    def _fx_monster(self, x):
        y = self._pitch_shift(x, 0.62)
        y = self._lowpass(y, 2600.0)
        y = self._saturate(y, 1.8)
        y = self._apply_reverb(y, 0.28)
        return y * 1.1

    def _fx_alien(self, x):
        y = self._pitch_shift(x, 1.14)
        y = self._ring(y, 185.0, depth=0.8)
        return self._highpass(y, 350.0) * 1.15

    def _fx_underwater(self, x):
        y = self._lowpass(x, 620.0)
        y = self._lowpass(y, 620.0)
        n, ch = y.shape
        sr = self.sample_rate
        phase = self._lfo_phase
        inc = 2.0 * math.pi * 0.75 / sr
        lfo = (0.72 + 0.28 * np.sin(phase + inc * np.arange(n))).astype(np.float32)
        self._lfo_phase = float((phase + inc * n) % (2.0 * math.pi * 1000.0))
        return y * lfo[:, None] * 1.2

    def _fx_chorus(self, x):
        y = self._mod_delay_fx(x, base_ms=16.0, depth_ms=4.5, rate_hz=0.6,
                               mix=0.65, slot=1)
        y2 = self._mod_delay_fx(y, base_ms=24.0, depth_ms=5.0, rate_hz=0.9,
                                mix=0.45, slot=2)
        return y2 * 1.1

    def _fx_telephone(self, x):
        y = self._band(x, 360.0, 3000.0, tag="a")
        y = self._band(y, 360.0, 3000.0, tag="b")
        return self._saturate(y, 2.0) * 1.3

    def _fx_ghost(self, x):
        y = self._pitch_shift(x, 0.9)
        y = self._apply_echo(y, 0.5, delay_ms=330.0, feedback=0.45)
        return self._apply_reverb(y, 0.35) * 1.05

    def _fx_whisper(self, x):
        y = self._highpass(x, 1300.0) * 0.85
        noise = self._noise_rng.normal(0.0, 1.0, x.shape).astype(np.float32)
        env = np.abs(x).mean(axis=1, keepdims=True)
        return y + noise * env * 0.28

    def _fx_harmony(self, x):
        hi = self._pitch_voice(x, 1.26)
        lo = self._pitch_voice(x, 0.84)
        return x * 0.65 + hi * 0.28 + lo * 0.28

    def _fx_vibrato(self, x):
        return self._mod_delay_fx(x, base_ms=6.0, depth_ms=2.2, rate_hz=5.5,
                                  mix=1.0, wet_only=True, slot=1) * 1.05

    def _fx_flanger(self, x):
        y = self._mod_delay_fx(x, base_ms=1.6, depth_ms=1.4, rate_hz=0.33,
                               mix=0.75, feedback=0.45, slot=1)
        return y * 1.1

    def _fx_old_tape(self, x):
        y = self._mod_delay_fx(x, base_ms=3.0, depth_ms=1.8, rate_hz=0.7,
                               mix=1.0, wet_only=True, slot=1)
        y = self._mod_delay_fx(y, base_ms=1.2, depth_ms=0.35, rate_hz=7.5,
                               mix=1.0, wet_only=True, slot=2)
        y = self._lowpass(y, 3600.0)
        y = self._saturate(y, 1.25)
        noise = self._noise_rng.normal(0.0, 1.0, x.shape).astype(np.float32)
        return y * 0.95 + noise * 0.004

    def _fx_eight_bit(self, x):
        n, ch = x.shape
        step = max(1, int(self.sample_rate / 8000))
        idx = (np.arange(n) // step) * step
        held = x[np.clip(idx, 0, n - 1)]
        levels = 16.0
        q = np.round(held * levels) / levels
        return q.astype(np.float32) * 1.1

    def _fx_titan(self, x):
        y = self._pitch_shift(x, 0.55)
        y = self._lowpass(y, 2400.0)
        y = self._saturate(y, 1.4)
        return self._apply_reverb(y, 0.32) * 1.25

    def _fx_cyber_droid(self, x):
        y = self._pitch_shift(x, 1.06)
        y = self._ring(y, 112.0, depth=0.75)
        y = self._mod_delay_fx(y, base_ms=2.6, depth_ms=1.2, rate_hz=0.8,
                               mix=0.5, feedback=0.4, slot=1)
        y = self._band(y, 250.0, 5000.0)
        return self._saturate(y, 1.6) * 1.15

    def _fx_crystal_fairy(self, x):
        y = self._pitch_shift(x, 1.3)
        y = self._highpass(y, 450.0)
        y = self._apply_echo(y, 0.4, delay_ms=180.0, feedback=0.35)
        return y * 1.05

    def _fx_dark_choir(self, x):
        a = self._pitch_voice(x, 0.72)
        b = self._pitch_voice(x, 0.84)
        c = self._pitch_voice(x, 0.93)
        y = a * 0.45 + b * 0.35 + c * 0.3
        y = self._lowpass(y, 3200.0)
        y = self._apply_reverb(y, 0.45)
        return y * 1.2

    def _fx_space_comms(self, x):
        y = self._band(x, 700.0, 2300.0)
        y = self._ring(y, 28.0, depth=0.3)
        y = self._saturate(y, 1.5)
        y = self._apply_echo(y, 0.55, delay_ms=440.0, feedback=0.48)
        noise = self._noise_rng.normal(0.0, 1.0, x.shape).astype(np.float32)
        return y * 1.2 + noise * 0.012

    def _fx_glitch(self, x):
        n, ch = x.shape
        sr = self.sample_rate
        y = x.copy()
        win = max(1, int(sr * 0.06))
        for start in range(0, n, win):
            idx = start // win
            r = (idx * 2654435761) & 0xFFFFFFFF
            mode = (r >> 8) % 4
            seg = y[start:start + win]
            if mode == 0 and len(seg) > 1:
                half = len(seg) // 2
                seg[half:] = seg[:len(seg) - half]
            elif mode == 1:
                seg[:] = np.round(seg * 8.0) / 8.0
            elif mode == 2:
                seg[:] = np.tanh(seg * 4.0) * 0.9
            else:
                seg[:] = seg * 0.5 + np.roll(seg, 43, axis=0) * 0.7
        return y * 1.05
