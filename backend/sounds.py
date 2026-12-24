"""Sound effects for ColliderTalk events with sound-scheme support."""

import ctypes
import os
import sys
import threading
import winsound

import config

if getattr(sys, 'frozen', False):
    _BUNDLED_SOUNDS_DIR = os.path.join(sys._MEIPASS, "backend", "sounds")
else:
    _BUNDLED_SOUNDS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")

_USER_SOUND_SCHEMES_DIR = os.path.join(config.DATA_DIR, "sound_schemes")
_PROJECT_SOUND_SCHEMES_DIR = config.PROJECT_SOUND_SCHEMES_DIR
_SCHEME_DIRS = (_PROJECT_SOUND_SCHEMES_DIR, _USER_SOUND_SCHEMES_DIR,
                os.path.join(os.path.dirname(_BUNDLED_SOUNDS_DIR), "sound_schemes"))
for _dir in (_USER_SOUND_SCHEMES_DIR, _PROJECT_SOUND_SCHEMES_DIR):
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
_PLAY_LOCK = threading.Lock()
_PLAY_GENERATION = 0

_winmm = ctypes.windll.winmm


def _mci_send(cmd):
    buf = ctypes.create_unicode_buffer(512)
    _winmm.mciSendStringW(cmd, buf, 512, 0)
    return buf.value


def play_event(name, enabled=True):
    if not enabled:
        return
    path = _resolve_sound_path(name)
    if not path or not os.path.exists(path):
        return

    global _PLAY_GENERATION
    with _PLAY_LOCK:
        _PLAY_GENERATION += 1
        generation = _PLAY_GENERATION

    def _play():
        try:
            _stop_all_playback()
            ext = os.path.splitext(path)[1].lower()
            if ext == ".wav":
                with _PLAY_LOCK:
                    if generation != _PLAY_GENERATION:
                        return
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
                return
            alias = f"ct_{name}_{threading.current_thread().ident}"
            with _PLAY_LOCK:
                if generation != _PLAY_GENERATION:
                    return
            _mci_send(f'open "{path}" type mpegvideo alias {alias}')
            _mci_send(f"play {alias}")
            while True:
                with _PLAY_LOCK:
                    if generation != _PLAY_GENERATION:
                        _mci_send(f"close {alias}")
                        return
                mode = _mci_send(f"status {alias} mode")
                if mode.lower() == "stopped":
                    break
                threading.Event().wait(0.05)
            _mci_send(f"close {alias}")
        except Exception:
            pass

    threading.Thread(target=_play, daemon=True).start()


def has_event_sound(name):
    path = _resolve_sound_path(name)
    return bool(path and os.path.exists(path))


def stop_all():
    global _PLAY_GENERATION
    with _PLAY_LOCK:
        _PLAY_GENERATION += 1
    _stop_all_playback()


def _stop_all_playback():
    try:
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass
    try:
        _mci_send("close all")
    except Exception:
        pass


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
        original = os.path.join(_BUNDLED_SOUNDS_DIR, bundled_name)
        generated = os.path.splitext(original)[0] + ".wav"
        return generated if os.path.isfile(generated) else original
    return ""
