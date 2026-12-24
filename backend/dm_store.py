"""DM history persistence — saves direct messages to disk."""

import json
import os
import time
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
                data = json.load(f)
                messages = data.get("messages", []) if isinstance(data, dict) else data
                return messages if isinstance(messages, list) else []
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


def append_dm(user_id, sender, message, is_me=False, metadata=None):
    messages = load_dm(user_id)
    messages.append({"sender": sender, "message": message, "is_me": is_me})
    if metadata is not None:
        path = _dm_path(user_id)
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as file:
                    existing = json.load(file)
                if isinstance(existing, dict):
                    metadata = {**metadata, "started": existing.get("started", time.time())}
            except (OSError, ValueError):
                pass
        save_dm(user_id, {**metadata, "started": metadata.get("started", time.time()), "messages": messages})
    else:
        save_dm(user_id, messages)
    return messages


def conversations(scope):
    """List archived client conversations without merging account-wide history."""
    records = []
    try:
        names = os.listdir(_DM_DIR)
    except OSError:
        return records
    for name in names:
        if not name.endswith(".json"):
            continue
        key = name[:-5]
        if key == scope:
            records.append(dict(key=key, label="Earlier account-wide history (client unknown)", started=0))
        elif key.startswith(scope + "-"):
            try:
                with open(_dm_path(key), "r", encoding="utf-8") as file:
                    data = json.load(file)
                if not isinstance(data, dict):
                    continue
                started = float(data.get("started", 0))
                label = f"{data.get('name', 'User')} (client {data.get('user_id', '?')}), " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started))
                records.append(dict(key=key, label=label, started=started))
            except (OSError, ValueError, TypeError):
                continue
    return sorted(records, key=lambda record: record["started"], reverse=True)
