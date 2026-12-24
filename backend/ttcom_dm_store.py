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


def conversation_key(monitor_id, username, connection_id=None):
    account = f"{str(monitor_id or '').strip()}::{str(username or '').strip().lower()}"
    return f"{monitor_id}::connection::{connection_id}" if connection_id else account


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


def load_conversation(monitor_id, username, connection_id=None):
    return load_key(conversation_key(monitor_id, username, connection_id))


def load_key(key):
    with _LOCK:
        data = _load_all()
        convo = data.get(key, {})
        messages = convo.get("messages", []) if isinstance(convo, dict) else []
        return [dict(m) for m in messages if isinstance(m, dict)]


def append_message(monitor_id, username, sender, message, is_me=False, timestamp=None,
                   connection_id=None, user_id=None, display_name=None):
    now = float(timestamp) if timestamp is not None else time.time()
    entry = {
        "sender": str(sender or ""),
        "message": str(message or ""),
        "is_me": bool(is_me),
        "timestamp": now,
    }
    key = conversation_key(monitor_id, username, connection_id)
    with _LOCK:
        data = _load_all()
        convo = data.get(key)
        if not isinstance(convo, dict):
            convo = {"monitor_id": str(monitor_id or ""),
                     "username": str(username or ""), "messages": []}
            if connection_id:
                convo.update(connection_id=connection_id, user_id=user_id, name=display_name or sender, started=now)
        messages = convo.setdefault("messages", [])
        if not isinstance(messages, list):
            messages = []
            convo["messages"] = messages
        messages.append(entry)
        data[key] = convo
        _save_all(data)
    return dict(entry)


def conversations(monitor_id, username):
    base = conversation_key(monitor_id, username)
    with _LOCK:
        records = []
        for key, data in _load_all().items():
            if key == base:
                records.append(dict(key=key, label="Earlier account-wide history (client unknown)", started=0))
            elif (isinstance(data, dict) and data.get("connection_id")
                    and conversation_key(data.get("monitor_id"), data.get("username")) == base):
                started = float(data.get("started", 0))
                label = f"{data.get('name', 'User')} (client {data.get('user_id', '?')}), " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started))
                records.append(dict(key=key, label=label, started=started))
        return sorted(records, key=lambda record: record["started"], reverse=True)
