"""Media bot runtime: one running bot per saved server.

Connection, playback queue, library, chat commands, radio, EAS, AI, lyrics,
Spotify links, Wattpad, downloads, time voice packs, bingo and DJ Radio.
"""

import datetime
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config
from media_bot.store import DEFAULT_STATUS, DEFAULT_NICKNAME, DEFAULT_PORT
from media_bot.client import BotClient, CLIENT_NAME
from media_bot.player import AudioPlayer
from media_bot import sources, ai, lyrics, spotify, wattpad, timevoice, dj, eas
from media_bot import radio as radiomod
from media_bot import video_share
from media_bot.helptext import HELP_TEXT
from media_bot.bingo import BingoGame

STATUSMODE_FEMALE = 1024
STATUSMODE_MALE = 2048
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _client_cfg(cfg):
    """Map a saved server entry to the connection keys BotClient uses."""
    try:
        port = int(str(cfg.get("port") or DEFAULT_PORT).strip())
    except Exception:
        port = 10333
    enc = cfg.get("encrypted")
    if isinstance(enc, bool):
        encrypted = enc
    else:
        encrypted = str(enc or "").strip().lower() in ("yes", "true", "1")
    nickname = str(cfg.get("nickname") or "").strip() or DEFAULT_NICKNAME
    return {
        "host": str(cfg.get("host") or "").strip(),
        "tcp_port": port,
        "udp_port": port,
        "encrypted": encrypted,
        "nickname": nickname,
        "username": str(cfg.get("username") or "").strip(),
        "password": str(cfg.get("password") or ""),
        "channel": str(cfg.get("autojoin") or "").strip(),
        "channel_password": str(cfg.get("chan_password") or ""),
    }


def _gender_mode_from(gender):
    value = str(gender or "").strip().lower()
    if value in ("man", "male"):
        return STATUSMODE_MALE
    if value in ("woman", "female"):
        return STATUSMODE_FEMALE
    return 0


ABOUT_TEXT = (
    "🎵 ColliderTalk Media Box\n"
    "▶ Plays YouTube, radio, Spotify links, direct streams and local files\n"
    "▶ Updates the TeamTalk status to Now Playing / Paused\n"
    "▶ Streams audio straight into the channel (no VAC or VB-Cable)\n"
    "▶ Radio, EAS alerts, AI, lyrics, Wattpad, playlists, bingo and DJ Radio\n"
    "Type H in a private message for help."
)


