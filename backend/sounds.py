"""Sound effects for ColliderTalk events with sound-scheme support."""

import os
import sys

import config
from backend.platforms.runtime import target

if getattr(sys, 'frozen', False):
    _BUNDLED_SOUNDS_DIR = os.path.join(sys._MEIPASS, "backend", "sounds")
else:
    _BUNDLED_SOUNDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")

_USER_SOUND_SCHEMES_DIR = os.path.join(config.DATA_DIR, "sound_schemes")
_PROJECT_SOUND_SCHEMES_DIR = config.PROJECT_SOUND_SCHEMES_DIR
_SCHEME_DIRS = (_PROJECT_SOUND_SCHEMES_DIR, _USER_SOUND_SCHEMES_DIR,
                os.path.join(os.path.dirname(_BUNDLED_SOUNDS_DIR), "sound_schemes"))
for _dir in (_USER_SOUND_SCHEMES_DIR,):
    try:
        os.makedirs(_dir, exist_ok=True)
    except OSError:
        pass

_BUNDLED_EVENT_FILES = {
    "login": "login.mp3",
    "logout": "logout.mp3",
    "join_channel": "join_channel.mp3",
    "leave_channel": "leave_channel.mp3",
    "private_message": "private_message.mp3",
    "channel_message": "channel_message.mp3",
    "file_tx_complete": "filetx_complete.mp3",
    "connection_lost": "connection_lost.mp3",
    "file_update": "file_update.mp3",
    "message_self": "message_self.mp3",
    "question_mode": "question_mode.mp3",
    "mute_all": "mute_all.mp3",
    "unmute_all": "unmute_all.mp3",
    "voiceact_on": "voiceact_on.mp3",
    "voiceact_off": "voiceact_off.mp3",
    "mic_tx_on": "mic_tx_on.mp3",
    "mic_tx_off": "mic_tx_off.mp3",
    "stream_start": "stream_start.mp3",
    "stream_stop": "stream_stop.mp3",
}

_SCHEME_EVENT_FILES = {
    "login": ["logged_on.wav"],
    "logout": ["logged_off.wav"],
    "join_channel": ["newuser.wav"],
    "leave_channel": ["removeuser.wav"],
    "channel_message": ["channel_msg.wav"],
    "private_message": ["user_msg.wav"],
    "message_self": ["channel_msg_sent.wav", "user_msg_sent.wav"],
    "connection_lost": ["serverlost.wav"],
    "file_tx_complete": ["filetx_complete.wav"],
    "file_update": ["fileupdate.wav"],
    "question_mode": ["questionmode.wav"],
    "mute_all": ["mute_all.wav"],
    "unmute_all": ["unmute_all.wav"],
    "voiceact_on": ["voiceact_on.wav"],
    "voiceact_off": ["voiceact_off.wav"],
    "mic_tx_on": ["vox_me_enable.wav", "vox_enable.wav"],
    "mic_tx_off": ["vox_me_disable.wav", "vox_disable.wav"],
    "stream_start": ["txqueue_start.wav"],
    "stream_stop": ["txqueue_stop.wav"],
}

_ACTIVE_SCHEME = "bundled"
_player = None


def initialize_player(app):
    """Install the desktop notification player on the application's UI thread."""
    global _player
    if _player is not None:
        return
    if target() == "windows":
        from backend.platforms import windows_notifications
        _player = windows_notifications
    else:
        from backend.platforms.qt_notifications import QtNotifications
        _player = QtNotifications(app)


def _playback():
    if _player is None and target() == "windows":
        # Preserve the legacy Windows entry point.
        initialize_player(None)
    return _player


def play_event(name, enabled=True):
    if not enabled:
        return
    path = _resolve_sound_path(name)
    if not path or not os.path.isfile(path):
        return
    player = _playback()
    if player is not None:
        player.play(path, name)


def has_event_sound(name):
    path = _resolve_sound_path(name)
    return bool(path and os.path.exists(path))


def stop_all():
    player = _playback()
    if player is not None:
        player.stop_all()


def set_sound_scheme(name):
    global _ACTIVE_SCHEME
    _ACTIVE_SCHEME = name or "bundled"


def get_sound_scheme():
    return _ACTIVE_SCHEME


def available_sound_schemes():
    schemes = ["bundled"]
    seen = {"bundled"}
    for root in _SCHEME_DIRS:
        try:
            for entry in os.scandir(root):
                if entry.is_dir() and entry.name not in seen:
                    schemes.append(entry.name)
                    seen.add(entry.name)
        except OSError:
            pass
    return schemes


def _resolve_sound_path(name):
    if _ACTIVE_SCHEME != "bundled":
        for root in _SCHEME_DIRS:
            for filename in _SCHEME_EVENT_FILES.get(name, []):
                custom_path = os.path.join(root, _ACTIVE_SCHEME, filename)
                if os.path.exists(custom_path):
                    return custom_path
    bundled_name = _BUNDLED_EVENT_FILES.get(name)
    if bundled_name:
        return os.path.join(_BUNDLED_SOUNDS_DIR, bundled_name)
    return ""
