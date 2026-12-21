"""Bot Clock time-voice packs and time announcement clip builder.

Packs live in DATA_DIR/Bot Clock/Time, Time 1, Time 2, ...
Each pack can use flat files (hrsHH.mp3, minMM.mp3, hrsHH_o.mp3), or
subfolders Hour/, Minute/, Hourly/, raw/ or voice/ like PareKoy.
"""

import os
import re
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config
from screen_recorder import find_ffmpeg

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def bot_clock_dir():
    return os.path.join(config.DATA_DIR, "Bot Clock")


def scan_packs(base=None):
    base = base or bot_clock_dir()
    packs = {}
    try:
        names = os.listdir(base)
    except Exception:
        return packs
    for name in names:
        full = os.path.join(base, name)
        if not os.path.isdir(full):
            continue
        low = name.strip().lower()
        if low == "time":
            packs[0] = full
            continue
        m = re.match(r"^time\s+(\d+)$", low)
        if m:
            try:
                idx = int(m.group(1))
            except Exception:
                continue
            if idx > 0:
                packs[idx] = full
    return packs


def pack_label(index):
    return "Time" if int(index) == 0 else f"Time {int(index)}"


def list_packs_text(active_index=0):
    packs = scan_packs()
    if not packs:
        return ("⚠ No 'Bot Clock' voice pack detected — create a 'Bot Clock' folder in the "
                "ColliderTalk data folder, then add a subfolder named 'Time' (with hrsXX/minXX.mp3 files).")
    lines = ["📁 Bot Clock voice packs:"]
    active_index = int(active_index or 0)
    for idx in sorted(packs.keys()):
        mark = "✅" if idx == active_index else "▫"
        name = pack_label(idx)
        cmd = "tm" if idx == 0 else f"tm{idx}"
        lines.append(f"{mark} {name} — {cmd}")
    return "\n".join(lines)


def _index_pack(pack_dir):
    """Map lowercase relative path -> full path (root plus one subfolder level)."""
    index = {}
    try:
        for name in os.listdir(pack_dir):
            full = os.path.join(pack_dir, name)
            if os.path.isfile(full):
                index[name.lower()] = full
            elif os.path.isdir(full):
                try:
                    for sub in os.listdir(full):
                        subfull = os.path.join(full, sub)
                        if os.path.isfile(subfull):
                            index[(name + "/" + sub).lower()] = subfull
                except Exception:
                    pass
    except Exception:
        pass
    return index


def _pick(index, *names):
    for n in names:
        p = index.get(str(n).lower())
        if p:
            return p
    return None


def _all_exist(index, names):
    paths = [_pick(index, n) for n in names]
    if all(paths):
        return paths
    return None


def time_clip_paths(pack_dir, hour, minute):
    """Return a list of clip paths for the given time, or None."""
    index = _index_pack(pack_dir)
    if not index:
        return None
    HH = f"{int(hour):02d}"
    MM = f"{int(minute):02d}"
    h12 = int(hour) % 12 or 12
    ampm = "am" if int(hour) < 12 else "pm"

    # A) Flat layout: hrsHH_o.mp3 at the hour, else hrsHH.mp3 + minMM.mp3.
    if int(minute) == 0:
        p = _pick(index, f"hrs{HH}_o.mp3", f"hrs{HH}_o.ogg", f"hrs{HH}_o.wav")
        if p:
            return [p]
    p = _all_exist(index, [f"hrs{HH}.mp3", f"min{MM}.mp3"])
    if p:
        return p

    # B) Hour/ + Minute/ folders.
    hour_file = _pick(index, f"Hour/{int(hour)}.mp3", f"Hour/{HH}.mp3", f"hour/{int(hour)}.mp3", f"hour/{HH}.mp3")
    minute_file = _pick(index, f"Minute/{int(minute)}.mp3", f"Minute/{MM}.mp3", f"minute/{int(minute)}.mp3", f"minute/{MM}.mp3")
    if int(minute) == 0:
        hourly = _pick(index, f"Hourly/{HH}00.mp3", f"hourly/{HH}00.mp3")
        if hourly and hour_file:
            return [hourly, hour_file]
        if hour_file:
            return [hour_file]
    if hour_file and minute_file:
        return [hour_file, minute_file]

    # C) raw/now.mp3 or raw/h_HH.mp3 + raw/m_MM.mp3.
    now = _pick(index, "raw/now.mp3")
    if now:
        return [now]
    raw = _all_exist(index, [f"raw/h_{int(hour)}.mp3", f"raw/m_{int(minute)}.mp3"])
    if raw:
        return raw

    # D) English voice layout: voice/it is.mp3 + voice/<hour12>.mp3 + am/pm.
    hour_word = _pick(index, f"voice/{h12}.mp3")
    ampm_file = _pick(index, f"voice/{ampm}.mp3")
    intro = _pick(index, "voice/it is.mp3", "voice/it's.mp3")
    if hour_word and ampm_file and intro:
        if int(minute) == 0:
            return [intro, hour_word, ampm_file]
        # minute words: voice/<number>.mp3 and voice/oh.mp3
        minute_words = []
        m = int(minute)
        if m < 10:
            one = _pick(index, f"voice/{m}.mp3")
            oh = _pick(index, "voice/oh.mp3")
            if one and oh:
                minute_words = [oh, one]
        elif m < 20:
            w = _pick(index, f"voice/{m}.mp3")
            if w:
                minute_words = [w]
        else:
            tens = (m // 10) * 10
            unit = m % 10
            tw = _pick(index, f"voice/{tens}.mp3")
            uw = _pick(index, f"voice/{unit}.mp3") if unit else None
            if tw and (unit == 0 or uw):
                minute_words = [tw] + ([uw] if uw else [])
        if minute_words:
            return [intro, hour_word, *minute_words, ampm_file]
    return None


def concat_clips(paths):
    """Join clips with ffmpeg. Returns a temp mp3 path or None."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg or not paths:
        return None
    out = os.path.join(tempfile.gettempdir(), f"time_announce_{uuid.uuid4().hex}.mp3")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    for p in paths:
        cmd += ["-i", p]
    parts = "".join(f"[{i}:a]" for i in range(len(paths)))
    if len(paths) > 1:
        filt = f"{parts}concat=n={len(paths)}:v=0:a=1[aout]"
    else:
        filt = "[0:a]anull[aout]"
    cmd += ["-filter_complex", filt, "-map", "[aout]", "-c:a", "libmp3lame", "-q:a", "4", out]
    try:
        res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             creationflags=CREATE_NO_WINDOW, timeout=30)
        if res.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0:
            return out
    except Exception:
        pass
    try:
        if os.path.isfile(out):
            os.remove(out)
    except Exception:
        pass
    return None


def make_time_announcement(hour, minute, active_index=0):
    """Build an announcement clip for the pack index. Returns path or None."""
    packs = scan_packs()
    pack_dir = packs.get(int(active_index or 0))
    if not pack_dir:
        return None
    paths = time_clip_paths(pack_dir, hour, minute)
    if not paths:
        return None
    return concat_clips(paths)
