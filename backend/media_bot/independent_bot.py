"""One independent bot account, one network thread, one locally selected track."""
from pathlib import Path
from queue import Empty, SimpleQueue
import threading
import time

from independent_client import library_path
from independent_session import IndependentSession, TransportError
from media_bot.voice_playback import VoicePlayback


class IndependentBot:
    def __init__(self, cfg, store, library, manager):
        self.cfg = dict(cfg)
        self.server_id = str(cfg["id"])
        self.manager = manager
        self.state = "stopped"
        self.last_error = ""
        self.playback = None
        self.current = None
        self._commands = SimpleQueue()
        self._closed = threading.Event()
        self._thread = None
        self._multipart = set()
        self._replies = {}
        self._admins = {a.strip() for a in self.cfg.get("admins", "").replace(";", ",").split(",") if a.strip()}

    def _log(self, text):
        self.manager._log(f"Media bot {self.cfg.get('server_name', '')}. {text}")

    def status(self):
        return dict(state=self.state, error=self.last_error, current=self.current)

    def start_bot(self):
        if self._thread or self._closed.is_set():
            return False
        if str(self.cfg.get("encrypted", "no")).lower() not in ("no", "false", "0"):
            self._log("Encrypted voice is unavailable. No connection attempted.")
            return False
        self.state = "connecting"
        self._thread = threading.Thread(target=self._run, daemon=True, name="Independent media bot")
        self._thread.start()
        return True

    def stop_bot(self):
        self._closed.set()
        if self._thread and self._thread != threading.current_thread():
            self._thread.join(timeout=1)
        self.state = "stopped"

    def apply_config(self, data):
        # Do not carry a previous account's permissions across a settings edit.
        self.stop_bot()
        self.manager._on_runtime_stopped(self)
        self._log("Settings changed. Reconnect to use the new account settings.")

    def control(self, action, value=None):
        if self.state != "connected" or self._closed.is_set():
            return False
        self._commands.put((action, value))
        return True

    def set_live_volume(self, value):
        self.control("volume", value)

    def _push_status(self):
        self.control("status")

    def _run(self):
        try:
            with IndependentSession(library_path()) as session:
                self._connect(session)
                if self._closed.is_set():
                    return
                self.playback = VoicePlayback(session)
                player = self.playback.player
                player.set_volume(self.cfg.get("volume", 50))
                player.set_crossfade(self.cfg.get("crossfade_seconds", 0))
                player.on_error = lambda track, err: self.control("failed", track)
                self.state = "connected"
                self._log("Connected. Choose an audio file to start playback.")
                self._status(session)
                while not self._closed.is_set():
                    frame = session.poll()
                    if self._closed.is_set():
                        break
                    if frame:
                        name, data = frame
                        if name in ("left", "kicked", "joined", "logout"):
                            raise RuntimeError("The bot left or changed rooms.")
                        if name == "text_message":
                            self._message(session, data)
                        if name == "loggedout":
                            self._multipart.discard(data["user_id"])
                            self._replies.pop(data["user_id"], None)
                        if name == "error":
                            self._log("Server rejected a request. Error " + str(data.get("number", "?")))
                    try:
                        action, value = self._commands.get_nowait()
                    except Empty:
                        pass
                    else:
                        self._act(session, action, value)
                    if self.current:
                        self.playback.pump()
                        if self.playback.drained():
                            self._act(session, "stop", None)
        except (OSError, TransportError, ValueError, RuntimeError, KeyError) as exc:
            if not self._closed.is_set():
                self.last_error = str(exc) if isinstance(exc, (RuntimeError, TransportError)) else "Connection or playback failed."
                self.state = "error"
                self._log(self.last_error)
        finally:
            if self.playback:
                self.playback.player.stop()
            self.current = None
            if self._closed.is_set():
                self.state = "stopped"
            self.manager._on_runtime_stopped(self)

    def _connect(self, session):
        port = int(self.cfg["port"])
        session.connect(self.cfg["host"], port, encrypted=False)
        if self._closed.is_set():
            return
        session.open_voice(int(self.cfg.get("udp_port") or port))
        if self._closed.is_set():
            return
        command = session.do_login(self.cfg.get("nickname") or "Media Box",
                                   self.cfg.get("username", ""), self.cfg.get("password", ""),
                                   "ColliderTalk Media Box")
        joining = False
        deadline = time.monotonic() + 15
        while not self._closed.is_set():
            if time.monotonic() > deadline:
                raise RuntimeError("Bot login or channel join timed out.")
            frame = session.poll()
            if not frame:
                continue
            name, data = frame
            if name == "error":
                raise RuntimeError("Channel join refused." if joining else "Bot account login refused.")
            if name == "end" and int(data["id"]) == command:
                if joining:
                    return
                command = session.join_channel_by_path(self.cfg.get("autojoin") or "/",
                                                       self.cfg.get("chan_password") or "")
                if not command:
                    raise RuntimeError("Bot channel not found.")
                joining = True

    def _status(self, session):
        text = self.manager.default_status()
        if self.current:
            text = "Paused" if self.playback.player.is_paused() else "Playing audio"
        session.change_status(0, text)

    def _message(self, session, msg):
        uid = msg["from_user_id"]
        if uid == session.user_id or msg["msg_type"] not in (1, 2):
            return
        if msg["more"]:
            self._multipart.add(uid)
            return
        if uid in self._multipart:
            self._multipart.discard(uid)
            return
        user = session.get_user(uid)
        if not user or user.get("channel_id") != session.channel_id:
            return
        if msg["msg_type"] == 1 and msg["to_user_id"] != session.user_id:
            return
        if msg["msg_type"] == 2 and msg["channel_id"] != session.channel_id:
            return
        cmd = msg["message"].strip().lower()
        if cmd not in ("h", "help", "pause", "resume", "stop", "status"):
            return
        now = time.monotonic()
        if now - self._replies.get(uid, -10) < 0.4:
            return
        self._replies[uid] = now
        if cmd in ("h", "help"):
            reply = "Status reports playback. Named bot admins can pause, resume or stop. File selection is local."
        elif cmd == "status":
            reply = "Idle" if not self.current else "Paused" if self.playback.player.is_paused() else "Playing"
        elif user.get("username") not in self._admins:
            reply = "This command requires a named bot admin account."
        else:
            reply = self._act(session, cmd, None)
        session.send_user_message(reply, uid)

    def _act(self, session, action, value):
        player = self.playback.player
        if action == "play":
            path = Path(value)
            if not path.is_absolute() or path.drive.startswith("\\") or not path.is_file():
                self._log("Choose an existing local audio file.")
                return
            self.current = {"url": str(path)}
            player.play(self.current)
            reply = "Playing audio."
        elif action == "volume":
            player.set_volume(value)
            if player.volume() == 0:
                self.playback.silence()
            return
        elif action == "status":
            self._status(session)
            return
        elif action in ("stop", "failed"):
            if action == "failed" and value is not self.current:
                return
            player.stop()
            self.current = None
            reply = "Audio stopped." if action == "stop" else "Could not play this file."
        elif action == "pause" and player.pause():
            reply = "Audio paused."
        elif action == "resume" and player.resume():
            reply = "Audio resumed."
        else:
            reply = "No playback change."
        self._status(session)
        self._log(reply)
        return reply
