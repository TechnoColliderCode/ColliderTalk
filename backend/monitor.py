"""Built-in TTCom-style monitor for ColliderTalk.

A monitor is a silent, background TeamTalk client that stays logged in to a
saved server and reports what happens there: logins, logouts, channel moves,
private/channel/broadcast messages and connection changes.

The monitor transport is ported from ColliderCom: a pure-Python TeamTalk
text-protocol client (monitor_client.py) runs each monitor on its own TCP
connection, independent from the main ColliderTalk SDK connection.
Notifications appear in the app and, when MG Notify is turned on in
Settings > Monitor, are also pushed to the user's phone (mg_notify.py).

Monitors stay online when the user joins the same server in the main app.
"""

import queue
import secrets
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from monitor_client import TTClient
from bearware_login import is_web_login
try:
    from backend import ttcom_dm_store
except Exception:
    import ttcom_dm_store
from monitor_store import MonitorEntry, MonitorStore
try:
    from backend import mg_notify
except Exception:
    import mg_notify


STATE_STOPPED = "stopped"
STATE_PAUSED = "paused"
STATE_CONNECTING = "connecting"
STATE_ONLINE = "online"
STATE_RETRYING = "retrying"
STATE_LOGIN_FAILED = "login_failed"

# Reconnect pacing: quick at first, then calm down. A refused login waits
# much longer so a one-login server is not hammered.
_BACKOFF_MIN = 2.0
_BACKOFF_MAX = 60.0
_LOGIN_RETRY_SECONDS = 300.0

# How many events are kept in memory per monitor for the detail view.
_LOG_LIMIT = 200