class MediaBotRuntime:
    """One running media bot for one saved server."""

    def __init__(self, cfg, store, library, manager):
        self.manager = manager
        self.store = store
        self.library = library
        self.cfg = dict(cfg or {})
        self.server_id = str(self.cfg.get("id") or "")
        self.client = None
        self.player = None
        self.state = "stopped"          # stopped | connecting | connected | error
        self.last_error = ""
        self.queue = []
        self.current = None
        self.paused = False
        self.locked = False
        self.shuffle = False
        self.autoplay = False
        self.repeat = 2                 # 2 once, 3 repeat one, 4 repeat all
        self.volume = 50
        self.speed = 1.0
        self._prev = []
        self._history = []
        self._stopping = False
        self._gender_mode = 0
        self._ctx = threading.local()
        self._pending = None

        # New feature state.
        self.search_provider = str(self.cfg.get("search_provider") or "yt")
        self.eas_enabled = str(self.cfg.get("eas_enabled") or "no").strip().lower() in ("yes", "true", "1", "on")
        self.eas_mode = str(self.cfg.get("eas_mode") or "siren").strip().lower()
        if self.eas_mode not in ("siren", "display", "voice"):
            self.eas_mode = "siren"
        self._radio_stop = None
        self._last_icy_title = None
        self._eas_status = ""
        self._eas_status_until = 0.0
        self._eas_status_gen = 0
        self._video_share = None
        self.bingo = None
        self.dj_active = False
        self._time_voice_pack = 0
        try:
            self._time_voice_pack = max(0, int(float(self.cfg.get("time_voice_pack") or 0)))
        except Exception:
            self._time_voice_pack = 0
        self._time_interval = 0
        try:
            self._time_interval = max(0, int(float(self.cfg.get("time_announce_interval") or 0)))
        except Exception:
            self._time_interval = 0
        self._time_last_key = None
        self._time_stop = None
        self._channel_lock_pw = ""

    # ------------------------------------------------------------------ helpers
    def _log(self, text):
        self.manager._log(text)

    def _enqueue(self, fn, *args):
        self.manager._enqueue(fn, *args)

    def _cfg_get(self, key, default=None):
        value = self.cfg.get(key, default)
        return default if value is None else value

    def _cfg_set(self, key, value):
        self.cfg[key] = value
        try:
            self.store.update_server(self.server_id, {key: value})
        except Exception:
            pass

    def set_live_volume(self, value):
        try:
            self.volume = max(0, min(250, int(value)))
            if self.player:
                self.player.set_volume(self.volume)
        except Exception:
            pass

    def apply_config(self, data):
        """Apply live changes from the Edit dialog to a running bot."""
        self.cfg.update(data or {})
        try:
            vol = max(0, min(250, int(self.cfg.get("volume") or 50)))
            self.volume = vol
            if self.player:
                self.player.set_volume(vol)
        except Exception:
            pass
        try:
            cf = max(0.0, min(60.0, float(self.cfg.get("crossfade_seconds") or 0)))
            if self.player:
                self.player.set_crossfade(cf)
        except Exception:
            pass
        self._gender_mode = _gender_mode_from(self.cfg.get("gender"))
        self.eas_enabled = str(self.cfg.get("eas_enabled") or "no").strip().lower() in ("yes", "true", "1", "on")
        mode = str(self.cfg.get("eas_mode") or "siren").strip().lower()
        if mode in ("siren", "display", "voice"):
            self.eas_mode = mode
        prov = str(self.cfg.get("search_provider") or "yt").strip().lower()
        self.search_provider = "ytm" if prov == "ytm" else "yt"
        if self.client:
            self.client.cfg.update(_client_cfg(self.cfg))
        if self.state == "connected":
            self._push_status()

    # ------------------------------------------------------------------ control
    def status(self):
        cur = self.current or None
        return {
            "state": self.state,
            "error": self.last_error,
            "nickname": (self.client.cfg.get("nickname") if self.client else None)
                        or self.cfg.get("nickname") or DEFAULT_NICKNAME,
            "client_name": CLIENT_NAME,
            "channel": (self.cfg.get("autojoin") or ""),
            "logged_in": bool(self.client and self.client.logged_in),
            "in_channel": bool(self.client and self.client.my_channel_id),
            "current": (cur.get("name") if cur else None),
            "paused": self.paused,
            "position": self.player.position() if (self.player and cur) else 0.0,
            "duration": self.player.duration(cur) if (self.player and cur) else 0.0,
            "queue_len": len(self.queue),
            "volume": self.volume,
            "speed": self.speed,
            "repeat": self.repeat,
            "autoplay": self.autoplay,
            "shuffle": self.shuffle,
            "locked": self.locked,
            "eas_enabled": self.eas_enabled,
            "eas_mode": self.eas_mode,
            "dj_active": self.dj_active,
        }

    def start_bot(self):
        if self.state in ("connecting", "connected") and self.client is not None:
            return True
        cfg = self.cfg
        self._log(f"Starting media bot: {cfg.get('server_name') or cfg.get('host')} ...")
        if not str(cfg.get("host") or "").strip():
            self.state = "error"
            self.last_error = "Server host is empty."
            self._log(self.last_error)
            return False
        try:
            self.volume = max(0, min(250, int(cfg.get("volume") or 50)))
        except Exception:
            self.volume = 50
        self.paused = False
        self.current = None
        self._prev = []
        self._history = []
        self._eas_status = ""
        self._eas_status_until = 0.0
        self._eas_status_gen += 1
        self._gender_mode = _gender_mode_from(cfg.get("gender"))
        self.last_error = ""
        self.state = "connecting"
        self._stopping = False
        try:
            client = BotClient(
                _client_cfg(cfg),
                on_event=lambda name, payload=None: self._enqueue(self._on_client_event, name, payload),
                on_text=lambda msg: self._enqueue(self._handle_text, msg),
                on_log=self._log,
            )
            self.client = client
            self.player = AudioPlayer(
                get_tt=lambda: self.client, log=self._log,
                inject=None,
            )
            self.player.on_finished = lambda track: self._enqueue(self._on_track_finished, track)
            self.player.on_error = lambda track, err: self._enqueue(self._on_track_error, track, err)
            self.player.set_volume(self.volume)
            self.player.set_speed(self.speed)
            self.player.set_crossfade(float(cfg.get("crossfade_seconds") or 0))
            client.start()
            ok = client.connect_bot()
            if not ok:
                self.state = "error"
                self.last_error = "Could not connect to the server."
                return False
            self._start_time_scheduler()
        except Exception as exc:
            self.state = "error"
            self.last_error = str(exc)
            self._log(f"Start failed: {exc}")
            return False
        return True

    def stop_bot(self):
        self._stopping = True
        self._log("Stopping media bot ...")
        self.dj_active = False
        self._stop_radio_watch()
        self._stop_video_share()
        try:
            if self._time_stop is not None:
                self._time_stop.set()
        except Exception:
            pass
        try:
            if self.bingo:
                self.bingo.stop(silent=True)
        except Exception:
            pass
        self.bingo = None
        try:
            if self.player:
                self.player.stop()
        except Exception:
            pass
        try:
            if self.client:
                self.client.stop()
        except Exception:
            pass
        self.current = None
        self.paused = False
        self.queue = []
        self._prev = []
        self._history = []
        self._eas_status = ""
        self._eas_status_until = 0.0
        self._eas_status_gen += 1
        self.client = None
        self.player = None
        self.state = "stopped"
        self.last_error = ""
        self._stopping = False
        self.manager._on_runtime_stopped(self)

    def restart_bot(self):
        self._enqueue(self.manager._restart_runtime, self)

    # ------------------------------------------------------------------ client events
    def _on_client_event(self, name, payload):
        if self._stopping and name not in ("logged_in",):
            return
        if name == "logged_in":
            self._log("Logged in. Finding the channel ...")
        elif name == "joined":
            self.state = "connected"
            self.last_error = ""
            self._log("Media bot is ready in the channel.")
            self._push_status()
            try:
                greet = str(self.store.get("dj_greet") or "no").lower() in ("yes", "true", "1", "on")
            except Exception:
                greet = False
            if greet and self.dj_active and self.current:
                self._reply_now(dj.greeting_text(self.current))
        elif name == "join_failed":
            self.state = "error"
            self.last_error = str(payload or "Could not join the channel.")
            self._log(self.last_error)
        elif name == "error":
            self.state = "error"
            self.last_error = str(payload or "Connection error.")
            self._log(self.last_error)
        elif name in ("connection_lost", "kicked", "logged_out", "left_channel"):
            self._stop_radio_watch()
            self._stop_video_share()
            if self.player:
                self.player.stop()
            self.current = None
            self.paused = False
            if name == "logged_out" and self._stopping:
                return
            if name in ("connection_lost", "kicked"):
                self.state = "error"
                self.last_error = ("Connection lost." if name == "connection_lost"
                                   else "The bot was removed from the channel.")
                self._log(self.last_error)
            elif name == "left_channel":
                self.state = "error"
                self.last_error = "The bot is not in a channel."
                self._log(self.last_error)

    def _on_track_error(self, track, err):
        if self.current is not track:
            return
        # YouTube stream links can expire or get refused. Try fresh links.
        tries = int(track.get("_yt_retries") or 0)
        if track.get("source") == "yt" and tries < 2:
            track["_yt_retries"] = tries + 1
            self._log(f"Playback error: {err} - retrying with a fresh YouTube link ({tries + 1}/2) ...")
            try:
                if track.get("webpage_url") or track.get("url"):
                    track["stream_resolved"] = False
                    sources.ensure_stream(track)
                    self.player.play(track)
                    self._push_status()
                    self._start_video_share(track)
                    return
            except Exception as exc:
                err = str(exc)
        self._log(f"Playback error: {err}")
        self._reply_now(f"⚠ Playback error: {err}")
        msg = self._advance()
        if msg and msg != "⏹ Playback stopped.":
            self._reply_now(msg)

    def _on_track_finished(self, track):
        if self.current is not track:
            return
        msg = self._advance()
        if msg:
            self._reply_now(msg)

    # ------------------------------------------------------------------ status
    def _push_status(self):
        client = self.client
        if client is None:
            return
        if self._eas_status and time.time() < self._eas_status_until:
            text = self._eas_status
        elif self.current:
            if self._eas_status:
                self._eas_status = ""
                self._eas_status_until = 0.0
            title = self.current.get("name") or "Unknown"
            text = f"Paused: {title}" if self.paused else f"Now Playing: {title}"
        else:
            if self._eas_status:
                self._eas_status = ""
                self._eas_status_until = 0.0
            text = str(self.manager.default_status() or DEFAULT_STATUS)
        mode = self._gender_mode
        client.post(lambda t=text, m=mode: client.change_status(t, m))

    def _clear_eas_status(self, gen=None):
        if gen is not None and gen != self._eas_status_gen:
            return
        if not self._eas_status:
            return
        self._eas_status = ""
        self._eas_status_until = 0.0
        self._eas_status_gen += 1
        self._enqueue(self._push_status)

    def _show_eas_status(self, text, hold=10.0):
        """Show an EAS message in the bot status, then restore the current status."""
        self._eas_status = str(text or "")
        self._eas_status_until = time.time() + hold
        self._eas_status_gen += 1
        gen = self._eas_status_gen
        self._push_status()

        def _clear():
            self._clear_eas_status(gen)

        timer = threading.Timer(hold, _clear)
        timer.daemon = True
        timer.start()
        return gen

    def _reply_now(self, text):
        """Send a message to the bot's channel (background events)."""
        client = self.client
        if not text or client is None:
            return
        try:
            client.send_channel_message(text)
        except Exception:
            pass

    def _send_dm(self, user_id, text):
        client = self.client
        if not text or client is None or not user_id:
            return
        try:
            client.send_private_message(text, user_id)
        except Exception:
            pass

    def _reply(self, text):
        """Reply in the same context as the command (channel or private message)."""
        client = self.client
        if not text or client is None:
            return
        try:
            if getattr(self._ctx, "private", False) and getattr(self._ctx, "uid", 0):
                client.send_private_message(text, self._ctx.uid)
            else:
                client.send_channel_message(text)
        except Exception:
            pass

    def _call_tt(self, fn, timeout=6.0):
        if self.client is None:
            return None
        try:
            return self.client.call_on_tt(fn, timeout=timeout)
        except Exception:
            return None

    # ------------------------------------------------------------------ playback core
    def _stop_dj(self):
        self.dj_active = False

    def _stop_radio_watch(self):
        stop = self._radio_stop
        self._radio_stop = None
        if stop is not None:
            try:
                stop.set()
            except Exception:
                pass
        self._last_icy_title = None

    def _stop_video_share(self):
        share = self._video_share
        self._video_share = None
        if share is not None:
            try:
                share.stop()
            except Exception:
                pass

    def _start_video_share(self, track, start_sec=0.0):
        self._stop_video_share()
        client = self.client
        if not track or client is None:
            return
        if not getattr(client, "logged_in", False) or not getattr(client, "my_channel_id", 0):
            self._log("Video share skipped: the bot is not in a channel.")
            return
        if not sources.is_video_source(track):
            self._log(f"Video share skipped: no video source ({track.get('source')}).")
            return
        try:
            share = video_share.VideoShare(
                client, track, log=self._log, start_sec=start_sec)
            share.start()
            self._video_share = share
        except Exception as exc:
            self._log(f"Video share failed: {exc}")

    def _apply_radio_meta(self, track, meta):
        if self.current is not track:
            return
        if radiomod.apply_radio_metadata(track, meta):
            self._log(f"Radio now playing: {track.get('name')}")
            self._push_status()

    def _start_radio_watch(self, track):
        self._stop_radio_watch()
        if not track or not track.get("radio"):
            return
        stop = threading.Event()
        self._radio_stop = stop

        def _watch():
            while not stop.is_set():
                try:
                    if self.current is not track or self.player is None:
                        break
                    meta = radiomod.radio_metadata(track)
                    if meta:
                        raw = str(meta.get("raw") or "").strip()
                        if raw and raw != self._last_icy_title:
                            self._last_icy_title = raw
                            self._enqueue(self._apply_radio_meta, track, meta)
                            if self.eas_enabled:
                                level, word = radiomod.detect_eas(raw)
                                if level:
                                    self._enqueue(self._trigger_eas, level, raw, word, False)
                except Exception:
                    pass
                stop.wait(6.0)

        threading.Thread(target=_watch, daemon=True, name="MediaBotRadioWatch").start()

    def _play_now(self, track):
        if not track:
            return "Nothing to play."
        try:
            sources.ensure_stream(track)
        except Exception as exc:
            return f"Error: {exc}"
        if self.current is not None:
            self._prev.append(self.current)
            if len(self._prev) > 50:
                self._prev = self._prev[-50:]
        self.current = track
        self.paused = False
        self._history = []
        try:
            self.player.play(track)
        except Exception as exc:
            self.current = None
            return f"Error: {exc}"
        self._push_status()
        self._log(f"Playing: {track.get('name')}")
        self._start_radio_watch(track)
        self._start_video_share(track)
        return f"▶ Now Playing: {track.get('name')}"

    def _advance(self, skip_repeat=False):
        track = self.current
        if track is None:
            return None
        if not skip_repeat and self.repeat == 3:
            try:
                sources.ensure_stream(track)
                self.paused = False
                self.player.play(track)
                self._push_status()
                self._start_video_share(track)
                return f"▶ Now Playing: {track.get('name')}"
            except Exception as exc:
                self._log(f"Repeat failed: {exc}")
        nxt = None
        if self.queue:
            nxt = self.queue.pop(0)
        elif self.repeat == 4 and self._history:
            self.queue = list(self._history)
            self._history = []
            nxt = self.queue.pop(0)
        elif self.autoplay:
            nxt = sources.related_youtube(track, provider=self.search_provider)
        if nxt is None and self.dj_active:
            picked, err = dj.pick_song(provider=self.search_provider)
            if picked:
                picked["dj"] = True
                nxt = picked
            elif err:
                self._log(err)
        if nxt is not None:
            try:
                sources.ensure_stream(nxt)
            except Exception as exc:
                self._log(f"Skipping track: {exc}")
                nxt = None
        if nxt is not None:
            self._prev.append(track)
            if len(self._prev) > 50:
                self._prev = self._prev[-50:]
            self._history.append(track)
            self.current = nxt
            self.paused = False
            try:
                self.player.play(nxt)
            except Exception as exc:
                self.current = None
                self.player.stop()
                self._push_status()
                return f"Error: {exc}"
            if nxt.get("dj"):
                dj.record_song(nxt)
            self._push_status()
            self._log(f"Playing: {nxt.get('name')}")
            self._start_radio_watch(nxt)
            self._start_video_share(nxt)
            return f"▶ Now Playing: {nxt.get('name')}"
        self.current = None
        self.paused = False
        self._stop_radio_watch()
        self._stop_video_share()
        self.player.stop()
        self._push_status()
        self._log("Playback stopped.")
        return "⏹ Playback stopped."

    def _stop_playback(self, clear_queue=True):
        self._stop_radio_watch()
        self._stop_video_share()
        if self.player:
            self.player.stop()
        self.current = None
        self.paused = False
        if clear_queue:
            self.queue = []
        self._history = []
        self._push_status()

    # ------------------------------------------------------------------ admin / access
    def _admins(self):
        raw = str(self.cfg.get("admins") or "")
        return [a.strip().lower() for a in raw.replace(";", ",").split(",") if a.strip()]

    def _is_admin(self, username):
        admins = self._admins()
        if not admins:
            return True
        return (username or "").strip().lower() in admins

    # ------------------------------------------------------------------ EAS
    def _tts_wav(self, text):
        if os.name != "nt":
            return None
        folder = os.path.join(config.DATA_DIR, "tts")
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            return None
        out = os.path.join(folder, f"eas_{int(time.time() * 1000)}.wav")
        script = os.path.join(folder, f"eas_{int(time.time() * 1000)}.ps1")
        safe_text = str(text or "").replace("'", "''")
        safe_out = out.replace("'", "''")
        try:
            with open(script, "w", encoding="utf-8") as f:
                f.write("Add-Type -AssemblyName System.Speech\n")
                f.write("$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n")
                f.write(f"$s.SetOutputToWaveFile('{safe_out}')\n")
                f.write(f"$s.Speak('{safe_text}')\n")
                f.write("$s.Dispose()\n")
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
                creationflags=CREATE_NO_WINDOW)
        except Exception:
            out = None
        try:
            os.remove(script)
        except Exception:
            pass
        if out and os.path.isfile(out) and os.path.getsize(out) > 100:
            return out
        return None

    def _trigger_eas(self, level, title, word="", test=False):
        level = level if level in eas.LEVEL_NAMES else "warning"
        label = eas.LEVEL_NAMES.get(level, level.title())
        prefix = "EAS TEST" if test else "EAS ALERT"
        self._log(f"{prefix} ({label}): {title}")
        text = f"⚠️ {prefix} ({label}): {title}"
        mode = self.eas_mode
        if mode == "display":
            self._show_eas_status(text, hold=10.0)
            return
        path = eas.alert_sound(self.store, level)
        if mode == "voice":
            wav = self._tts_wav(f"Emergency Alert. {label}. {title}")
            if wav:
                path = wav
        gen = self._show_eas_status(text, hold=120.0)
        if self.player and path:
            ok = self.player.play_overlay_file(
                path, on_done=lambda g=gen: self._enqueue(self._clear_eas_status, g))
            if not ok:
                self._show_eas_status(text, hold=10.0)
        else:
            self._show_eas_status(text, hold=10.0)

    # ------------------------------------------------------------------ time voice packs
    def _start_time_scheduler(self):
        try:
            if self._time_stop is not None:
                self._time_stop.set()
        except Exception:
            pass
        stop = threading.Event()
        self._time_stop = stop

        def _loop():
            while not stop.is_set():
                try:
                    interval = int(self._time_interval or 0)
                    if interval > 0 and self.client is not None and self.client.logged_in:
                        now = datetime.datetime.now()
                        key = (now.date(), now.hour, now.minute)
                        if now.minute % interval == 0 and key != self._time_last_key:
                            self._time_last_key = key
                            self._enqueue(self._do_time_announce, now.hour, now.minute, False)
                except Exception:
                    pass
                stop.wait(1.0)

        threading.Thread(target=_loop, daemon=True, name="MediaBotClock").start()

    def _do_time_announce(self, hour, minute, manual=False):
        clip = timevoice.make_time_announcement(hour, minute, self._time_voice_pack)
        if not clip:
            if manual:
                return ("⚠ No 'Bot Clock' voice pack or no matching time clip was found. "
                        "Place hrsXX/minXX.mp3 files in DATA\\Bot Clock\\Time and use tm to check the packs.")
            self._log(f"Time announce ({hour:02d}:{minute:02d}): no matching clip in the active pack.")
            return None
        if self.player:
            def _cleanup(p=clip):
                try:
                    os.remove(p)
                except Exception:
                    pass
            self.player.play_overlay_file(clip, on_done=_cleanup)
        return f"🕒 Announcing the time: {hour:02d}:{minute:02d}"

    # ------------------------------------------------------------------ chat entry
    def _handle_text(self, msg):
        text = (msg.get("text") or "").strip()
        if not text:
            return
        parts = text.split(None, 1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        user = (msg.get("username") or "").strip()
        user_id = int(msg.get("user_id") or 0)
        msg_type = int(msg.get("msg_type") or 0)
        private = (msg_type == 1)  # MSGTYPE_USER
        if self.client is None or not self.client.logged_in:
            return
        self._ctx.private = private
        self._ctx.uid = user_id
        try:
            admin = self._is_admin(user)
            # Help is always sent by private message, never in the channel chat.
            if cmd in ("h", "help"):
                self._send_dm(user_id, HELP_TEXT)
                return
            if self._pending is not None:
                res = self._handle_pending(text, cmd, arg, user, user_id, admin)
                if res is not False:
                    if res:
                        self._reply(res)
                    return
            if self.locked and not admin and cmd not in ("h", "help", "about"):
                self._reply("🔒 Bot is locked. Only admins can use it.")
                return
            try:
                reply = self._dispatch(cmd, arg, user, admin, user_id)
            except Exception as exc:
                self._log(f"Command '{cmd}' failed: {exc}")
                reply = f"Error: {exc}"
            if reply:
                if isinstance(reply, (list, tuple)):
                    for line in reply:
                        self._reply(line)
                else:
                    self._reply(reply)
        finally:
            self._ctx.private = False
            self._ctx.uid = 0

    # ------------------------------------------------------------------ pending flows
    def _handle_pending(self, text, cmd, arg, user, user_id, admin):
        p = self._pending
        if not p:
            return False
        kind = p.get("type")
        low = text.strip().lower()
        if kind == "wp":
            if low in ("0", "cancel"):
                self._pending = None
                return "❌ Cancelled."
            if "wattpad.com" not in low:
                return "❌ Invalid Wattpad link. Paste a wattpad.com/story/ link, or send 0 to cancel."
            self._pending = None
            self._reply("⏳ Processing Wattpad story...")
            threading.Thread(target=self._wattpad_worker, args=(text.strip(),), daemon=True, name="MediaBotWattpad").start()
            return None
        if kind == "re":
            stage = p.get("stage")
            if low in ("0", "cancel"):
                self._pending = None
                return "❌ Cancelled."
            if stage == "count":
                try:
                    count = int(low)
                except Exception:
                    return "Please type a number (from 1 to 100), or 0 to cancel."
                if count < 1 or count > 100:
                    return "Please type a number (from 1 to 100), or 0 to cancel."
                p["count"] = count
                p["stage"] = "name"
                return "What should the private channel be called?"
            if stage == "name":
                name = text.strip()[:40]
                if not name:
                    return "Please type a channel name."
                p["name"] = name
                p["stage"] = "quality"
                return "Channel quality? Reply 1 (low), 2 (normal), or 3 (high)."
            if stage == "quality":
                quality = low if low in ("1", "2", "3", "low", "normal", "high") else "2"
                name = p.get("name") or "Private"
                count = int(p.get("count") or 2)
                self._pending = None
                return self._create_private_channel(name, count, quality, user_id)
            self._pending = None
            return "❌ Cancelled."
        self._pending = None
        return False

    def _create_private_channel(self, name, count, quality, user_id):
        if self.client is None:
            return "❌ The bot is not connected."
        res = self.client.create_channel_and_move(name, count, user_id, timeout=10.0)
        ok, cid, moved = res if isinstance(res, tuple) else (False, 0, False)
        self._log(f"re: create private channel '{name}' (#{cid}) result={ok} moved={moved}")
        if not ok:
            return "❌ Couldn't create the private channel. Try again later."
        if moved:
            return f"✅ Your private channel '{name}' is ready (max {count} people)."
        return (f"✅ Your private channel '{name}' is ready (max {count} people). "
                "Join it from the channel list.")

    # ------------------------------------------------------------------ workers
    def _wattpad_worker(self, url):
        try:
            title, text = wattpad.fetch_story(url)
            path = wattpad.save_story(title, text)
            ok, msg = self.client.upload_file(path) if self.client else (False, "Not connected.")
            if ok:
                self._reply_now(f"✅ Wattpad story uploaded: {os.path.basename(path)}")
            else:
                self._reply_now(f"⚠ Could not upload the Wattpad story: {msg}")
        except Exception as exc:
            self._reply_now(f"❌ Wattpad error: {exc}")

    def _dl_worker(self, track):
        work = tempfile.mkdtemp(prefix="ct_dl_")
        try:
            if track.get("source") == "local" and os.path.isfile(track.get("url") or ""):
                path = track.get("url")
                ok, msg = self.client.upload_file(path) if self.client else (False, "Not connected.")
                self._reply_now(f"✅ Uploaded: {os.path.basename(path)}" if ok else f"❌ Upload failed: {msg}")
                return
            path = sources.download_track(dict(track), work, video=False)
            ok, msg = self.client.upload_file(path) if self.client else (False, "Not connected.")
            if ok:
                self._reply_now(f"✅ Uploaded: {os.path.basename(path)}")
            else:
                self._reply_now(f"❌ Upload failed: {msg}")
        except Exception as exc:
            self._reply_now(f"❌ Download failed: {exc}")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _dlp_worker(self, name, tracks, fmt):
        zip_path = None
        try:
            zip_path, count = sources.download_playlist_tracks(tracks, fmt)
            ok, msg = self.client.upload_file(zip_path) if self.client else (False, "Not connected.")
            if ok:
                self._reply_now(f"✅ Playlist '{name}' uploaded as {os.path.basename(zip_path)} ({count} tracks).")
            else:
                self._reply_now(f"❌ Playlist '{name}' was downloaded, but upload failed: {msg}")
        except Exception as exc:
            self._reply_now(f"❌ Playlist download failed: {exc}")
        finally:
            if zip_path:
                try:
                    os.remove(zip_path)
                except Exception:
                    pass

    def _pip_worker(self, package, label):
        python_cmd = None
        for cand in (["python", "-m", "pip"], ["py", "-m", "pip"]):
            try:
                res = subprocess.run(cand + ["--version"], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, timeout=10,
                                     creationflags=CREATE_NO_WINDOW)
                if res.returncode == 0:
                    python_cmd = cand
                    break
            except Exception:
                continue
        if python_cmd is None:
            self._reply_now(f"❌ {label} failed: Python/pip was not found on this PC.")
            return
        try:
            res = subprocess.run(python_cmd + ["install", "--upgrade", package],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 timeout=300, creationflags=CREATE_NO_WINDOW)
            if res.returncode == 0:
                self._reply_now(f"✅ {label} finished ({package}).")
            else:
                tail = (res.stdout or "").strip().splitlines()[-1:] or ["pip error"]
                self._reply_now(f"❌ {label} failed: {tail[0]}")
        except Exception as exc:
            self._reply_now(f"❌ {label} failed: {exc}")

    # ------------------------------------------------------------------ DJ
    def _play_dj_next(self):
        picked, err = dj.pick_song(provider=self.search_provider)
        if not picked:
            return f"❌ {err or 'No songs found for DJ Radio.'}"
        picked["dj"] = True
        msg = self._play_now(picked)
        dj.record_song(picked)
        return msg

    # ------------------------------------------------------------------ dispatch
    def _dispatch(self, cmd, arg, user, admin, user_id=0):
        # ----- help / about
        if cmd == "about":
            return ABOUT_TEXT

        # ----- playback
        if cmd == "p":
            if not arg:
                return "Usage: p <song or URL>"
            self._stop_dj()
            if sources.is_url(arg):
                self._reply(f"Getting {arg}. Now Loading, Please wait...")
            elif not os.path.isfile(os.path.expanduser(arg.strip('"'))):
                self._reply("⏳ Searching...")
            track = sources.resolve_play(arg, provider=self.search_provider)
            if not track:
                return f"No results found for: {arg}"
            return self._play_now(track)
        if cmd == "u":
            if not arg:
                return "Usage: u <url>"
            if not sources.is_url(arg):
                return "Usage: u <url>"
            self._stop_dj()
            self._reply(f"Getting {arg}. Now Loading, Please wait...")
            track = sources.resolve_play(arg, provider=self.search_provider)
            if not track:
                return f"No results found for: {arg}"
            return self._play_now(track)
        if cmd == "l":
            if not arg or not sources.is_url(arg):
                return "Usage: l <direct stream URL>"
            self._stop_dj()
            self._reply(f"Getting {arg}. Now Loading, Please wait...")
            track = sources.resolve_play(arg, direct=True)
            if not track:
                return "Usage: l <direct stream URL>"
            return self._play_now(track)
        if cmd in ("rf", "ra"):
            if not arg:
                return f"Usage: {cmd} <frequency or station id>"
            self._stop_dj()
            self._reply("⏳ Searching radio stations...")
            track, err = radiomod.resolve_radio(arg, "fm" if cmd == "rf" else "am")
            if err:
                return f"❌ {err}"
            return self._play_now(track)
        if cmd == "wx":
            if not arg:
                return "Usage: Wx <station id>  (example: Wx KEC60)"
            self._stop_dj()
            self._reply("⏳ Searching NOAA weather radio...")
            track, err = radiomod.resolve_weather(arg)
            if err:
                return f"❌ {err}"
            return self._play_now(track)
        if cmd == "s":
            self._stop_dj()
            if self.current is None and not self.queue:
                return "Nothing is playing."
            self._stop_playback(clear_queue=True)
            return "⏹ Playback stopped and queue cleared."
        if cmd == "x":
            if self.current is None:
                return "Nothing is playing."
            if self.paused:
                if self.player.resume():
                    self.paused = False
                    self._push_status()
                    self._start_video_share(self.current, self.player.position())
                    return "▶ Resumed."
                return "Error: could not resume."
            if self.player.pause():
                self.paused = True
                self._stop_video_share()
                self._push_status()
                return "⏸ Paused."
            return "Nothing is playing."
        if cmd == "n":
            if self.dj_active:
                return self._play_dj_next()
            if self.current is None:
                if self.queue:
                    return self._play_now(self.queue.pop(0))
                return "Nothing is playing."
            return self._advance(skip_repeat=True)
        if cmd == "b":
            if not self._prev:
                return "No previous track."
            track = self._prev.pop()
            self.current = track
            self.paused = False
            try:
                sources.ensure_stream(track)
                self.player.play(track)
            except Exception as exc:
                return f"Error: {exc}"
            self._push_status()
            self._start_radio_watch(track)
            self._start_video_share(track)
            return f"▶ Now Playing: {track.get('name')}"
        if cmd == "v":
            if not arg:
                return f"🔊 Volume: {self.volume}%"
            try:
                val = int(round(float(arg)))
            except Exception:
                return "Usage: v <0-250>"
            val = max(0, min(250, val))
            self.volume = val
            self._cfg_set("volume", val)
            if self.player:
                self.player.set_volume(val)
            return f"🔊 Volume set to {val}%"
        if cmd == "dv":
            if not arg:
                return f"Default volume: {self.volume}%"
            try:
                val = int(round(float(arg)))
            except Exception:
                return "Usage: dv <0-250>"
            val = max(0, min(250, val))
            self._cfg_set("volume", val)
            self.volume = val
            if self.player:
                self.player.set_volume(val)
            return f"Default volume set to {val}%"
        if cmd == "e":
            if not arg:
                return f"Speed: {self.speed}x"
            try:
                rate = float(arg)
            except Exception:
                return "Usage: e <0.25-4>"
            if rate < 0.25 or rate > 4.0:
                return "Usage: e <0.25-4>"
            self.speed = rate
            if self.player:
                self.player.set_speed(rate)
                if self.current is not None and not self.paused:
                    self._start_video_share(self.current, self.player.position())
            return f"Speed set to {rate}x"
        if cmd == "j":
            if self.current is None:
                return "Nothing is playing."
            if not arg:
                return "Usage: j <seconds>"
            try:
                pos = float(arg)
            except Exception:
                return "Usage: j <seconds>"
            if pos < 0:
                pos = 0
            self.player.seek(pos)
            if self.current is not None and not self.paused:
                self._start_video_share(self.current, self.player.position())
            return f"⏩ Jumped to {sources.format_duration(pos)}"
        if cmd == "ff":
            if self.current is None:
                return "Nothing is playing."
            step = 10.0
            if arg:
                try:
                    step = abs(float(arg))
                except Exception:
                    return "Usage: ff [seconds]"
            self.player.seek_relative(step)
            if self.current is not None and not self.paused:
                self._start_video_share(self.current, self.player.position())
            return f"⏩ +{int(step)}s"
        if cmd == "rw":
            if self.current is None:
                return "Nothing is playing."
            step = 10.0
            if arg:
                try:
                    step = abs(float(arg))
                except Exception:
                    return "Usage: rw [seconds]"
            self.player.seek_relative(-step)
            if self.current is not None and not self.paused:
                self._start_video_share(self.current, self.player.position())
            return f"⏪ -{int(step)}s"
        if cmd == "t":
            if self.current is None:
                return "Nothing is playing yet."
            pos = self.player.position()
            dur = self.player.duration(self.current)
            if dur > 0:
                return f"🕒 {sources.format_duration(pos)} / {sources.format_duration(dur)}"
            return f"🕒 {sources.format_duration(pos)}"
        if cmd == "ct":
            if self.current is None:
                return "Nothing is playing yet."
            return f"🎵 {self.current.get('name')}"

        # ----- radio extra EAS commands
        if cmd == "aa":
            if not admin:
                return "⛔ Access denied."
            self.eas_enabled = True
            self._cfg_set("eas_enabled", "yes")
            return "⚠️ EAS Alert Activation is ON. The bot will alert when an EAS alert is detected on a radio station."
        if cmd == "ao":
            if not admin:
                return "⛔ Access denied."
            self.eas_enabled = False
            self._cfg_set("eas_enabled", "no")
            return "✅ EAS Alert Activation is OFF."
        if cmd == "alt":
            if not admin:
                return "⛔ Access denied."
            low = arg.lower().strip()
            if not low:
                return (f"⚠️ EAS alert type: {self.eas_mode}. "
                        "Usage: ALT siren | display | voice, or ALT Test [warning | watch | advisory]")
            words = low.split()
            if words and words[0] == "test":
                level = "warning"
                if len(words) == 2 and words[1] in eas.LEVEL_KEYS:
                    level = words[1]
                elif len(words) > 2 or (len(words) == 2 and words[1] not in eas.LEVEL_KEYS):
                    return "Usage: ALT Test [warning | watch | advisory]"
                self._enqueue(self._trigger_eas, level, "EAS Test Alert", "test", True)
                return None
            if low in ("siren", "display", "voice"):
                self.eas_mode = low
                self._cfg_set("eas_mode", low)
                return f"⚠️ EAS alert type set to: {low}."
            return "Usage: ALT siren | display | voice, or ALT Test [warning | watch | advisory]"

        # ----- AI
        if cmd == "ai":
            if not arg:
                return "Usage: ai <question>"
            self._reply("🤔 Thinking...")
            answer = ai.ask_ai(arg)
            full = f"🤖 {answer}"
            chunks = lyrics.chunk_text(full, 450)
            if not chunks:
                return "The AI did not give an answer."
            for part in chunks:
                self._reply(part)
            return None

        # ----- lyrics
        if cmd in ("ly", "lyrics"):
            self._reply("🔍 Searching lyrics...")
            artist = ""
            title = ""
            query = arg
            if not arg:
                cur = self.current
                if cur is None:
                    return "No recent song to search lyrics for. Use 'ly <song title>' to search for a specific song."
                if cur.get("source") == "yt":
                    artist = cur.get("uploader") or ""
                    title = cur.get("title") or ""
                    query = f"{artist} - {title}" if artist else title
                else:
                    artist = cur.get("artist") or ""
                    title = cur.get("title") or ""
                    query = cur.get("name") or title
            res = lyrics.fetch_lyrics(query, artist=artist, title=title)
            if not res:
                return "Lyrics not found."
            header = f"🎵 {res['title']} (source: {res['source']})"
            self._reply(header)
            for part in lyrics.chunk_text(res["lyrics"], 450):
                self._reply(part)
            return None

        # ----- queue
        if cmd == "q":
            if not arg:
                return "Usage: q <song or URL>"
            self._reply("⏳ Searching...")
            track = sources.resolve_play(arg, provider=self.search_provider)
            if not track:
                return f"No results found for: {arg}"
            self.queue.append(track)
            return f"✅ Added to queue #{len(self.queue)}: {track.get('name')}"
        if cmd == "queue":
            if not self.queue and self.current is None:
                return "The queue is empty."
            lines = []
            count = len(self.queue) + (1 if self.current else 0)
            lines.append(f"📋 Queue ({count} song{'s' if count != 1 else ''}):")
            if self.current is not None:
                lines.append(f"▶ {self.current.get('name')}")
            for i, t in enumerate(self.queue[:15], start=1):
                lines.append(f"{i}. {t.get('name')}")
            if len(self.queue) > 15:
                lines.append(f"... and {len(self.queue) - 15} more")
            lines.append("Use 'qd <number>' to remove.")
            return lines
        if cmd == "qd":
            if not self.queue:
                return "Queue is empty."
            if not arg:
                return "Usage: qd <number>"
            try:
                idx = int(arg)
            except Exception:
                return "Usage: qd <number>"
            if idx < 1 or idx > len(self.queue):
                return f"Invalid queue number. Queue has {len(self.queue)} items."
            removed = self.queue.pop(idx - 1)
            return f"✅ Removed: {removed.get('name')}"
        if cmd == "pq":
            if not self.queue:
                return "Queue is empty. Add songs first."
            self._stop_dj()
            track = self.queue.pop(0)
            return self._play_now(track)
        if cmd == "sh":
            self.shuffle = not self.shuffle
            if self.shuffle:
                random.shuffle(self.queue)
            return "🔀 Shuffle ON" if self.shuffle else "🔀 Shuffle OFF"
        if cmd == "m":
            modes = {"2": (2, "once"), "3": (3, "repeat one"), "4": (4, "repeat all")}
            if not arg:
                names = {2: "once", 3: "repeat one", 4: "repeat all"}
                return f"Repeat mode: {names.get(self.repeat, 'once')}"
            if arg not in modes:
                return "Options: m 2 (once), m 3 (repeat one), m 4 (repeat all)"
            self.repeat, name = modes[arg]
            return f"Repeat mode set to: {name}"
        if cmd == "un":
            self.autoplay = not self.autoplay
            if self.autoplay and not sources.cookies_file():
                return ("♾ Autoplay ON (basic mode — no cookies.txt detected, so YouTube can sometimes get "
                        "recommendations or block them). Import cookies.txt in Media Bot settings for better results.")
            return "♾ Autoplay ON" if self.autoplay else "♾ Autoplay OFF"

        # ----- search provider
        if cmd in ("ytm", "yt"):
            prov = "ytm" if cmd == "ytm" else "yt"
            if self.search_provider == prov:
                return ("🎵 YouTube Music is already on: searches and autoplay play official Topic songs only. "
                        "Type yt for normal YouTube." if prov == "ytm" else
                        "▶ YouTube is already on: searches use all of YouTube. Type ytm for YouTube Music.")
            self.search_provider = prov
            self._cfg_set("search_provider", prov)
            return ("🎵 Provider: YouTube Music. Searches and autoplay now play official Topic songs only."
                    if prov == "ytm" else
                    "▶ Provider: YouTube. Searches and autoplay use all of YouTube again.")

        # ----- favorites
        if cmd == "fe":
            if self.current is None:
                return "Nothing is playing to add."
            key = self.current.get("webpage_url") or self.current.get("url")
            existing = [f.get("webpage_url") or f.get("url") for f in self.library.favorites]
            if key not in existing:
                self.library.favorites.append(dict(self.current))
                self.library.save()
            return f"⭐ Added to favorites: {self.current.get('name')}"
        if cmd == "fl":
            if not self.library.favorites:
                return "No favorites yet. Use 'fe' while playing."
            lines = ["⭐ Favorites:"]
            for i, t in enumerate(self.library.favorites[:20], start=1):
                lines.append(f"{i}. {t.get('name')}")
            lines.append("Use 'pf <number>' to play.")
            return lines
        if cmd == "pf":
            if not arg:
                return "Usage: pf <number>"
            try:
                idx = int(arg)
            except Exception:
                return "Usage: pf <number>"
            if idx < 1 or idx > len(self.library.favorites):
                return f"Favorite #{idx} not found."
            self._stop_dj()
            return self._play_now(dict(self.library.favorites[idx - 1]))
        if cmd == "fer":
            if not arg:
                return "Usage: fer <number>"
            try:
                idx = int(arg)
            except Exception:
                return "Usage: fer <number>"
            if idx < 1 or idx > len(self.library.favorites):
                return f"Favorite #{idx} not found."
            removed = self.library.favorites.pop(idx - 1)
            self.library.save()
            return f"✅ Removed favorite: {removed.get('name')}."

        # ----- playlists
        if cmd == "pl":
            names = list(self.library.playlists.keys())
            if not names:
                return "No playlists. Use 'pln <name>' to create one."
            if arg:
                try:
                    idx = int(arg)
                except Exception:
                    return "Usage: pl <number>"
                if idx < 1 or idx > len(names):
                    return "Playlist not found."
                self._stop_dj()
                return self._play_playlist(names[idx - 1])
            lines = ["📋 Playlists:"]
            for i, name in enumerate(names, start=1):
                lines.append(f"  {i}. {name} ({len(self.library.playlists[name])} tracks)")
            lines.append("Use 'pl <number>' to play, 'glp <number>' to send the playlist file.")
            return lines
        if cmd == "pln":
            if not arg:
                return "Usage: pln <name>"
            if arg in self.library.playlists:
                return f"Playlist '{arg}' already exists."
            self.library.playlists[arg] = []
            self.library.save()
            return f"✅ Playlist '{arg}' created."
        if cmd == "ad":
            if self.current is None:
                return "Nothing is playing to add."
            if not arg:
                return "Usage: ad <playlist name>"
            name = self._find_playlist_name(arg)
            if name is None:
                name = arg
                self.library.playlists[name] = []
            self.library.playlists[name].append(dict(self.current))
            self.library.save()
            return f"✅ Added to playlist '{name}'."
        if cmd == "glp":
            if not arg:
                names = list(self.library.playlists.keys())
                if not names:
                    return "No playlists."
                lines = ["📋 Playlists:"]
                for i, name in enumerate(names, start=1):
                    lines.append(f"  {i}. {name} ({len(self.library.playlists[name])} tracks)")
                lines.append("Use 'glp <number>' to send the playlist file to the channel.")
                return lines
            name = self._find_playlist_name(arg)
            if name is None:
                return "Playlist not found."
            return self._share_playlist(name)
        if cmd == "del":
            if not self.library.playlists:
                return "No playlists."
            parts = arg.rsplit(None, 1)
            if len(parts) != 2:
                return "Usage: del <playlist> <track number>"
            pl_ref, num_txt = parts
            try:
                num = int(num_txt)
            except Exception:
                return "Usage: del <playlist> <track number>"
            name = self._find_playlist_name(pl_ref)
            if name is None:
                return "Playlist not found."
            tracks = self.library.playlists.get(name) or []
            if num < 1 or num > len(tracks):
                return "Invalid selection."
            removed = tracks.pop(num - 1)
            self.library.save()
            return f"✅ Removed track '{removed.get('name')}' from '{name}'."
        if cmd == "dlp":
            parts = arg.split()
            if not parts:
                return "Usage: dlp <playlist number> [1 = Audio / 2 = Video]"
            fmt = "audio"
            if len(parts) > 1:
                second = parts[1].lower()
                if second in ("2", "video", "mp4", "v"):
                    fmt = "video"
                elif second in ("1", "audio", "mp3", "a"):
                    fmt = "audio"
                else:
                    return "Usage: dlp <playlist number> [1 = Audio / 2 = Video]"
            name = self._find_playlist_name(parts[0])
            if name is None:
                return "Playlist not found."
            tracks = [dict(t) for t in (self.library.playlists.get(name) or [])]
            if not tracks:
                return "Playlist is empty."
            self._reply(f"⬇ Downloading playlist '{name}' ({len(tracks)} tracks, {fmt})...")
            threading.Thread(target=self._dlp_worker, args=(name, tracks, fmt),
                             daemon=True, name="MediaBotDlp").start()
            return None

        # ----- local files
        if cmd == "lf":
            if not arg:
                return ("💾 Local File Browser\n"
                        "lf <folder> — browse and play a local folder\n"
                        "lf <file> — play a local file directly\n"
                        "Examples: lf C:\\Music  |  lf C:\\Music\\song.mp3")
            self._stop_dj()
            tracks = sources.scan_local(arg)
            if not tracks:
                return f"No audio files found: {arg}"
            if len(tracks) == 1:
                return self._play_now(tracks[0])
            first, rest = tracks[0], tracks[1:]
            self.queue.extend(rest)
            msg = self._play_now(first)
            return [msg, f"✅ Added {len(rest)} tracks to the queue."]

        # ----- Spotify
        if cmd == "sp":
            if not arg:
                return "Usage: sp <song or spotify link>"
            low = arg.lower().strip()
            if low == "status":
                return spotify.status_text()
            if low == "link":
                return ("Spotify account linking is not available in ColliderTalk Media Box. "
                        "Spotify links and searches play through YouTube instead.")
            queries, label, err = spotify.resolve_spotify(arg)
            if err:
                return f"❌ {err}"
            if not queries:
                return "No Spotify link found."
            self._stop_dj()
            self._reply("🔗 Loading Spotify...")
            tracks = []
            for q in queries[:25]:
                try:
                    t = sources.resolve_play(q, provider=self.search_provider)
                except Exception:
                    t = None
                if t:
                    tracks.append(t)
            if not tracks:
                return f"No results found for: {arg}"
            if len(tracks) == 1:
                return self._play_now(tracks[0])
            first, rest = tracks[0], tracks[1:]
            self.queue.extend(rest)
            msg = self._play_now(first)
            return [msg, f"▶ Spotify loaded: {label} ({len(tracks)} tracks)"]

        # ----- Wattpad
        if cmd in ("wp", "wattpad"):
            if arg:
                self._reply("⏳ Processing Wattpad story...")
                threading.Thread(target=self._wattpad_worker, args=(arg,), daemon=True,
                                 name="MediaBotWattpad").start()
                return None
            self._pending = {"type": "wp"}
            return "📖 Paste your Wattpad story link (send 0 to cancel):"

        # ----- downloads / updates
        if cmd == "dl":
            if self.current is None:
                return "Nothing is playing."
            if self.current.get("source") == "radio":
                return "❌ Radio streams cannot be downloaded."
            self._reply("⬇ Downloading current track...")
            threading.Thread(target=self._dl_worker, args=(dict(self.current),), daemon=True,
                             name="MediaBotDl").start()
            return None
        if cmd in ("ytup", "potup"):
            if cmd == "ytup":
                self._reply("⏳ Updating yt-dlp...")
                threading.Thread(target=self._pip_worker, args=("yt-dlp", "yt-dlp update"),
                                 daemon=True, name="MediaBotPip").start()
            else:
                self._reply("⏳ Installing/updating the PO Token provider plugin...")
                threading.Thread(target=self._pip_worker,
                                 args=("bgutil-ytdlp-pot-provider", "PO Token plugin update"),
                                 daemon=True, name="MediaBotPip").start()
            return None

        # ----- time voice packs
        if cmd == "oras":
            now = datetime.datetime.now()
            return self._do_time_announce(now.hour, now.minute, manual=True)
        if cmd in ("orasinterval", "k"):
            if not arg:
                if self._time_interval:
                    return f"🕒 Auto time announcement: every {self._time_interval} minutes"
                return "🕒 Auto time announcement: OFF. Usage: orasinterval <off/1/5/30/60> (alias: k)"
            low = arg.lower().strip()
            if low in ("off", "0", "no", "stop"):
                self._time_interval = 0
                self._cfg_set("time_announce_interval", 0)
                return "✅ Auto time announcement: OFF"
            try:
                mins = int(float(low))
            except Exception:
                return "Usage: orasinterval <off/1/5/30/60> — announces the time every X minutes. 'off' to disable."
            mins = max(1, min(1440, mins))
            self._time_interval = mins
            self._cfg_set("time_announce_interval", mins)
            return f"✅ Auto time announcement: every {mins} minutes"
        if cmd == "tm":
            return timevoice.list_packs_text(self._time_voice_pack)
        if cmd == "tmm":
            self._time_voice_pack = 0
            self._cfg_set("time_voice_pack", 0)
            return "✅ Time voice pack changed: Time"
        if re.fullmatch(r"tm\d+", cmd):
            idx = int(cmd[2:])
            packs = timevoice.scan_packs()
            if idx not in packs:
                return (f"❌ Pack 'Time {idx}' was not found in the 'Bot Clock' folder. "
                        "Type tm to see the available packs.")
            self._time_voice_pack = idx
            self._cfg_set("time_voice_pack", idx)
            return f"✅ Time voice pack changed: {timevoice.pack_label(idx)}"

        # ----- settings
        if cmd == "xf":
            if not arg:
                return f"🎚 Crossfade: {self._cfg_get('crossfade_seconds', 0) or 0}s (use 'xf <seconds>', 0 = off)"
            try:
                sec = max(0.0, min(30.0, float(arg)))
            except Exception:
                return "Usage: xf <seconds>"
            self._cfg_set("crossfade_seconds", sec)
            if self.player:
                self.player.set_crossfade(sec)
            if sec <= 0:
                return "🎚 Crossfade OFF (0s)."
            return f"🎚 Crossfade set to {sec:g}s."
        if cmd == "lang":
            if not arg:
                return "Usage: lang <code>  (examples: en, es, de, fr, tl)"
            code = arg.strip().lower()[:8]
            try:
                self.store.set("lang", code)
            except Exception:
                pass
            return f"✅ Language set to: {code}"
        if cmd == "cg":
            if not admin:
                return "⛔ Access denied."
            if not arg:
                return "Usage: cg male/female/neutral"
            choice = arg.lower()
            if choice in ("male", "man", "m"):
                self._gender_mode = STATUSMODE_MALE
                self._cfg_set("gender", "Man")
                self._push_status()
                return "♂ Gender set to male."
            if choice in ("female", "woman", "f"):
                self._gender_mode = STATUSMODE_FEMALE
                self._cfg_set("gender", "Woman")
                self._push_status()
                return "♀ Gender set to female."
            if choice in ("neutral", "n"):
                self._gender_mode = 0
                self._cfg_set("gender", "Neutral")
                self._push_status()
                return "⚪ Gender set to neutral."
            return "Usage: cg male/female/neutral"
        if cmd == "cn":
            if not admin:
                return "⛔ Access denied."
            if not arg:
                return "Usage: cn <nickname>"
            client = self.client
            client.post(lambda n=arg: client.change_nickname(n))
            self._cfg_set("nickname", arg)
            return f"✅ Nickname changed to: {arg}"
        if cmd == "lock":
            if not admin:
                return "⛔ Access denied."
            self.locked = not self.locked
            return "🔒 Bot locked — admins only." if self.locked else "🔓 Bot unlocked — everyone can use."
        if cmd == "adminadd":
            if not admin:
                return "⛔ Access denied."
            if not arg:
                return "Usage: adminadd <username>"
            admins = self._admins()
            if arg.lower() in admins:
                return f"'{arg}' is already an admin."
            admins.append(arg.lower())
            self._cfg_set("admins", ", ".join(admins))
            return f"✅ Admin granted to: {arg}"
        if cmd == "admindel":
            if not admin:
                return "⛔ Access denied."
            if not arg:
                return "Usage: admindel <username>"
            admins = self._admins()
            if arg.lower() not in admins:
                return f"User '{arg}' not found in admin list."
            admins.remove(arg.lower())
            self._cfg_set("admins", ", ".join(admins))
            return f"✅ Admin revoked from: {arg}"
        if cmd == "adminlist":
            admins = self._admins()
            if not admins:
                return "No admins configured."
            return ["👑 Admins:"] + [f"  {a}" for a in admins]
        if cmd == "rs":
            if not admin:
                return "⛔ Access denied."
            self._reply("🔄 Restarting...")
            self.restart_bot()
            return None
        if cmd == "qt":
            if not admin:
                return "⛔ Access denied."
            self._reply("👋 Bot stopping.")
            self._enqueue(self.manager.stop_server, self.server_id)
            return None

        # ----- private channel / channel lock
        if cmd == "re":
            self._pending = {"type": "re", "stage": "count"}
            return ("🔒 Private channel — how many people should it hold (including you)? "
                    "Reply a number from 1 to 100, or 0 to cancel.")
        if cmd in ("lc", "ulc"):
            if not admin:
                return "⛔ Access denied."
            if self.client is None or not self.client.logged_in or not self.client.my_channel_id:
                return "The bot is not in a channel."
            cid = int(self.client.my_channel_id)
            if cmd == "lc":
                pw = str(random.randint(100000, 999999))
                res = self._call_tt(lambda: self.client.update_channel(cid, password=pw))
                if res:
                    self._channel_lock_pw = pw
                    return "🔒 Channel locked. Others now need the password to join."
                return "❌ Could not lock the channel (the server may not allow it)."
            res = self._call_tt(lambda: self.client.update_channel(cid, password=""))
            if res:
                self._channel_lock_pw = ""
                return "🔓 Channel unlocked."
            return "❌ Could not unlock the channel."

        # ----- messaging
        if cmd == "pm":
            parts = arg.split(None, 1)
            if len(parts) < 2:
                return "Usage: pm <name> <message>\nExample: pm Allan see you later!"
            target_name, body = parts[0].strip(), parts[1].strip()
            if not body:
                return "Usage: pm <name> <message>"
            users = self.client.server_users() if self.client else []
            my_id = int(getattr(self.client, "my_user_id", 0) or 0)
            matches = []
            for u in users:
                try:
                    uid = int(u.nUserID)
                    if uid == my_id:
                        continue
                    nick = str(getattr(u, "szNickname", "") or "").strip()
                    uname = str(getattr(u, "szUsername", "") or "").strip()
                    if target_name.lower() in (nick.lower(), uname.lower()):
                        matches.append((uid, nick or uname))
                except Exception:
                    continue
            if not matches:
                return f"User '{target_name}' is offline."
            if len(matches) > 1:
                names = ", ".join(n for _i, n in matches)
                return f"Multiple users match '{target_name}': {names}. Please be more specific."
            uid, nick = matches[0]
            ok = self.client.send_private_message(f"{body}\n\nFrom {user}", uid)
            return f"✅ PM sent to {nick}." if ok else "Failed to send the PM. Please try again."

        # ----- bingo
        if cmd == "bingo":
            low = arg.lower().strip()
            game = self.bingo
            if low == "stop":
                if not game or not game.active:
                    return "No bingo game is running."
                if not admin and int(user_id or 0) != game.starter_id:
                    return "Only the person who started the bingo game or an admin can stop it."
                game.stop()
                return None
            if game and game.active:
                game.claim(user_id, user)
                return None
            if low:
                return "Usage: bingo  (start a game)  |  bingo stop  (cancel)"
            starter_id = int(user_id or 0)
            game = BingoGame(self, starter_id, user)
            self.bingo = game
            if not game.start():
                if self.bingo is game:
                    self.bingo = None
            return None

        # ----- DJ Radio
        if cmd == "dj":
            low = arg.lower().strip()
            if low == "off":
                self.dj_active = False
                if self.current and self.current.get("dj"):
                    self._stop_playback(clear_queue=False)
                    return "📻 DJ Radio is off. Type dj to turn it back on."
                return "📻 DJ Radio is off. Type dj to turn it back on."
            if low == "now":
                return dj.now_text()
            if low == "lineup":
                return dj.lineup_text()
            if low.startswith("greet"):
                if not admin:
                    return "⛔ Access denied."
                sub = low.split(None, 1)[1].strip() if " " in low else ""
                if sub in ("on", "off"):
                    self.store.set("dj_greet", "yes" if sub == "on" else "no")
                    return f"👋 DJ join greetings are {'ON' if sub == 'on' else 'OFF'}."
                try:
                    cur = str(self.store.get("dj_greet") or "no").lower() in ("yes", "true", "1", "on")
                except Exception:
                    cur = False
                return f"👋 DJ join greetings are {'ON' if cur else 'OFF'}. Usage: dj greet on | dj greet off"
            if not low:
                self.dj_active = True
                cur = dj.current_dj()
                self._reply(f"📻 DJ Radio started — now on air: {cur['name']} ({cur['show']}).")
                return self._play_dj_next()
            return "Usage: dj | dj off | dj now | dj lineup | dj greet on | dj greet off"
        return None

    # ------------------------------------------------------------------ playlist helpers
    def _find_playlist_name(self, ref):
        ref = (ref or "").strip()
        names = list(self.library.playlists.keys())
        for n in names:
            if n.lower() == ref.lower():
                return n
        try:
            idx = int(ref)
        except Exception:
            return None
        if 1 <= idx <= len(names):
            return names[idx - 1]
        return None

    def _share_playlist(self, name):
        tracks = [dict(t) for t in (self.library.playlists.get(name) or [])]
        folder = tempfile.mkdtemp(prefix="ct_pl_")
        safe = re.sub(r"[^A-Za-z0-9 _.-]+", "_", name).strip() or "playlist"
        path = os.path.join(folder, safe + ".json")
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"name": name, "tracks": tracks}, f, ensure_ascii=False, indent=2)
            if self.client is None:
                return "❌ The bot is not connected."
            ok, msg = self.client.upload_file(path)
            if ok:
                return f"✅ Playlist file uploaded: {os.path.basename(path)} ({len(tracks)} tracks)."
            return f"❌ Upload failed: {msg}"
        except Exception as exc:
            return f"❌ Playlist share upload error: {exc}"
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _play_playlist(self, name):
        tracks = [dict(t) for t in (self.library.playlists.get(name) or [])]
        if not tracks:
            return "Playlist is empty."
        first, rest = tracks[0], tracks[1:]
        self.queue.extend(rest)
        msg = self._play_now(first)
        return [msg, f"▶ Playlist loaded: {name} ({len(tracks)} tracks)"]
