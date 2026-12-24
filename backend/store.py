import json
import os
import uuid
import xml.etree.ElementTree as ET

if __package__:
    from . import config
    from .bearware_login import is_web_login
else:
    import config
    from bearware_login import is_web_login


def _load(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


class AuthStore:
    """Local-only account: unique ID + display name. No passwords are stored."""

    def __init__(self, path=None):
        self.path = path or config.AUTH_FILE
        self._data = _load(self.path, {})

    @property
    def user_id(self):
        return self._data.get("user_id")

    @property
    def display_name(self):
        return self._data.get("display_name", "")

    @property
    def email(self):
        return self._data.get("email", "")

    def is_registered(self):
        return bool(self.user_id)

    def register(self, display_name, email=""):
        if not self._data.get("user_id"):
            self._data["user_id"] = uuid.uuid4().hex
        self._data["display_name"] = display_name
        if email:
            self._data["email"] = email
        self._data.setdefault("registered_at", _now_iso())
        _save(self.path, self._data)

    def update_display_name(self, display_name):
        self._data["display_name"] = display_name
        _save(self.path, self._data)

    def logout(self):
        self._data = {}


class ServerEntry:
    def __init__(self, server_id=None, name="", host="", tcp_port=10333,
                 udp_port=10333, username="", password="", channel="",
                 encrypted=False, last_connected=None):
        self.id = server_id or uuid.uuid4().hex
        self.name = name
        self.host = host
        self.tcp_port = int(tcp_port or 10333)
        self.udp_port = int(udp_port or 10333)
        self.username = username
        self.password = "" if is_web_login(username) else password
        self.channel = channel
        self.encrypted = bool(encrypted)
        self.last_connected = last_connected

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
            "last_connected": self.last_connected,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            server_id=d.get("id"),
            name=d.get("name", ""),
            host=d.get("host", ""),
            tcp_port=d.get("tcp_port", 10333),
            udp_port=d.get("udp_port", 10333),
            username=d.get("username", ""),
            password=d.get("password", ""),
            channel=d.get("channel", ""),
            encrypted=d.get("encrypted", False),
            last_connected=d.get("last_connected"),
        )


class ServerStore:
    def __init__(self, path=None):
        self.path = path or config.SERVERS_FILE
        self._servers = [ServerEntry.from_dict(x) for x in _load(self.path, [])]

    def import_from_file(self, path, replace_empty=True):
        """Import servers from a third-party servers.json (project file)."""
        if self._servers and replace_empty:
            return 0
        raw = _load(path, [])
        if not isinstance(raw, list):
            return 0
        count = 0
        for item in raw:
            host = str(item.get("host", "")).strip()
            if not host:
                continue
            port = int(item.get("port") or item.get("tcp_port") or 10333)
            entry = ServerEntry(
                name=str(item.get("server_name") or item.get("name") or host),
                host=host,
                tcp_port=port,
                udp_port=port,
                username=str(item.get("username") or ""),
                password=str(item.get("password") or ""),
                channel=str(item.get("autojoin") or item.get("channel") or ""),
                encrypted=str(item.get("encrypted", "")).lower() in ("yes", "true", "1"),
            )
            self._servers.append(entry)
            count += 1
        if count:
            self._save()
        return count

    @staticmethod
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
        tcpport = gettext("tcpport", "port") or 10333
        udpport = gettext("udpport") or tcpport
        try:
            tcp = int(tcpport)
        except Exception:
            tcp = 10333
        try:
            udp = int(udpport)
        except Exception:
            udp = tcp
        encrypted_txt = gettext("encrypted").lower()
        encrypted = encrypted_txt in ("true", "1", "yes")
        name = gettext("name", "servername", "server-name") or host
        return ServerEntry(
            name=name,
            host=host,
            tcp_port=tcp,
            udp_port=udp,
            username=gettext("auth/username", "username"),
            password=gettext("auth/password", "password"),
            channel=gettext("join/channel", "channel"),
            encrypted=encrypted,
        )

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
            (str(s.host or "").strip().lower(), str(s.tcp_port or "").strip(),
             str(s.username or "").strip().lower())
            for s in self._servers
        }
        for i, el in enumerate(host_elements, start=1):
            entry = self._parse_tt_host(el)
            if entry is None:
                notes.append(f"Host entry #{i}: no address/host, skipped.")
                continue
            key = (entry.host.strip().lower(), str(entry.tcp_port).strip(),
                   str(entry.username or "").strip().lower())
            if key in existing:
                notes.append(f"'{entry.name}' ({entry.host}) - already exists, skipped (duplicate).")
                continue
            existing.add(key)
            self._servers.append(entry)
            added += 1
        if added:
            self._save()
        return added, notes

    @property
    def servers(self):
        return list(self._servers)

    def by_id(self, server_id):
        for s in self._servers:
            if s.id == server_id:
                return s
        return None

    def add(self, entry):
        self._servers.append(entry)
        self._save()

    def remove(self, server_id):
        self._servers = [s for s in self._servers if s.id != server_id]
        self._save()

    def update(self, entry):
        for i, s in enumerate(self._servers):
            if s.id == entry.id:
                self._servers[i] = entry
                break
        self._save()

    def touch_connected(self, server_id):
        s = self.by_id(server_id)
        if s:
            s.last_connected = _now_iso()
            self._save()

    def _save(self):
        _save(self.path, [s.to_dict() for s in self._servers])