class MonitorWorker:
    """Owns one background TeamTalk text-protocol client for a monitor."""

    def __init__(self, entry):
        self.entry = entry
        self.client = None
        self.state = STATE_STOPPED
        self.state_reason = ""
        self._running = False
        self._paused = False
        self._next_attempt = 0.0
        self._backoff = _BACKOFF_MIN
        self._was_online = False
        self._my_user_id = 0
        self._events = queue.Queue()
        self._connect_thread = None
        self._connect_generation = 0

    # -- lifecycle -----------------------------------------------------
    def start(self):
        if self._running:
            return
        if is_web_login(self.entry.username):
            self.state = STATE_LOGIN_FAILED
            self.state_reason = "Use the Servers page for interactive BearWare.dk sign-in."
            return
        self._running = True
        self._paused = False
        self.state = STATE_RETRYING
        self.state_reason = ""
        self._next_attempt = 0.0
        self._backoff = _BACKOFF_MIN

    def stop(self):
        self._running = False
        self._paused = False
        self.state = STATE_STOPPED
        self.state_reason = ""
        self._teardown_client()
        self._was_online = False
        self._my_user_id = 0
        self._drain_discard()

    def pause(self, reason=""):
        """Step aside quietly while the user is on this server."""
        if not self._running:
            return
        self._paused = True
        self.state = STATE_PAUSED
        self.state_reason = reason
        self._teardown_client()
        self._my_user_id = 0
        self._drain_discard()

    def resume(self):
        if not self._running:
            return
        self._paused = False
        self.state = STATE_RETRYING
        self.state_reason = ""
        self._next_attempt = time.time() + 1.0

    def update_entry(self, entry):
        was_online = self.state == STATE_ONLINE
        self.entry = entry
        self._teardown_client()
        self._was_online = False
        self._my_user_id = 0
        self._drain_discard()
        if self._running and not self._paused:
            self.state = STATE_RETRYING
            self._next_attempt = time.time() + 1.0
        return was_online

    @property
    def running(self):
        return self._running and not self._paused

    @property
    def online(self):
        return self.state == STATE_ONLINE

    def matches_server(self, host, tcp_port):
        try:
            return (self.entry.host.lower() == str(host).lower()
                    and int(self.entry.tcp_port) == int(tcp_port))
        except Exception:
            return False

    # -- main tick, called from the service timer -----------------------
    def tick(self, now):
        if not self._running or self._paused:
            return
        if self.client is not None:
            return
        if now < self._next_attempt:
            return
        self._spawn_client()

    def _server_config(self):
        entry = self.entry
        return {
            "name": entry.name or entry.host,
            "host": entry.host,
            "port": entry.tcp_port,
            "username": entry.username,
            "password": entry.password,
            "nickname": (entry.nickname or entry.name or "Monitor").strip(),
            "encrypted": 1 if entry.encrypted else 0,
            "channel": entry.channel or "",
            "chanpassword": getattr(entry, "chanpassword", "") or "",
            "statusmode": int(getattr(entry, "statusmode", 0) or 0),
            "statusmsg": getattr(entry, "statusmsg", "") or "",
        }

    def _spawn_client(self):
        self._teardown_client()
        if is_web_login(self.entry.username):
            self._running = False
            self.state = STATE_LOGIN_FAILED
            self.state_reason = "Use the Servers page for interactive BearWare.dk sign-in."
            return
        try:
            self._connect_generation += 1
            generation = self._connect_generation
            cfg = self._server_config()
            client_holder = {}

            def on_event(event, data, gen=generation):
                # Only pass on events from this exact connection attempt.
                self._events.put((event, data or {}, gen))

            client = TTClient(cfg, event_callback=on_event)
            client_holder["client"] = client
            self.client = client
            self.state = STATE_CONNECTING
            self.state_reason = ""
            thread = threading.Thread(
                target=self._connect_worker,
                args=(client, cfg, generation),
                daemon=True,
                name=f"ColliderTalkMonitor-{self.entry.id[:6]}",
            )
            self._connect_thread = thread
            thread.start()
        except Exception as exc:
            self.client = None
            self.state = STATE_RETRYING
            self.state_reason = str(exc)
            self._schedule_retry()

    def _connect_worker(self, client, cfg, generation):
        try:
            client.connect()
            if client.state == client.STATE_CONNECTED:
                client.login()
        except Exception as exc:
            self._events.put(("_connect_error_", {"name": cfg.get("name", ""),
                                                   "error": str(exc)}, generation))

    def _teardown_client(self):
        client, self.client = self.client, None
        if client is None:
            return
        try:
            client.disconnect()
        except Exception:
            pass

    def _drain_discard(self):
        try:
            while True:
                self._events.get_nowait()
        except queue.Empty:
            pass

    def _schedule_retry(self):
        self.state = STATE_RETRYING
        self._next_attempt = time.time() + self._backoff
        self._backoff = min(self._backoff * 2.0, _BACKOFF_MAX)

    def _reset_backoff(self):
        self._backoff = _BACKOFF_MIN

    # -- events ----------------------------------------------------------
    def drain_events(self):
        events = []
        while True:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                break
        return events

    def _is_self(self, payload):
        uid = str(payload.get("userid", payload.get("sender_id", "")) or "")
        if uid and self._my_user_id:
            return uid == str(self._my_user_id)
        if uid and self.client is not None and self.client.userid is not None:
            return uid == str(self.client.userid)
        nickname = str(payload.get("nickname", "") or "").strip()
        own_nick = (self.entry.nickname or self.entry.name or "").strip()
        return bool(nickname and own_nick and nickname == own_nick
                    and not self._was_online)

    def _mark_online(self, payload, out):
        if self.state == STATE_ONLINE:
            return
        entry = self.entry
        self.state = STATE_ONLINE
        self.state_reason = ""
        self._reset_backoff()
        uid = payload.get("userid")
        if uid is not None and str(uid).strip() != "":
            try:
                self._my_user_id = int(uid)
            except Exception:
                pass
        elif self.client is not None and self.client.userid is not None:
            try:
                self._my_user_id = int(self.client.userid)
            except Exception:
                pass
        if self.client is not None:
            try:
                self.client._try_auto_join()
            except Exception:
                pass
        restored = self._was_online
        self._was_online = True
        if restored:
            out.append(self._note(
                "connection_restored",
                f"{entry.name}: back online at {entry.host}",
                sound="login"))

    def _channel_name(self, chanid):
        try:
            if self.client is not None:
                ch = self.client.channels.get(str(chanid), {})
                name = str(ch.get("channel", "") or "").strip()
                if name:
                    return name
        except Exception:
            pass
        try:
            if str(chanid).strip():
                return f"#{chanid}"
        except Exception:
            pass
        return "a channel"

    def online_users(self):
        """Return users currently seen by this online monitor (excluding itself)."""
        client = self.client
        if not client or not self.online:
            return []
        result = []
        try:
            users = list(client.users.items())
        except Exception:
            users = []
        try:
            channels = dict(client.channels)
        except Exception:
            channels = {}
        for uid, info in users:
            uid_s = str(uid or "").strip()
            if not uid_s or self._is_self({"userid": uid_s}):
                continue
            if not isinstance(info, dict):
                continue
            username = str(info.get("username") or "").strip()
            nickname = str(info.get("nickname") or "").strip()
            display = nickname or username or f"User {uid_s}"
            if not username:
                username = display
            chanid = str(info.get("chanid") or "")
            channel = ""
            if chanid in channels and isinstance(channels[chanid], dict):
                channel = str(channels[chanid].get("channel") or "")
            result.append({
                "user_id": uid_s,
                "connection_id": info.get("connection_id"),
                "username": username,
                "nickname": nickname or username,
                "display_name": display,
                "channel": channel,
            })
        result.sort(key=lambda u: (u["display_name"].lower(), u["username"].lower()))
        return result

    def handle_events(self, events):
        """Translate drained client events into monitor notification dicts."""
        out = []
        entry = self.entry
        active = self.client
        active_gen = self._connect_generation
        for item in events:
            if len(item) == 3:
                name, payload, gen = item
            else:
                name, payload = item
                gen = active_gen
            if gen != active_gen:
                continue
            if name in ("_connecting_", "_rawline_", "_debug_", "welcome",
                        "stats", "serverupdate", "addfile", "removefile",
                        "addchannel", "updatechannel", "removechannel",
                        "updateuser", "joined", "left", "ok", "accepted"):
                if name == "accepted":
                    self._mark_online(payload, out)
                continue
            if name == "_connected_":
                self.state = STATE_CONNECTING
                self.state_reason = ""
                continue
            if name in ("_connect_error_",):
                self._teardown_client()
                self.state = STATE_RETRYING
                self.state_reason = str(payload.get("error", "") or "connection failed")
                self._schedule_retry()
                out.append(self._note(
                    "connection_lost",
                    f"{entry.name}: could not connect to {entry.host}",
                    sound="connection_lost"))
                continue
            if name in ("_error_", "error"):
                message = str(payload.get("error", payload.get("message", "")) or "")
                self._teardown_client()
                self._was_online = False
                self._my_user_id = 0
                self.state = STATE_LOGIN_FAILED
                self.state_reason = "login refused"
                self._next_attempt = time.time() + _LOGIN_RETRY_SECONDS
                self._backoff = _BACKOFF_MAX
                out.append(self._note(
                    "connection_lost",
                    f"{entry.name}: the server refused the monitor login"
                    + (f" ({message})" if message else ""),
                    sound="connection_lost"))
                continue
            if name == "_disconnected_":
                if self.client is None:
                    continue
                if self.state == STATE_LOGIN_FAILED:
                    self._teardown_client()
                    continue
                was_online = self._was_online
                self._teardown_client()
                self._was_online = False
                self._my_user_id = 0
                self._schedule_retry()
                if was_online:
                    out.append(self._note(
                        "connection_lost",
                        f"{entry.name}: connection to {entry.host} was lost",
                        sound="connection_lost"))
                continue
            if name == "loggedin":
                if self._is_self(payload):
                    self._mark_online(payload, out)
                    continue
                nickname = str(payload.get("nickname") or payload.get("username")
                               or "Someone")
                out.append(self._note(
                    "user_login",
                    f"{nickname} logged in to {entry.name}"))
                continue
            if name == "loggedout":
                if self._is_self(payload):
                    continue
                nickname = str(payload.get("nickname") or payload.get("username")
                               or "Someone")
                out.append(self._note(
                    "user_logout",
                    f"{nickname} logged out of {entry.name}"))
                continue
            if name == "adduser":
                if self._is_self(payload):
                    continue
                nickname = str(payload.get("nickname") or "Someone")
                chan = self._channel_name(payload.get("chanid", ""))
                out.append(self._note(
                    "user_join_channel",
                    f"{nickname} joined {chan} on {entry.name}"))
                continue
            if name == "removeuser":
                if self._is_self(payload):
                    continue
                nickname = str(payload.get("nickname") or "Someone")
                out.append(self._note(
                    "user_leave_channel",
                    f"{nickname} left a channel on {entry.name}"))
                continue
            if name == "messagedeliver":
                note = self._text_message_note(payload)
                if note:
                    out.append(note)
                continue
            if name == "kicked":
                nickname = str(payload.get("nickname") or
                               payload.get("nickname", "") or "Someone")
                out.append(self._note(
                    "kicked",
                    f"{nickname} was kicked from {entry.name}",
                    sound="connection_lost"))
                continue
        return out

    def _text_message_note(self, message):
        entry = self.entry
        text = str(message.get("content", message.get("message", "")) or "").strip()
        if not text:
            return None
        sender_id = message.get("sender_id", message.get("srcuserid", ""))
        if self._is_self({"userid": sender_id}):
            return None
        sender = str(message.get("sender_nickname") or message.get("sender") or self._sender_name(sender_id, ""))
        try:
            msg_type = int(message.get("type", message.get("msg_type", 0)) or 0)
        except Exception:
            msg_type = 0
        if msg_type == 1:  # MSGTYPE_USER - private message
            kind, sound = "private_message", "private_message"
            line = f"{sender} -> you: {text}"
        elif msg_type == 3:  # MSGTYPE_BROADCAST
            kind, sound = "broadcast", "channel_message"
            line = f"{sender} (broadcast): {text}"
        elif msg_type == 2:  # MSGTYPE_CHANNEL
            kind, sound = "channel_message", "channel_message"
            line = f"{sender}: {text}"
        else:
            return None
        # A direct mention outranks the plain message kind.
        if self._is_mentioned(text):
            kind = "mention"
        note = self._note(kind, line, sound=sound)
        if msg_type == 1:
            try:
                sender_id = message.get("sender_id", message.get("srcuserid", ""))
                username = str(message.get("sender_username") or "").strip()
                nickname = str(message.get("sender_nickname") or "").strip() or sender
                if not username:
                    username = nickname
                note["dm"] = {
                    "monitor_id": entry.id,
                    "monitor_name": entry.name,
                    "user_id": str(sender_id or ""),
                    "connection_id": message.get("sender_connection_id") or secrets.token_hex(16),
                    "username": username,
                    "name": nickname,
                    "display_name": nickname,
                    "message": text,
                    "is_me": False,
                }
            except Exception:
                pass
        return note

    def _sender_name(self, user_id, fallback=""):
        """Best-effort nickname for a user id, from the live user list."""
        try:
            if self.client is not None:
                user = self.client.users.get(str(user_id))
                if user:
                    nickname = str(user.get("nickname") or "").strip()
                    if nickname:
                        return nickname
        except Exception:
            pass
        return fallback or "Someone"

    def _is_mentioned(self, text):
        needles = [n for n in (
            (self.entry.nickname or "").strip(),
            (self.entry.name or "").strip(),
        ) if n]
        lowered = text.lower()
        return any(n.lower() in lowered for n in needles)

    def _note(self, kind, text, sound=None):
        entry = self.entry
        return {
            "monitor_id": entry.id,
            "monitor_name": entry.name,
            "host": entry.host,
            "event": kind,
            "text": text,
            "sound": sound or kind,
            "notify": entry.event_enabled(kind),
            "time": time.strftime("%H:%M:%S"),
        }

    def status_text(self):
        names = {
            STATE_STOPPED: "Not running",
            STATE_PAUSED: "Paused (you are connected)",
            STATE_CONNECTING: "Connecting...",
            STATE_ONLINE: "Online",
            STATE_RETRYING: "Waiting to retry...",
            STATE_LOGIN_FAILED: "Login refused - retrying in 5 minutes",
        }
        base = names.get(self.state, self.state)
        if self.state == STATE_RETRYING and self.state_reason:
            return f"{base} ({self.state_reason})"
        return base


