"""Windows notification playback through the existing WinMM and wave services."""
import ctypes
import os
import threading
import winsound

_PLAY_LOCK = threading.Lock()
_PLAY_GENERATION = 0

_winmm = ctypes.windll.winmm


def _mci_send(cmd):
    buf = ctypes.create_unicode_buffer(512)
    _winmm.mciSendStringW(cmd, buf, 512, 0)
    return buf.value


def play(path, name):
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