DEFAULTS = {
    "display_tiles": True,
    "share_profile_picture": True,
    "avatar_share_default_on": True,
    "auto_join_channel": True,
    "start_minimized": False,
    "reconnect": True,
    "nickname_visible": True,
    "echo_cancellation": True,
    "agc": True,
    "denoise": True,
    "voice_activation": False,
    "voice_activation_level": 0.05,
    "mic_enabled": True,
    "deafen": False,
    "input_gain": 1.0,
    "output_volume": 100,
    "input_device": "",
    "output_device": "",
    "camera_device": "",
    "sound_events": {
        "user_joined": True,
        "user_left": True,
        "channel_message": True,
        "private_message": True,
        "message_self": False,
        "login": True,
        "logout": True,
        "connection_lost": True,
        "file_update": True,
        "file_transfer_complete": True,
        "question_mode": True,
        "voice_activation": True,
        "mute_all": True,
        "media_stream": True,
    },
    "sound_scheme": "bundled",
    "tts": False,
    "tts_voice": "",
    "monitor_dm_notifications": False,
    "mg_notify_enabled": False,
    "mg_notify_key": "",
    "mg_notify_server": "",
    "language": "en",
    "user_audio": {},
    "shortcuts": {
        "go_home": "Ctrl+1",
        "go_server": "Ctrl+2",
        "go_settings": "Ctrl+3",
        "toggle_stream": "Ctrl+S",
        "toggle_voice_activation": "Ctrl+Shift+A",
        "toggle_mic": "Ctrl+M",
        "toggle_deafen": "Ctrl+Shift+M",
        "open_dm": "Ctrl+P",
        "focus_channels": "Ctrl+L",
        "focus_history": "Ctrl+H",
        "escape": "Escape",
        "open_sound_schemes": "",
        "change_nickname": "F5",
        "change_status": "F6",
    },
    "voice_effect": "normal",
    "voice_pitch_shift": 0.0,
    "voice_formant_shift": 0.0,
    # Echo & Reverb settings (TeamTalk X defaults)
    "voice_echo_enabled": True,
    "voice_reverb_enabled": True,
    "voice_echo_level": 100,
    "voice_reverb_level": 100,
    "voice_reverb_room_size": 100,
    # Share Desktop Audio (sent as media-file audio)
    "share_desktop_audio": True,
    "independent_desktop_audio_default": True,
    "desktop_audio_volume": 100,
}


class SettingsStore:
    def __init__(self, path=None):
        self.path = path or config.SETTINGS_FILE
        loaded = _load(self.path, {})
        if not isinstance(loaded, dict):
            loaded = {}
        if "avatar_share_default_on" not in loaded:
            # Avatars are shared by default now.  Migrate the old default
            # (false) once; a later manual uncheck is kept.
            loaded["share_profile_picture"] = True
            loaded["avatar_share_default_on"] = True
            try:
                _save(self.path, loaded)
            except Exception:
                pass
        shortcuts = loaded.get("shortcuts")
        if isinstance(shortcuts, dict):
            for action in ("focus_channels", "focus_history"):
                key = DEFAULTS["shortcuts"][action]
                shortcuts.setdefault(action, "" if key in shortcuts.values() else key)
        self._data = {**DEFAULTS, **loaded}

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value
        _save(self.path, self._data)

    def sound_event(self, key):
        return bool(self._data.get("sound_events", {}).get(key, DEFAULTS["sound_events"].get(key, False)))

    def set_sound_event(self, key, value):
        self._data.setdefault("sound_events", {})[key] = bool(value)
        _save(self.path, self._data)

    def all(self):
        return dict(self._data)


def _now_iso():
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")