class MonitorService(QObject):
    """Runs every saved monitor and turns their events into notifications."""

    notification = Signal(dict)   # a toast-worthy event
    log_event = Signal(dict)      # any event, for the monitor's event log
    status_changed = Signal(str)  # monitor_id
    users_changed = Signal(str)    # monitor_id
    dm_changed = Signal(dict)      # dm payload

    def __init__(self, monitor_store, settings_store, parent=None):
        super().__init__(parent)
        self.monitor_store = monitor_store
        self.settings_store = settings_store
        self._workers = {}   # monitor_id -> MonitorWorker
        self._logs = {}      # monitor_id -> [event dicts]
        self._timer = QTimer(self)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._tick)

    # -- lifecycle -----------------------------------------------------
    def start_service(self):
        if not self._timer.isActive():
            self._timer.start()
        self.sync()

    def stop_service(self):
        self._timer.stop()
        self.stop_all()

    def _should_run(self, entry):
        return bool(entry.enabled or getattr(entry, "auto_login", False))

    def sync(self):
        """Add/remove/update workers so they match the saved monitor list."""
        saved = {m.id: m for m in self.monitor_store.monitors}
        for monitor_id in list(self._workers):
            if monitor_id not in saved:
                self._workers.pop(monitor_id).stop()
                self._logs.pop(monitor_id, None)
                self.status_changed.emit(monitor_id)
        for monitor_id, entry in saved.items():
            worker = self._workers.get(monitor_id)
            should_run = self._should_run(entry)
            if worker is None:
                worker = MonitorWorker(entry)
                self._workers[monitor_id] = worker
                if should_run:
                    worker.start()
                    self.status_changed.emit(monitor_id)
            else:
                worker.entry = entry
                if should_run and not worker.running:
                    worker.start()
                    self.status_changed.emit(monitor_id)
                elif not should_run and worker.running:
                    worker.stop()
                    self.status_changed.emit(monitor_id)
        if not self._timer.isActive():
            self._timer.start()

    def stop_all(self):
        for worker in self._workers.values():
            worker.stop()
        self._workers.clear()
        self._logs.clear()

    # -- per-monitor control --------------------------------------------
    def start_monitor(self, monitor_id):
        entry = self.monitor_store.by_id(monitor_id)
        if not entry:
            return
        entry.enabled = True
        self.monitor_store.update(entry)
        worker = self._workers.get(monitor_id)
        if worker is None:
            worker = MonitorWorker(entry)
            self._workers[monitor_id] = worker
        else:
            worker.entry = entry
        worker.start()
        self.status_changed.emit(monitor_id)

    def stop_monitor(self, monitor_id):
        entry = self.monitor_store.by_id(monitor_id)
        if entry:
            entry.enabled = False
            # Stop Monitoring also turns off Auto-Login on Start, so the
            # monitor stays stopped until the user starts it again.
            entry.auto_login = False
            self.monitor_store.update(entry)
        worker = self._workers.get(monitor_id)
        if worker:
            worker.stop()
        self.status_changed.emit(monitor_id)

    def update_monitor(self, entry):
        """Apply an edited entry to a running worker without dropping it."""
        worker = self._workers.get(entry.id)
        if worker:
            worker.update_entry(entry)
            if self._should_run(entry):
                worker.start()
        self.status_changed.emit(entry.id)

    def remove_monitor(self, monitor_id):
        worker = self._workers.pop(monitor_id, None)
        if worker:
            worker.stop()
        self._logs.pop(monitor_id, None)
        self.status_changed.emit(monitor_id)

    # -- stepping aside while the user is connected ----------------------
    def pause_for_server(self, host, tcp_port):
        for worker in self._workers.values():
            if worker.running and worker.matches_server(host, tcp_port):
                worker.pause("you are connected to this server")
                self.status_changed.emit(worker.entry.id)

    def resume_for_server(self, host, tcp_port):
        for worker in self._workers.values():
            if worker.state == STATE_PAUSED and worker.matches_server(host, tcp_port):
                worker.resume()
                self.status_changed.emit(worker.entry.id)

    def has_online_monitor(self):
        for worker in self._workers.values():
            if worker.online:
                return True
        return False

    def online_users(self):
        result = []
        for monitor_id, worker in self._workers.items():
            if not worker.online:
                continue
            entry = worker.entry
            for user in worker.online_users():
                item = dict(user)
                item.update({
                    "monitor_id": entry.id,
                    "monitor_name": entry.name,
                    "host": entry.host,
                    "tcp_port": entry.tcp_port,
                })
                result.append(item)
        result.sort(key=lambda u: (u["display_name"].lower(), u["monitor_name"].lower()))
        return result

    def send_ttcom_dm(self, monitor_id, user_id, username, display_name, message, connection_id=None):
        text = str(message or "").strip()
        if not text:
            return False
        worker = self._workers.get(monitor_id)
        if not worker or not worker.online or worker.client is None:
            return False
        try:
            current = worker.client.users.get(str(user_id), {})
            if not connection_id or current.get("connection_id") != connection_id:
                return False
            if not worker.client.send_private_message(str(user_id), text, connection_id):
                return False
        except Exception:
            return False
        entry = worker.entry
        msg = ttcom_dm_store.append_message(
            monitor_id, username, display_name or username, text, is_me=True,
            connection_id=connection_id, user_id=user_id, display_name=display_name)
        payload = {
            "monitor_id": monitor_id,
            "monitor_name": getattr(entry, "name", ""),
            "user_id": str(user_id or ""),
            "connection_id": connection_id,
            "username": username,
            "name": display_name or username,
            "display_name": display_name or username,
            "message": text,
            "is_me": True,
            "timestamp": msg.get("timestamp"),
        }
        try:
            self.dm_changed.emit(payload)
        except Exception:
            pass
        return True

    def resume_all_paused(self):
        for worker in self._workers.values():
            if worker.state == STATE_PAUSED:
                worker.resume()
                self.status_changed.emit(worker.entry.id)

    # -- queries -----------------------------------------------------------
    def status_of(self, monitor_id):
        worker = self._workers.get(monitor_id)
        if worker is None:
            return "stopped"
        return worker.state

    def status_text_of(self, monitor_id):
        worker = self._workers.get(monitor_id)
        return worker.status_text() if worker else "Not running"

    def recent_log(self, monitor_id):
        return list(self._logs.get(monitor_id, []))

    def is_online(self, monitor_id):
        worker = self._workers.get(monitor_id)
        return bool(worker and worker.online)

    # -- timer tick --------------------------------------------------------
    def _tick(self):
        now = time.time()
        for monitor_id, worker in list(self._workers.items()):
            try:
                worker.tick(now)
            except Exception:
                continue
            try:
                events = worker.drain_events()
            except Exception:
                continue
            if not events:
                continue
            user_events = {"loggedin", "loggedout", "adduser", "removeuser",
                           "updateuser", "accepted", "_connected_",
                           "_disconnected_", "_error_", "_connect_error_"}
            changed_users = any(isinstance(ev, (tuple, list)) and ev and ev[0] in user_events
                                for ev in events)
            try:
                notes = worker.handle_events(events)
            except Exception:
                notes = []
            for note in notes:
                dm = note.get("dm")
                if dm:
                    try:
                        if dm.get("connection_id"):
                            saved = ttcom_dm_store.append_message(
                                dm.get("monitor_id"), dm.get("username"),
                                dm.get("name") or dm.get("username"),
                                dm.get("message", ""), is_me=False,
                                connection_id=dm["connection_id"], user_id=dm.get("user_id"), display_name=dm.get("display_name"))
                            dm["timestamp"] = saved.get("timestamp")
                        self.dm_changed.emit(dm)
                    except Exception:
                        pass
                self._append_log(monitor_id, note)
                if note.get("notify"):
                    self._push_to_phone(note)
                    if note.get("dm"):
                        # Incoming monitor DMs use the dedicated in-app switch.
                        try:
                            dm_on = bool(self.settings_store.get("monitor_dm_notifications", False))
                        except Exception:
                            dm_on = False
                        if dm_on:
                            self.notification.emit(note)
                    elif self._notifications_on():
                        self.notification.emit(note)
            if worker.state in (STATE_ONLINE, STATE_CONNECTING, STATE_RETRYING,
                                STATE_LOGIN_FAILED):
                self.status_changed.emit(monitor_id)
            if changed_users:
                self.users_changed.emit(monitor_id)

    def _append_log(self, monitor_id, note):
        log = self._logs.setdefault(monitor_id, [])
        log.append(note)
        if len(log) > _LOG_LIMIT:
            del log[:len(log) - _LOG_LIMIT]
        self.log_event.emit(note)

    def _push_to_phone(self, note):
        """Forward a monitor event to MG Notify when the user turned it on."""
        try:
            if not bool(self.settings_store.get("mg_notify_enabled", False)):
                return
            key = str(self.settings_store.get("mg_notify_key", "") or "").strip()
            if not key:
                return
            server = str(self.settings_store.get("mg_notify_server", "") or "").strip() or None
        except Exception:
            return
        title = note.get("monitor_name") or "ColliderTalk"
        mg_notify.send_async(
            key, title, note.get("text", ""),
            priority=mg_notify.priority_for_event(note.get("event", "")),
            server=server)

    def _notifications_on(self):
        try:
            return bool(self.settings_store.get("monitor_notifications", True))
        except Exception:
            return True


def create_monitor_from_server(server_entry, name=""):
    return MonitorEntry.from_server(server_entry, name=name)
