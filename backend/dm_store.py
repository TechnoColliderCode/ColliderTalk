"""DM history persistence — saves direct messages to disk."""

import json
import os
from .config import DATA_DIR

_DM_DIR = os.path.join(DATA_DIR, "dm_history")
os.makedirs(_DM_DIR, exist_ok=True)


def _dm_path(user_id):
    return os.path.join(_DM_DIR, f"{user_id}.json")


def load_dm(user_id):
    path = _dm_path(user_id)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []


def save_dm(user_id, messages):
    path = _dm_path(user_id)
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(messages, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def append_dm(user_id, sender, message, is_me=False):
    messages = load_dm(user_id)
    messages.append({"sender": sender, "message": message, "is_me": is_me})
    save_dm(user_id, messages)
    return messages
