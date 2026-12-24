"""Local persistence for ColliderTalk Monitor (built-in TTCom) entries.

A monitor is a named background login ("TTCom") that stays connected to one
TeamTalk server and reports events. Events are shown in the app and can
also be pushed to the user's phone through MG Notify (see mg_notify.py).
"""

import uuid

import config
from bearware_login import is_web_login
from store import _load, _save, _now_iso


# Which TeamTalk events a monitor can notify about. Everything is on by
# default; each monitor keeps its own copy so it can be tuned individually.
MONITOR_EVENTS = {
    "user_login": True,
    "user_logout": True,
    "user_join_channel": True,
    "user_leave_channel": True,
    "private_message": True,
    "channel_message": True,
    "mention": True,
    "broadcast": True,
    "connection_lost": True,
    "connection_restored": True,
    "kicked": True,
}


class MonitorEntry:
    """One monitor/TTCom: a named background login for a single server."""

    def __init__(self, monitor_id=None, name="", host="", tcp_port=10333,
                 udp_port=10333, username="", password="", channel="",
                 encrypted=False, nickname="", events=None, enabled=False,
                 server_id=None, created_at=None, statusmsg="",
                 chanpassword="", auto_login=False, hidden=False,
                 statusmode=0):
        self.id = monitor_id or uuid.uuid4().hex
        self.name = name or "Monitor"
        self.host = host
        self.tcp_port = int(tcp_port or 10333)
        self.udp_port = int(udp_port or 10333)
        self.username = username or ""
        self.password = "" if is_web_login(self.username) else password or ""
        self.channel = channel or ""
        self.encrypted = bool(encrypted)
        # Nickname used by the monitor's own login; defaults to its name.
        self.nickname = nickname or self.name
        self.events = {**MONITOR_EVENTS, **(events or {})}
        self.enabled = bool(enabled)
        # Optional link back to a server saved in the main server list.
        self.server_id = server_id
        self.created_at = created_at or _now_iso()
        # Ported from ColliderCom: server/monitor options.
        self.statusmode = int(statusmode or 0)
        self.statusmsg = statusmsg or ""
        self.chanpassword = chanpassword or ""
        self.auto_login = bool(auto_login)
        self.hidden = bool(hidden)

    def event_enabled(self, key):
        return bool(self.events.get(key, MONITOR_EVENTS.get(key, False)))

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "host": self.host,
            "tcp_port": self.tcp_port,
            "udp_port": self.udp_port,
            "username": self.username,
            "password": "" if is_web_login(self.username) else self.password,
            "channel": self.channel,
            "encrypted": self.encrypted,
            "nickname": self.nickname,
            "events": dict(self.events),
            "enabled": self.enabled,
            "server_id": self.server_id,
            "created_at": self.created_at,
            "statusmode": self.statusmode,
            "statusmsg": self.statusmsg,
            "chanpassword": self.chanpassword,
            "auto_login": self.auto_login,
            "hidden": self.hidden,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            monitor_id=d.get("id"),
            name=d.get("name", "Monitor"),
            host=d.get("host", ""),
            tcp_port=d.get("tcp_port", 10333),
            udp_port=d.get("udp_port", 10333),
            username=d.get("username", ""),
            password=d.get("password", ""),
            channel=d.get("channel", ""),
            encrypted=d.get("encrypted", False),
            nickname=d.get("nickname", ""),
            events=d.get("events"),
            enabled=d.get("enabled", False),
            server_id=d.get("server_id"),
            created_at=d.get("created_at"),
            statusmode=d.get("statusmode", 0),
            statusmsg=d.get("statusmsg", ""),
            chanpassword=d.get("chanpassword", ""),
            auto_login=d.get("auto_login", False),
            hidden=d.get("hidden", False),
        )

    @classmethod
    def from_server(cls, server_entry, name=""):
        """Build a monitor from an entry in the main server list."""
        display = (name or server_entry.name or server_entry.host or "Monitor").strip()
        return cls(
            name=display,
            host=server_entry.host,
            tcp_port=server_entry.tcp_port,
            udp_port=server_entry.udp_port,
            username=server_entry.username,
            password=server_entry.password,
            channel=server_entry.channel,
            encrypted=server_entry.encrypted,
            nickname=display,
            server_id=server_entry.id,
            statusmsg=getattr(server_entry, "statusmsg", "") or "",
            chanpassword=getattr(server_entry, "chanpassword", "") or "",
        )


class MonitorStore:
    """Loads and saves monitors to monitors.json (local, no network)."""

    def __init__(self, path=None):
        self.path = path or config.MONITORS_FILE
        self._monitors = [MonitorEntry.from_dict(x) for x in _load(self.path, [])]

    @property
    def monitors(self):
        return list(self._monitors)

    def by_id(self, monitor_id):
        for m in self._monitors:
            if m.id == monitor_id:
                return m
        return None

    def add(self, entry):
        self._monitors.append(entry)
        self._save()
        return entry

    def update(self, entry):
        for i, m in enumerate(self._monitors):
            if m.id == entry.id:
                self._monitors[i] = entry
                break
        else:
            self._monitors.append(entry)
        self._save()

    def remove(self, monitor_id):
        self._monitors = [m for m in self._monitors if m.id != monitor_id]
        self._save()

    def rename(self, monitor_id, name):
        m = self.by_id(monitor_id)
        if m and name.strip():
            m.name = name.strip()
            m.nickname = m.name
            self._save()
            return m
        return None

    def set_event(self, monitor_id, key, value):
        m = self.by_id(monitor_id)
        if m:
            m.events[key] = bool(value)
            self._save()

    def _save(self):
        _save(self.path, [m.to_dict() for m in self._monitors])
