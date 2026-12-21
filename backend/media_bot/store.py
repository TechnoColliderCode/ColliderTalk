"""Settings and library storage for the ColliderTalk media bot.

Media bot settings are saved the same way as PareKoy Music Bot:
- media_bot.json holds the saved servers list (PareKoy servers.json fields)
  and the global settings (idle status, default volume).
- media_bot_library.json holds favorites and playlists.
"""

import json
import os
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

DEFAULT_STATUS = '\U0001F4DDType "H" For Help'
DEFAULT_NICKNAME = "ColliderTalk Media Box"
DEFAULT_PORT = "10333"
DEFAULT_VOLUME = 50
DEFAULT_CROSSFADE = 10.0

SERVER_DEFAULTS = {
    "server_name": "",
    "host": "",
    "port": DEFAULT_PORT,
    "nickname": DEFAULT_NICKNAME,
    "username": "",
    "password": "",
    "motd": "",
    "autojoin": "",
    "chan_password": "",
    "admins": "",
    "volume": DEFAULT_VOLUME,
    "crossfade_seconds": DEFAULT_CROSSFADE,
    "encrypted": "no",
    "gender": "Neutral",
    "id": "",
    "eas_enabled": "no",
    "eas_mode": "siren",
    "time_voice_pack": 0,
    "time_announce_interval": 0,
    "search_provider": "yt",
}

GLOBAL_DEFAULTS = {
    "default_status": DEFAULT_STATUS,
    "volume": DEFAULT_VOLUME,
    "eas_warning": "",
    "eas_watch": "",
    "eas_advisory": "",
    "dj_greet": "no",
    "lang": "en",
}


