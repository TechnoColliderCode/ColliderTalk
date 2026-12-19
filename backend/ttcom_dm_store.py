"""Persistent chat history for TTCom (monitor) direct messages."""

import json
import os
import threading
import time

try:
    from .config import DATA_DIR
except Exception:
    from config import DATA_DIR

_FILE = os.path.join(DATA_DIR, "ttcom_dm_history.json")
_LOCK = threading.RLock()


def conversation_key(monitor_id, username):
    return f"{str(monitor_id or '').strip()}::{str(username or '').strip().lower()}"


def _load_all():
    try:
        with open(_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_all(data):
    try:
        os.makedirs(os.path.dirname(_FILE), exist_ok=True)
        tmp = _FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, _FILE)
    except Exception:
        pass


def load_conversation(monitor_id, username):
    with _LOCK:
        data = _load_all()
        convo = data.get(conversation_key(monitor_id, username), {})
        messages = convo.get("messages", []) if isinstance(convo, dict) else []
        return [dict(m) for m in messages if isinstance(m, dict)]


def append_message(monitor_id, username, sender, message, is_me=False, timestamp=None):
    now = float(timestamp) if timestamp is not None else time.time()
    entry = {
        "sender": str(sender or ""),
        "message": str(message or ""),
        "is_me": bool(is_me),
        "timestamp": now,
    }
    key = conversation_key(monitor_id, username)
    with _LOCK:
        data = _load_all()
        convo = data.get(key)
        if not isinstance(convo, dict):
            convo = {"monitor_id": str(monitor_id or ""),
                     "username": str(username or ""), "messages": []}
        messages = convo.setdefault("messages", [])
        if not isinstance(messages, list):
            messages = []
            convo["messages"] = messages
        messages.append(entry)
        data[key] = convo
        _save_all(data)
    return dict(entry)
