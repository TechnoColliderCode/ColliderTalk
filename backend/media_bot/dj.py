"""24-hour DJ Radio: a simple schedule of DJs, each with a music theme.

The DJ follows the bot PC's local clock. Songs never repeat: every aired
song is stored in DATA_DIR/media_bot_dj_history.json.
"""

import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config
from media_bot import sources

# hour -> (DJ name, show name, search query)
SCHEDULE = [
    ("DJ Midnight", "After Hours", "late night chill songs"),
    ("DJ Luna", "Moonlight Mix", "relaxing night songs"),
    ("DJ Nova", "Dawn Patrol", "morning acoustic songs"),
    ("DJ Sunny", "Sunrise Hits", "upbeat morning songs"),
    ("DJ Max", "Breakfast Beats", "happy morning pop songs"),
    ("DJ Bella", "Morning Drive", "pop hits playlist"),
    ("DJ Rex", "Rush Hour Rock", "classic rock hits"),
    ("DJ Aria", "Top of the Morning", "top pop songs"),
    ("DJ Leo", "Feel Good Hour", "feel good songs"),
    ("DJ Mia", "Throwback Time", "2000s throwback hits"),
    ("DJ Sam", "Mid-Morning Mix", "easy listening songs"),
    ("DJ Zoe", "Lunch Break", "lunchtime pop songs"),
    ("DJ Kai", "Noon News Mix", "popular songs 2024"),
    ("DJ Ella", "Afternoon Vibes", "afternoon chill pop"),
    ("DJ Tom", "Rock Block", "rock anthems"),
    ("DJ Ivy", "Country Corner", "country hits"),
    ("DJ Ben", "Drive Time", "commute songs playlist"),
    ("DJ Cara", "Sunset Sessions", "sunset chill songs"),
    ("DJ Dan", "Evening Mix", "evening pop songs"),
    ("DJ Faye", "Dinner Music", "soft dinner music"),
    ("DJ Gus", "Party Hour", "party dance hits"),
    ("DJ Hope", "Night Requests", "popular dance songs"),
    ("DJ Ian", "Late Night Love Songs", "love songs playlist"),
    ("DJ Jade", "Dream Hour", "calm sleep songs"),
]


def current_dj(when=None):
    when = when or datetime.datetime.now()
    name, show, query = SCHEDULE[int(when.hour) % 24]
    return {"hour": int(when.hour), "name": name, "show": show, "query": query}


def next_dj(when=None):
    when = when or datetime.datetime.now()
    nxt = when + datetime.timedelta(hours=1)
    info = current_dj(nxt)
    info["hour"] = int(nxt.hour)
    return info


def lineup_text(when=None):
    when = when or datetime.datetime.now()
    now_hour = int(when.hour)
    lines = ["📻 DJ Radio — today's lineup"]
    for hour in range(24):
        name, show, _q = SCHEDULE[hour]
        mark = "▶" if hour == now_hour else " "
        lines.append(f"{mark} {hour:02d}:00 — {name} ({show})")
    return "\n".join(lines)


def now_text(when=None):
    when = when or datetime.datetime.now()
    cur = current_dj(when)
    nxt = next_dj(when)
    return (f"📻 On air now: {cur['name']} — {cur['show']} "
            f"({cur['hour']:02d}:00-{(cur['hour'] + 1) % 24:02d}:00)\n"
            f"⏭ Next: {nxt['name']} — {nxt['show']}")


# ------------------------------------------------------------------ history
def _history_path():
    return os.path.join(config.DATA_DIR, "media_bot_dj_history.json")


def load_history():
    try:
        with open(_history_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"songs": [], "played": []}


def save_history(data):
    try:
        os.makedirs(os.path.dirname(_history_path()), exist_ok=True)
        tmp = _history_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _history_path())
    except Exception:
        pass


def song_key(track):
    text = str(track.get("webpage_url") or track.get("url") or track.get("name") or "")
    return text.lower().strip()


def record_song(track):
    data = load_history()
    key = song_key(track)
    if key and key not in data["songs"]:
        data["songs"].append(key)
        if len(data["songs"]) > 5000:
            data["songs"] = data["songs"][-5000:]
    title = track.get("title") or track.get("name") or ""
    if title:
        data["played"].append({"title": title, "key": key})
        if len(data["played"]) > 500:
            data["played"] = data["played"][-500:]
    save_history(data)


def pick_song(when=None, provider="yt"):
    """Find a fresh track for the current DJ. Returns track or (None, error)."""
    cur = current_dj(when)
    data = load_history()
    seen = set(data.get("songs") or [])
    queries = [
        cur["query"],
        f"{cur['query']} mix",
        f"{cur['query']} top 20",
        "popular songs",
        "top hits",
    ]
    for query in queries:
        try:
            tracks = sources.search_youtube(query, 15, provider=provider)
        except Exception:
            tracks = []
        for track in tracks:
            key = song_key(track)
            if key and key not in seen:
                return track, None
    return None, "DJ Radio: no fresh songs found right now."


def greeting_text(track):
    cur = current_dj()
    title = track.get("title") or track.get("name") or "a song"
    return f"👋 Welcome to {cur['name']} on DJ Radio! Now playing: {title}"