def _load(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
    os.replace(tmp, path)


def config_path():
    return os.path.join(config.DATA_DIR, "media_bot.json")


def library_path():
    return os.path.join(config.DATA_DIR, "media_bot_library.json")


def cookies_path():
    return os.path.join(config.DATA_DIR, "cookies.txt")


def _clean_server(raw):
    data = {**SERVER_DEFAULTS, **(raw or {})}
    data["server_name"] = str(data.get("server_name") or "").strip()
    data["host"] = str(data.get("host") or "").strip()
    data["port"] = str(data.get("port") or DEFAULT_PORT).strip() or DEFAULT_PORT
    data["nickname"] = str(data.get("nickname") or "").strip()
    data["username"] = str(data.get("username") or "").strip()
    data["password"] = str(data.get("password") or "")
    data["motd"] = str(data.get("motd") or "")
    data["autojoin"] = str(data.get("autojoin") or "").strip()
    data["chan_password"] = str(data.get("chan_password") or "")
    data["admins"] = str(data.get("admins") or "").strip()
    try:
        data["volume"] = max(0, min(250, int(float(data.get("volume") or DEFAULT_VOLUME))))
    except Exception:
        data["volume"] = DEFAULT_VOLUME
    try:
        data["crossfade_seconds"] = max(0.0, min(60.0, float(data.get("crossfade_seconds") or 0)))
    except Exception:
        data["crossfade_seconds"] = DEFAULT_CROSSFADE
    enc = data.get("encrypted")
    if isinstance(enc, bool):
        data["encrypted"] = "yes" if enc else "no"
    else:
        data["encrypted"] = "yes" if str(enc or "").strip().lower() in ("yes", "true", "1") else "no"
    gender = str(data.get("gender") or "Neutral").strip()
    if gender.lower() in ("man", "male"):
        gender = "Man"
    elif gender.lower() in ("woman", "female"):
        gender = "Woman"
    else:
        gender = "Neutral"
    data["gender"] = gender
    data["id"] = str(data.get("id") or "")
    data["eas_enabled"] = "yes" if str(data.get("eas_enabled") or "no").strip().lower() in ("yes", "true", "1", "on") else "no"
    mode = str(data.get("eas_mode") or "siren").strip().lower()
    data["eas_mode"] = mode if mode in ("siren", "display", "voice") else "siren"
    try:
        data["time_voice_pack"] = max(0, int(float(data.get("time_voice_pack") or 0)))
    except Exception:
        data["time_voice_pack"] = 0
    try:
        data["time_announce_interval"] = max(0, int(float(data.get("time_announce_interval") or 0)))
    except Exception:
        data["time_announce_interval"] = 0
    prov = str(data.get("search_provider") or "yt").strip().lower()
    data["search_provider"] = "ytm" if prov == "ytm" else "yt"
    return data


def _parse_tt_host(el):
    def gettext(*paths):
        for p in paths:
            node = el.find(p)
            if node is not None and node.text is not None:
                return node.text.strip()
        return ""

    host = gettext("address", "hostaddr", "host")
    if not host:
        return None
    tcpport = gettext("tcpport", "port") or DEFAULT_PORT
    udpport = gettext("udpport") or tcpport
    if not gettext("tcpport", "port") and udpport:
        tcpport = udpport
    encrypted_txt = gettext("encrypted").lower()
    encrypted = "yes" if encrypted_txt in ("true", "1", "yes") else "no"
    name = gettext("name", "servername", "server-name") or host
    nickname = gettext("nickname")
    channel = gettext("join/channel", "channel")
    chanpass = gettext("join/password", "chan_password")
    return _clean_server({
        "server_name": name,
        "host": host,
        "port": tcpport,
        "nickname": nickname,
        "username": gettext("auth/username", "username"),
        "password": gettext("auth/password", "password"),
        "encrypted": encrypted,
        "autojoin": channel,
        "chan_password": chanpass,
    })


class MediaBotStore:
    """Saved media bot servers and global settings."""

    def __init__(self, path=None):
        self.path = path or config_path()
        loaded = _load(self.path, {})
        self.servers = []
        servers = loaded.get("servers")
        if isinstance(servers, list):
            self.servers = [_clean_server(s) for s in servers if isinstance(s, dict)]
        elif loaded.get("host"):
            # Migrate the old single-server media_bot.json format.
            self.servers = [_clean_server({
                "server_name": loaded.get("host"),
                "host": loaded.get("host"),
                "port": loaded.get("tcp_port") or loaded.get("udp_port") or DEFAULT_PORT,
                "nickname": loaded.get("nickname") or DEFAULT_NICKNAME,
                "username": loaded.get("username") or "",
                "password": loaded.get("password") or "",
                "autojoin": loaded.get("channel") or "",
                "chan_password": loaded.get("channel_password") or "",
                "admins": loaded.get("admins") or "",
                "volume": loaded.get("volume") or DEFAULT_VOLUME,
                "crossfade_seconds": loaded.get("crossfade") or 0,
                "encrypted": "yes" if loaded.get("encrypted") else "no",
                "gender": "Neutral",
            })]
        for s in self.servers:
            if not s.get("id"):
                s["id"] = self._new_id()
        self._global = {**GLOBAL_DEFAULTS}
        for key in GLOBAL_DEFAULTS:
            if key in loaded:
                self._global[key] = loaded[key]
        try:
            self._global["volume"] = max(0, min(250, int(self._global.get("volume") or DEFAULT_VOLUME)))
        except Exception:
            self._global["volume"] = DEFAULT_VOLUME

    def _new_id(self):
        base = int(time.time() * 1000)
        existing = {str(s.get("id")) for s in self.servers}
        candidate = base
        while str(candidate) in existing:
            candidate += 1
        return str(candidate)

    def save(self):
        data = {
            "servers": self.servers,
            **self._global,
        }
        _save(self.path, data)

    # ------------------------------------------------------------------ global
    def get(self, key, default=None):
        return self._global.get(key, default)

    def set(self, key, value):
        self._global[key] = value
        self.save()

    def update(self, values):
        self._global.update(values)
        self.save()

    def all(self):
        return dict(self._global)

    # ------------------------------------------------------------------ servers
    def get_server(self, server_id):
        for s in self.servers:
            if str(s.get("id")) == str(server_id):
                return s
        return None

    def add_server(self, data):
        entry = _clean_server(data)
        if not entry.get("id"):
            entry["id"] = self._new_id()
        elif self.get_server(entry["id"]):
            entry["id"] = self._new_id()
        if not entry.get("nickname"):
            entry["nickname"] = DEFAULT_NICKNAME
        if not entry.get("server_name"):
            entry["server_name"] = entry.get("host") or "Server"
        self.servers.append(entry)
        self.save()
        return entry

    def update_server(self, server_id, data):
        entry = self.get_server(server_id)
        if entry is None:
            return None
        merged = {**entry, **(data or {})}
        merged["id"] = str(server_id)
        cleaned = _clean_server(merged)
        entry.clear()
        entry.update(cleaned)
        self.save()
        return entry

    def remove_server(self, server_id):
        entry = self.get_server(server_id)
        if entry is None:
            return None
        self.servers = [s for s in self.servers if str(s.get("id")) != str(server_id)]
        self.save()
        return entry

    def next_defaults(self):
        """Defaults for the Add Server dialog."""
        return {
            **SERVER_DEFAULTS,
            "port": DEFAULT_PORT,
            "volume": self.get("volume", DEFAULT_VOLUME),
            "nickname": "",
        }

    # ------------------------------------------------------------------ TT files
    def import_tt_file(self, path):
        """Import servers from a TeamTalk .tt file. Returns (added, notes)."""
        added = 0
        notes = []
        try:
            root = ET.parse(path).getroot()
        except Exception as exc:
            return 0, [f"Can't parse the file as XML: {exc}"]
        host_elements = root.findall(".//host")
        if not host_elements:
            host_elements = [el for el in root if str(el.tag).lower() == "host"]
        if not host_elements:
            return 0, ["No <host> entry found in the file - it may not be a valid .tt file."]
        existing = {
            (str(s.get("host") or "").strip().lower(),
             str(s.get("port") or "").strip(),
             str(s.get("username") or "").strip().lower())
            for s in self.servers
        }
        for i, el in enumerate(host_elements, start=1):
            cfg = _parse_tt_host(el)
            if not cfg:
                notes.append(f"Host entry #{i}: no address/host, skipped.")
                continue
            key = (cfg["host"].strip().lower(), str(cfg["port"]).strip(),
                   str(cfg.get("username") or "").strip().lower())
            if key in existing:
                notes.append(f"'{cfg.get('server_name')}' ({cfg.get('host')}) - already exists, skipped (duplicate).")
                continue
            existing.add(key)
            self.add_server(cfg)
            added += 1
        self.save()
        return added, notes

    def export_tt_file(self, path):
        """Write all saved servers to a TeamTalk .tt file. Returns count."""
        def esc(value):
            text = str(value or "")
            return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                    .replace('"', "&quot;"))

        parts = ['<?xml version="1.0" encoding="UTF-8" ?>\n<teamtalk version="5.0">']
        for s in self.servers:
            try:
                port = int(str(s.get("port") or DEFAULT_PORT).strip())
            except Exception:
                port = 10333
            parts.append(
                "<host><name>" + esc(s.get("server_name")) +
                "</name><address>" + esc(s.get("host")) +
                "</address><tcpport>" + str(port) +
                "</tcpport><udpport>" + str(port) +
                "</udpport><encrypted>" + ("true" if s.get("encrypted") == "yes" else "false") +
                "</encrypted><auth><username>" + esc(s.get("username")) +
                "</username><password>" + esc(s.get("password")) +
                "</password></auth><join><channel>" + esc(s.get("autojoin")) +
                "</channel><password>" + esc(s.get("chan_password")) +
                "</password></join></host>")
        parts.append("</teamtalk>\n")
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(parts))
        return len(self.servers)


class MediaBotLibrary:
    """Favorites and playlists shared by the media bot.

    favorites: list of track dicts
    playlists: {name: [track dicts]}
    """

    def __init__(self, path=None):
        self.path = path or library_path()
        loaded = _load(self.path, {})
        self.favorites = list(loaded.get("favorites") or [])
        playlists = loaded.get("playlists")
        self.playlists = dict(playlists) if isinstance(playlists, dict) else {}

    def save(self):
        _save(self.path, {"favorites": self.favorites, "playlists": self.playlists})
