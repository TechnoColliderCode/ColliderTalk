"""Qt-facing adapter for the independent client. One owner for each network session."""
import base64
from collections import deque
import hashlib
from io import BytesIO
from pathlib import Path
from queue import Empty, SimpleQueue
import sys
import threading
import time

from PySide6.QtCore import QTimer

from independent_audio import Audio, sound_devices
from bearware_login import WebLoginError
from independent_media import Media
from marker_auth import PREFIX as MARKER_PREFIX
from independent_session import IndependentSession, TransportError, SERVER_FIELDS
from command_errors import describe
from backend.platforms.runtime import native_library_path
from backend.teamtalk_values import SUBSCRIBE_ALL, SUBSCRIBE_VOICE, SUBSCRIBE_MEDIAFILE

DEFAULT_OPUS = "[3,48000,1,2048,10,1,0,32000,1,0,1920,1]"


def library_path():
    return native_library_path("collider_transport", Path(__file__).resolve().parents[1],
                               getattr(sys, "_MEIPASS", None))


class IndependentClient:
    """Queue socket work and deliver plain records on the Qt thread."""

    def __init__(self, window, handle):
        self.window = window
        self.handle = handle
        self.commands = SimpleQueue()
        self.events = SimpleQueue()
        self.outgoing = deque(maxlen=4)
        self.incoming = deque(maxlen=64)
        self.closed = threading.Event()
        self.connected = self.logged_in = False
        self.my_user_id = self.my_channel_id = 0
        self._users = {}
        self._subscription_token = 0
        self._pending_subscriptions = {}
        self._channels = {}
        self._files = []
        self._talking = {}
        self._avatars = {}
        self._session_avatar_keys = set()
        self._last_avatar = 0.0
        self._account = {}
        self._server = {}
        self._cmd_complete = True
        self._query_id = 0
        self._query_failed = False
        self._user_accounts, self._bans, self._server_stats = [], [], {}
        self._ban_scope = None
        self._udp = False
        self._voice_error = ""
        self._thread = None
        self.audio = Audio(self._transmit, self.notice, self._mute)
        self.follow_channel_agc = False
        self.media = Media(self)
        self.timer = QTimer(self.audio)
        self.timer.setInterval(10)
        self.timer.timeout.connect(self._deliver)
        self.timer.start()

    def notice(self, message):
        self.events.put(("transport_notice", {"message": message}))

    def _transmit(self, samples):
        if self.my_channel_id and self.audio.enabled and not self.audio.deaf:
            self.outgoing.append((self.my_channel_id, samples))

    def _enqueue(self, method, *args, **kwargs):
        if self.closed.is_set():
            return False
        self.commands.put((method, args, kwargs))
        return True

    def start_connect(self, host, tcp_port, udp_port, encrypted=False):
        if self._thread or self.closed.is_set():
            return False
        self._thread = threading.Thread(target=self._run, name="Independent TeamTalk",
                                        args=(host, int(tcp_port), int(udp_port), encrypted), daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self.closed.set()
        self.media.reset()
        self.timer.stop()
        self.audio.mic(False)
        self.audio.joined(False)
        self.outgoing.clear()
        self.incoming.clear()
        self._pending_subscriptions.clear()
        if self._session_avatar_keys:
            from backend import profile
            for key in self._session_avatar_keys:
                profile.remove_session_avatar(key)
            self._session_avatar_keys.clear()
        self.connected = self.logged_in = False

    def _run(self, host, port, udp, encrypted):
        connected = False
        try:
            with IndependentSession(library_path()) as session:
                try:
                    session.connect(host, port, encrypted=encrypted)
                except TransportError as exc:
                    # The first socket is already closed and no login has been sent.
                    # Never retry certificate failures, invalid greetings or authentication.
                    if str(exc) != "server greeting timed out" or self.closed.is_set():
                        raise
                    self.notice("The server did not send its greeting. Retrying the connection once.")
                    session.connect(host, port, encrypted=encrypted)
                if self.closed.is_set():
                    return
                voice = False
                reason = ""
                try:
                    session.open_voice(udp)
                    voice = True
                except TransportError as exc:
                    reason = f"Voice UDP connection failed on port {udp}. {exc}."
                if self.closed.is_set():
                    return
                connected = True
                self.events.put(("connect_success", {"voice": voice, "reason": reason, "user_id": session.user_id}))
                self._loop(session, voice)
        except (TransportError, OSError, KeyError, ValueError, TypeError) as exc:
            if not self.closed.is_set():
                if connected:
                    self.events.put(("connection_lost", {}))
                elif encrypted and "TLS" in str(exc):
                    self.events.put(("connect_crypt_error", {}))
                else:
                    failure = {}
                    if str(exc) == "server greeting timed out":
                        failure["message"] = "The server accepted the connection but did not send a TeamTalk greeting."
                    self.events.put(("connect_failed", failure))

    def _loop(self, session, voice):
        login = None
        accepted = False
        ready = False
        active = False
        queries = {}
        block = None
        confirmations = {}
        user_requests = {}
        subscription_requests = {}
        known_accounts = set()
        actions = {
            "newaccount": "User account created", "delaccount": "User account removed",
            "join": "Channel joined", "makechannel": "Channel created", "updatechannel": "Channel updated",
            "removechannel": "Channel removed", "moveuser": "User moved",
            "op": "Channel operator status updated",
            "kick": "User kicked", "ban": "User banned", "unban": "Ban removed",
            "updateserver": "Server settings updated", "saveconfig": "Server configuration saved",
        }
        while not self.closed.is_set():
            for _ in range(16):
                try:
                    method, args, kwargs = self.commands.get_nowait()
                except Empty:
                    break
                try:
                    if method == "participant":
                        uid, connection_id, channel_id, method, args = args
                        current = session.get_user(uid)
                        if (not current or current.get("connection_id") != connection_id
                                or (channel_id is not None and current["channel_id"] != channel_id)):
                            self.notice("Participant or channel changed. The action was not sent.")
                            continue
                    if method == "query":
                        token, command = args
                        result = session.command(command, **kwargs)
                        queries[result] = dict(token=token, command=command, rows=[], ok=False, page=kwargs)
                        continue
                    if method == "subscription":
                        token, uid, connection_id, bits, enabled = args
                        current = session.get_user(uid)
                        if not current or current.get("connection_id") != connection_id:
                            self.events.put(("subscription_result", (token, False)))
                            self.notice("Participant changed. Subscription change was not sent.")
                            continue
                        result = session.command("subscribe" if enabled else "unsubscribe", userid=uid, sublocal=bits)
                        subscription_requests[result] = token
                        continue
                    result = getattr(session, method)(*args, **kwargs)
                    if method in ("join_channel", "join_channel_by_path", "leave_channel",
                                  "change_nickname", "delete_file") and result:
                        user_requests[result] = {
                            "join_channel": "Channel join failed",
                            "join_channel_by_path": "Channel join failed",
                            "leave_channel": "Could not leave channel",
                            "change_nickname": "Could not change nickname",
                            "delete_file": "File deletion failed",
                        }[method]
                    if method == "command" and args[0] in actions:
                        # Keep only displayable details, never the original command or password.
                        label = kwargs.get("username") or kwargs.get("name") or ""
                        description = actions[args[0]]
                        if args[0] == "newaccount" and kwargs.get("username") in known_accounts:
                            description = "User account updated"
                        confirmations[result] = (description, label, args[0])
                    if method in ("send_file", "recv_file"):
                        self.events.put(("transfer_progress", dict(command_id=result, transferred=0,
                                         size=0, inbound=method == "recv_file")))
                    if method == "cancel_transfer" and result:
                        self.events.put(("transfer_cancelled", dict(command_id=args[0])))
                    if method in ("do_login", "web_login"):
                        login = result
                    elif method == "join_channel_by_path" and not result:
                        self.notice("Channel path was not found.")
                except WebLoginError as exc:
                    self.events.put(("login_failed", {"message": str(exc)}))
                    return
                except (OSError, TransportError, KeyError, ValueError) as exc:
                    if method == "subscription":
                        self.events.put(("subscription_result", (args[0], False)))
                    if method == "web_login":
                        self.events.put(("login_failed", {"message": "Could not complete BearWare.dk login."}))
                        return
                    if method == "query":
                        self.events.put(("query_done", dict(token=token, ok=False)))
                    if method in ("send_file", "recv_file"):
                        self.events.put(("transfer_failed", dict(
                            inbound=method == "recv_file",
                            reason=str(exc) if isinstance(exc, TransportError) else "The selected file could not be transferred.")))
                        continue
                    self.notice(str(exc) if isinstance(exc, TransportError) else "Command failed.")
            if active:
                try:
                    if self.outgoing:
                        channel, pcm = self.outgoing.popleft()
                        if channel == session.channel_id:
                            session.send_voice(pcm)
                    self.media.flush(session)
                    for _ in range(64):
                        packet = session.receive_packet()
                        if not packet:
                            break
                        sender = session.get_user(packet["user_id"])
                        if sender:
                            packet["from_connection_id"] = sender.get("connection_id")
                        self.incoming.append((session.channel_id, time.monotonic(), packet))
                except TransportError as exc:
                    active = voice = False
                    self.events.put(("voice_unavailable", str(exc)))
            frame = session.poll()
            if not frame:
                continue
            event, data = frame
            if event == "begin":
                block = int(data["id"])
            elif event == "end":
                query = queries.pop(int(data["id"]), None)
                if query is not None:
                    page = query["page"]
                    if (query["ok"] and "count" in page and query["token"] == self._query_id
                            and len(query["rows"]) == page["index"] + page["count"]):
                        # Do not publish partial lists. Bound work if a server ignores the offset.
                        query["ok"] = False
                        page["index"] = len(query["rows"])
                        if page["index"] < 100000:
                            try:
                                next_id = session.command(query["command"], **page)
                            except TransportError:
                                self.notice("Could not retrieve the next page.")
                            else:
                                queries[next_id] = query
                                block = None
                                continue
                    if query["command"] == "listaccounts" and query["ok"]:
                        known_accounts = {row["username"] for row in query["rows"]}
                    self.events.put(("query_done", query))
                block = None
            elif block in queries:
                query = queries[block]
                if event in ("ok", "error"):
                    query["ok"] = event == "ok"
                elif event in ("useraccount", "userbanned", "stats"):
                    query["rows"].append(data)
            if event in ("ok", "error", "end"):
                completed_id = data.get("command_id", int(data.get("id", -1)))
                subscription = subscription_requests.pop(completed_id, None)
                if subscription is not None:
                    self.events.put(("subscription_result", (subscription, event == "ok")))
                    if event == "end":
                        self.notice("The server did not confirm the subscription change.")
                action = confirmations.pop(completed_id, None)
                request_title = user_requests.pop(completed_id, None)
                if action and event == "ok":
                    text, label, command = action
                    section = {"newaccount": "accounts", "delaccount": "accounts",
                               "updateserver": "properties", "ban": "bans", "unban": "bans"}.get(command)
                    self.events.put(("admin_confirmed", dict(message=f"{text} {label}".strip(), refresh=section)))
            if event == "accepted":
                accepted = True
            if event == "error":
                if login is not None:
                    self.events.put(("login_failed", {"number": data.get("number"),
                                                     "server_message": data.get("message", "")}))
                    return
                reason = describe(data.get("number"), data.get("message"))
                if action or request_title or block in queries:
                    self.events.put(("server_command_error", dict(
                        title=request_title or "Server command failed", reason=reason,
                        command_id=data.get("command_id"))))
                else:
                    self.notice(reason)
                continue
            if event == "end" and login is not None and int(data.get("id", -1)) == login:
                if not accepted:
                    self.events.put(("login_failed", {}))
                    return
                ready = True
                login = None
                self.events.put(("snapshot", (session.server_users(), session.channels(),
                                               dict(session.account), dict(session.server))))
                self.events.put(("login_success", {"user_id": session.user_id}))
            if not ready:
                continue
            if event in ("joined", "left", "kicked", "addchannel", "updatechannel", "removechannel"):
                rooms = session.channels()
                samples = next((c.get("voice_samples", 0) for c in rooms
                                if c["channel_id"] == session.channel_id and c.get("media_ready", True)), 0) if voice else 0
                active = bool(samples)
                if event in ("joined", "left", "kicked"):
                    self.events.put(("membership", (session.channel_id, samples, session.channel_files())))
                else:
                    self.events.put(("channels", rooms))
            elif event in ("adduser", "loggedin", "updateuser"):

                user = session.get_user(int(data.get("userid", 0)))
                if user:
                    self.events.put((event, user))
            elif event in ("loggedout", "removeuser", "addfile", "removefile", "file_complete"):
                self.events.put((event, data))
            elif event == "text_message":
                if data["msg_type"] == 4 and data["message"].startswith(MARKER_PREFIX):
                    self.events.put(("pointer_auth", data))
                elif data["message"].lstrip().startswith("CTPFP|"):
                    if data["msg_type"] == 4:
                        self.events.put(("avatar_chunk", data))
                elif data["msg_type"] in (1, 2, 3):
                    self.events.put(("text_message", {"message": data}))
            elif event in ("transfer_failed", "transfer_cancelled", "transfer_progress"):
                self.events.put((event, data))
            elif event == "serverupdate":
                self.events.put(("properties", dict(session.server)))

    def _deliver(self):
        for _ in range(100):
            if self.closed.is_set():
                return
            try:
                name, payload = self.events.get_nowait()
            except Empty:
                break
            self._dispatch(name, payload)
        if self.closed.is_set():
            return
        now = time.monotonic()
        self.media.expire(now)
        if self.media.desktop.session:
            self.media.desktop.tick(now)
        while self.incoming:
            cid, received, packet = self.incoming.popleft()
            uid = packet["user_id"]
            if cid == self.my_channel_id and packet.get("kind") == 13 and not uid:
                self.media.desktop.receive(packet)
                continue
            if (not self.audio.active or cid != self.my_channel_id or now - received > 0.25
                    or self._users.get(uid, {}).get("channel_id") != cid):
                continue
            if packet.get("from_connection_id") and packet["from_connection_id"] != self._users[uid].get("connection_id"):
                continue
            mask = self.subscription_mask(uid)
            if "kind" in packet or packet.get("media"):
                if not self.window:
                    continue
                if packet.get("kind") in (19, 21):
                    if mask & (128 if packet["kind"] == 19 else 64):
                        self.media.desktop.receive(packet)
                    continue
                if packet.get("kind") in (11, 15):
                    if mask & 64:
                        self.media.desktop.receive(packet)
                    continue
                if not mask & (32 if packet.get("kind") == 5 else 256):
                    continue
                if "kind" in packet:
                    self.media.receive(packet, now)
                elif not self.audio.deaf:
                    self.audio.mixer.push(dict(packet, user_id=-uid))
                continue
            if not mask & SUBSCRIBE_VOICE:
                continue
            if not self.audio.deaf:
                self.audio.mixer.push(packet)
            new = uid not in self._talking
            self._talking[uid] = received
            if new:
                self.handle(dict(_name="user_state_change", user=self.get_user(uid)))
        for uid, then in list(self._talking.items()):
            if now - then > 0.35:
                del self._talking[uid]
                self.handle(dict(_name="user_state_change", user=self.get_user(uid) or {}))

    def _dispatch(self, name, data):
        if name in ("text_message", "pointer_auth", "avatar_chunk"):
            message = data["message"] if name == "text_message" else data
            if (message.get("from_connection_id") and message["from_connection_id"] !=
                    self._users.get(message["from_user_id"], {}).get("connection_id")):
                return
        if name == "connect_success":
            self.my_user_id, self._udp = data["user_id"], data["voice"]
            self._voice_error = data["reason"]
            self.connected = True
        elif name == "snapshot":
            users, channels, self._account, self._server = data
            self._users = {u["user_id"]: u for u in users}
            self._channels = {c["channel_id"]: c for c in channels}
            return
        elif name == "subscription_result":
            token, ok = data
            request = self._pending_subscriptions.pop(token, None)
            if request is not None:
                uid, bits, enabled = request
                if ok and uid in self._users:
                    user = self._users[uid]
                    actual = user.get("local_subscriptions", SUBSCRIBE_ALL)
                    user["local_subscriptions"] = actual | bits if enabled else actual & ~bits
                if uid in self._users:
                    self.handle(dict(_name="user_update", user=self.get_user(uid)))
                    if ok:
                        self.handle(dict(_name="subscription_confirmed", user=self.get_user(uid), bits=bits, enabled=enabled))
            return
        elif name == "pointer_auth":
            self.media.desktop.custom(data)
            return
        elif name == "avatar_chunk":
            self._receive_avatar(data)
            return
        elif name == "query_done":
            if data["token"] != self._query_id:
                return
            self._cmd_complete = True
            self._query_failed = not data["ok"]
            if data["ok"]:
                rows = data["rows"]
                if data["command"] == "listaccounts":
                    self._user_accounts = rows
                elif data["command"] == "listbans":
                    self._bans = rows
                elif rows:
                    self._server_stats = rows[0]
            return
        elif name == "media_end":
            token, failed = data
            if self.media.player is token:
                self.media.stop_file()
                self.notice("Unable to stream that file." if failed else "Media stream finished.")
            return
        elif name == "properties":
            self._server = data
            return
        elif name == "login_success":
            self.logged_in = True
        elif name == "channels":
            previous = self.channel_details(self.my_channel_id)
            self._channels = {c["channel_id"]: c for c in data}
            details = self.channel_details(self.my_channel_id)
            flags = details.get("channel_type", 0)
            if self.media.camera and not self.media.allowed(8192, 2):
                self.media.stop_camera()
            if self.media.player and not (self.media.allowed(65536, 12) or self.media.allowed(131072, 12)):
                self.media.stop_file()
            if flags & 32 and self.audio.recording:
                self.window.server_page.control_bar.force_stop_recording()
                self.stop_recording()
            if self.my_channel_id and any(previous.get(k) != details.get(k) for k in ("audiocodec", "media_ready")):
                ready = self._udp and details.get("media_ready", True)
                self._reset_audio(details.get("voice_samples", 0) if ready else 0)
            elif self.audio.enabled and (reason := self._mic_blocker()):
                self._mute()
                self.notice(reason)
            self._sync_channel_gain()
            name, data = "channel_update", {}
        elif name == "membership":
            if self.audio.recording:
                self.window.server_page.control_bar.force_stop_recording()
                self.stop_recording()
            self.my_channel_id, samples, self._files = data
            self._reset_audio(samples)
            if self.my_user_id in self._users:
                self._users[self.my_user_id]["channel_id"] = self.my_channel_id
            name, data = "my_channel_joined", {"channel_id": self.my_channel_id}
        elif name == "voice_unavailable":
            self._udp = False
            self._voice_error = f"Voice transport stopped. {data}. Reconnect to retry."
            self._reset_audio(0)
            return
        elif name in ("loggedin", "adduser", "updateuser", "loggedout", "removeuser"):
            uid = data["user_id"]
            departed = name == "loggedout" or (name == "removeuser" and data.get("visible") is False)
            if name in ("loggedout", "removeuser"):
                self.media.forget(uid)
                mix = self.audio.mixer
                mix.frames.pop(-uid, None)
                mix.sequence.pop(-uid, None)
                if departed:
                    mix.muted.discard(-uid)
                    mix.levels.pop(-uid, None)
                    mix.stereo.pop(-uid, None)
            if departed:
                for token, (target, _, _) in list(self._pending_subscriptions.items()):
                    if target == uid:
                        self._pending_subscriptions.pop(token)
                self._users.pop(uid, None)
                self._avatars.pop(uid, None)
                self._talking.pop(uid, None)
                mix = self.audio.mixer
                mix.muted.discard(uid)
                for state in (mix.frames, mix.sequence, mix.levels, mix.stereo):
                    state.pop(uid, None)
            elif name == "removeuser":
                self.audio.mixer.frames.pop(uid, None)
                self.audio.mixer.sequence.pop(uid, None)
                self._talking.pop(uid, None)
                if uid in self._users:
                    self._users[uid]["channel_id"] = 0
            else:
                self._users[uid] = data
            data = {"user": data, "channel_id": data.get("channel_id", 0)}
            name = {"loggedin": "user_logged_in", "loggedout": "user_logged_out",
                    "adduser": "user_joined", "removeuser": "user_left", "updateuser": "user_update"}[name]
        elif name in ("addfile", "removefile"):
            if "file_id" not in data or data["channel_id"] != self.my_channel_id:
                return
            self._files = [f for f in self._files if f["file_id"] != data["file_id"]]
            if name == "addfile":
                self._files.append(data)
            name, data = ("file_new" if name == "addfile" else "file_remove"), {"file": data}
        elif name in ("transfer_progress", "transfer_failed", "transfer_cancelled", "file_complete"):
            self.window.server_page.chat_panel.update_transfer(name, data)
            if name == "transfer_failed":
                title = ("Download failed" if data.get("inbound") is True else
                         "Upload failed" if data.get("inbound") is False else "File transfer failed")
                reason = data.get("reason") or "Check the destination and server limits and try again."
                remote = data.get("remote_name")
                if remote:
                    reason = f"{remote}\n\n{reason}"
                self.handle(dict(_name="server_command_error", title=title,
                                 reason=reason, command_id=data.get("command_id")))
            elif name == "transfer_cancelled":
                self.notice("File transfer cancelled.")
            if name != "file_complete":
                return
            name, data = "file_transfer", {"transfer": data}
        self.handle(dict(_name=name, **data))

    def do_login(self, nickname, username, password, clientname="ColliderTalk"):
        return self._enqueue("do_login", nickname, username or "", password or "", clientname)

    def web_login(self, nickname, account):
        return self._enqueue("web_login", nickname, account, self.closed)

    def my_channel(self):
        return self.my_channel_id

    def channel_path(self, channel_id):
        return IndependentSession.channel_path(self, channel_id)

    getChannelPath = channel_path

    def channels(self):
        counts = {}
        for user in self._users.values():
            cid = user.get("channel_id")
            counts[cid] = counts.get(cid, 0) + 1
        return [dict(c, user_count=counts.get(cid, 0)) for cid, c in self._channels.items()]

    def get_user(self, user_id):
        user = self._users.get(user_id)
        if user is None:
            return None
        mix = self.audio.mixer
        left, right = mix.stereo.get(user_id, (True, True))
        media_left, media_right = mix.stereo.get(-user_id, (True, True))
        return dict(user, is_camera_on=user_id in self.media.frames,
                    volume_media=int(mix.levels.get(-user_id, 1.0)*1000),
                    stereo_media_left=media_left, stereo_media_right=media_right, is_talking=user_id in self._talking,
                    is_muted=user_id in mix.muted, is_media_muted=-user_id in mix.muted,
                    volume_voice=int(mix.levels.get(user_id, 1.0)*1000),
                    stereo_voice_left=left, stereo_voice_right=right)

    user = get_user

    def server_users(self):
        return [self.get_user(uid) for uid in self._users]

    def channel_users(self, channel_id):
        return [u for u in self.server_users() if u["channel_id"] == channel_id]

    def channel_files(self, channel_id=0):
        return [dict(f) for f in self._files if f["channel_id"] == (channel_id or self.my_channel_id)]

    def get_server_properties(self):
        return dict(self._server)

    def my_account_info(self):
        return dict(self._account)

    def channel_details(self, channel_id):
        return dict(self._channels.get(channel_id, {}))

    def _command(self, key, **fields):
        uid = fields.get("destuserid") if key == "message" and fields.get("type") in (1, 4) else None
        if uid:
            return self._participant_request(uid, "command", key, **fields)
        return self._enqueue("command", key, **fields)

    def _participant_request(self, uid, method, *args, channel_id=None, **kwargs):
        user = self._users.get(uid)
        if not user or not user.get("connection_id"):
            return False
        if channel_id is not None and user["channel_id"] != channel_id:
            return False
        return self._enqueue("participant", uid, user["connection_id"], channel_id, method, args, **kwargs)

    def subscription_mask(self, user_id, requested=False):
        user = self._users.get(user_id)
        if user is None:
            return 0
        mask = user.get("local_subscriptions", SUBSCRIBE_ALL)
        for uid, bits, enabled in self._pending_subscriptions.values():
            if uid != user_id:
                continue
            if not enabled:
                mask &= ~bits
            elif requested:
                mask |= bits
        return mask & SUBSCRIBE_ALL

    def _change_subscription(self, user_id, subscriptions, enabled):
        bits = int(subscriptions) & SUBSCRIBE_ALL
        if user_id not in self._users or not bits:
            return False
        self._subscription_token += 1
        token = self._subscription_token
        if not self._enqueue("subscription", token, user_id, self._users[user_id].get("connection_id"), bits, enabled):
            return False
        self._pending_subscriptions[token] = (user_id, bits, enabled)
        if not enabled:
            mix = self.audio.mixer
            for stream, key in ((SUBSCRIBE_VOICE, user_id), (SUBSCRIBE_MEDIAFILE, -user_id)):
                if bits & stream:
                    mix.frames.pop(key, None)
                    mix.sequence.pop(key, None)
        return True

    def subscribe_user(self, user_id, subscriptions):
        return self._change_subscription(user_id, subscriptions, True)

    def unsubscribe_user(self, user_id, subscriptions):
        return self._change_subscription(user_id, subscriptions, False)

    def _mute(self):
        self.set_mic_enabled(False)
        self.window.settings_store.set("mic_enabled", False)
        self.window.server_page.control_bar.set_mic_state(False)

    def _reset_audio(self, samples):
        self.media.reset()
        self._mute()
        self._sync_channel_gain()
        self.incoming.clear()
        self._talking.clear()
        self.audio.joined(bool(samples), samples)
        if self.my_channel_id and not samples:
            self.notice(self._voice_blocker())

    def _voice_blocker(self):
        if not self.my_channel_id:
            return "No voice channel joined yet. Select a channel and press Enter."
        if self._voice_error:
            return self._voice_error
        room = self.channel_details(self.my_channel_id)
        if not room.get("media_ready", True):
            return "Waiting for the encrypted channel key. Voice remains disabled."
        codec = room.get("audiocodec")
        if not codec:
            return "Waiting for the server to send this channel's audio settings."
        if not self.audio.active:
            fields = codec.strip("[]").split(",")
            if fields[0] == "0":
                return "Voice is disabled in this channel."
            if fields[0] in ("1", "2"):
                return "Unsupported Speex settings. Check the bandwidth, quality and packet duration (maximum 120 ms)."
            if len(fields) == 12 and fields[0] == "3":
                return (f"Unsupported Opus settings. {fields[1]} Hz, {fields[2]} channels, "
                        f"{fields[7]} bits per second, {fields[10]} samples per frame, "
                        f"{fields[11]} frames per packet. Use 10, 20, 40 or 60 ms frames and a supported packet duration up to 120 ms.")
            return "Unsupported channel audio settings. Choose a supported Opus or Speex channel."
        return ""

    def _mic_blocker(self):
        if self.audio.deaf:
            return "Deafen is on. Turn it off to enable the microphone."
        reason = self._voice_blocker()
        if reason:
            return reason
        if (self._account.get("user_type") != 2 and "user_rights" in self._account
                and not self._account["user_rights"] & 0x1000):
            return "Your server account does not have permission to transmit voice."
        room = self.channel_details(self.my_channel_id)
        flags = room.get("channel_type", 0)
        if self.audio.activation and flags & 16:
            return "Voice activation is disabled in this channel. Turn it off in Sound settings."
        if flags & 4:
            if self.my_user_id not in room.get("voiceusers", ()) and 4095 not in room.get("voiceusers", ()):
                return "This classroom requires permission to speak. Ask the channel operator."
        elif self.my_user_id in room.get("voiceusers", ()):
            return "The channel operator has disabled your voice transmission."
        return ""

    def set_mic_enabled(self, enabled):
        if enabled and (reason := self._mic_blocker()):
            self.notice(reason)
            return False
        if enabled:
            from backend.platforms.media_permissions import allowed
            if not allowed("microphone", self.notice):
                return False
        if not enabled:
            self.outgoing.clear()
        if enabled and self.audio.activation and self.channel_details(self.my_channel_id).get("channel_type", 0) & 16:
            self.notice("Voice activation is disabled in this channel.")
            return False
        return self.audio.mic(enabled)

    def set_output_muted(self, mute):
        self.audio.deaf = bool(mute)
        if mute:
            self.audio.mixer.frames.clear()
            self.set_mic_enabled(False)
        return True

    def set_user_volume(self, user_id, volume_float, stream="voice"):
        if user_id <= 0 or user_id not in self._users:
            return False
        if stream == "media":
            user_id = -user_id
        elif stream != "voice":
            return False
        self.audio.mixer.levels[user_id] = min(32.0, max(0.0, float(volume_float)))
        return True

    def set_user_stereo(self, user_id, stream="voice", mute_left=False, mute_right=False):
        if user_id <= 0 or user_id not in self._users:
            return False
        if stream == "media":
            user_id = -user_id
        elif stream != "voice":
            return False
        self.audio.mixer.stereo[user_id] = (not mute_left, not mute_right)
        return True

    def set_user_muted(self, user_id, muted, stream="voice"):
        if user_id <= 0 or user_id not in self._users:
            return False
        if stream == "media":
            user_id = -user_id
        elif stream != "voice":
            return False
        mix = self.audio.mixer
        if bool(muted) == (user_id in mix.muted):
            return True
        # Drop queued samples and restart sequence tracking for only this
        # user's selected stream. The next packet can play immediately.
        mix.frames.pop(user_id, None)
        mix.sequence.pop(user_id, None)
        if muted:
            mix.muted.add(user_id)
        else:
            mix.muted.discard(user_id)
        return True

    def set_voice_effect(self, effect_name, echo_reverb=None):
        self.audio.changer.set_effect(effect_name, echo_reverb)
        return True

    def set_voice_echo_reverb(self, cfg):
        self.audio.changer.set_echo_reverb(cfg)

    def set_voice_activation(self, enabled, level_float=0.05):
        if enabled and self.channel_details(self.my_channel_id).get("channel_type", 0) & 16:
            self.notice("Voice activation is disabled in this channel.")
            return False
        self.audio.activation = bool(enabled)
        self.audio.threshold = float(level_float)

    def _sync_channel_gain(self):
        target = 10000
        if self.my_channel_id and self.follow_channel_agc and self.audio.processing[1]:
            enabled, level = self.channel_details(self.my_channel_id).get("audiocfg", (0, 0))
            if enabled and type(level) is int and 1 <= level <= 32000:
                target = level
        if self.audio.agc_target != target:
            if self.audio.enabled:
                self._mute()
                self.notice("Channel gain changed. Microphone muted. Unmute to use the new level.")
            self.audio.agc_target = target

    def apply_audio_settings(self, settings):
        self.audio.set_processing(settings)
        self.follow_channel_agc = bool(settings.get("follow_channel_agc", self.follow_channel_agc))
        self._sync_channel_gain()
        self.audio.gain = float(settings.get("input_gain", 1.0))
        self.audio.mixer.volume = max(0, min(100, float(settings.get("output_volume", 100)))) / 100

    def get_sound_devices(self):
        return sound_devices()

    def init_duplex(self, input_device_id, output_device_id):
        store = self.window.settings_store
        self.apply_audio_settings(store)
        return self.audio.configure(store.get("input_device", input_device_id),
                                    store.get("output_device", output_device_id))

    def start_desktop_audio_share(self, volume, mode, target_pid=None, exclude_screen_reader=True):
        return self.media.start_audio(volume, mode, target_pid, exclude_screen_reader)

    def stop_desktop_audio_share(self):
        self.media.stop_audio()

    def is_desktop_audio_sharing(self):
        return self.media.desktop_audio is not None or self.media.pending_desktop_audio is not None

    def set_desktop_audio_volume(self, volume):
        if self.media.desktop_audio is not None:
            self.media.desktop_audio.set_volume(volume)
        elif self.media.pending_desktop_audio is not None:
            channel, options = self.media.pending_desktop_audio
            self.media.pending_desktop_audio = (channel, (volume, *options[1:]))

    def start_desktop_share(self):
        return self.media.desktop.start()

    def stop_desktop_share(self):
        self.media.desktop.stop()

    def is_desktop_sharing(self):
        return bool(self.media.desktop.session)

    def desktop_sessions(self):
        return {uid: dict(width=v.surface.width, height=v.surface.height, seq=v.seq)
                for uid, v in self.media.desktop.views.items() if v.surface and v.seq}

    def drop_desktop_session(self, uid):
        self.media.desktop.views.pop(uid, None)

    def prune_desktop_sessions(self):
        for uid, view in list(self.media.desktop.views.items()):
            if time.monotonic() - view.updated > 8:
                self.drop_desktop_session(uid)

    def take_desktop_frame(self, uid):
        view = self.media.desktop.views.get(uid)
        if view and view.surface:
            return view.presentation()

    def get_video_capture_devices(self):
        return self.media.devices()

    def start_camera(self, device):
        return self.camera_permission() and self.media.start_camera(device)

    def camera_permission(self):
        from backend.platforms.media_permissions import allowed
        if not self.media.allowed(8192, 2):
            self.notice("Camera sharing is not available in this channel or for this account.")
            return False
        return allowed("camera", self.notice)

    def stop_camera(self):
        self.media.stop_camera()

    def acquire_user_video_frame(self, uid):
        return self.media.frames.get(uid, (0, None))[1]

    def start_media_stream(self, path):
        return self.media.start_file(path)

    def stop_media_stream(self):
        return self.media.stop_file()

    def current_media_stream(self):
        return self.media.path if self.media.player else None

    def start_recording(self, path):
        details = self.channel_details(self.my_channel_id)
        if "channel_type" not in details or details["channel_type"] & 0x20:
            self.notice("Recording is unavailable for this channel.")
            return False
        return self.audio.start_recording(path)

    def stop_recording(self):
        return self.audio.stop_recording()

    def join_channel(self, channel_id, password=""):
        return self._enqueue("join_channel", channel_id, password)

    def join_channel_by_path(self, path, password=""):
        return self._enqueue("join_channel_by_path", path, password)

    def leave_channel(self):
        return self._enqueue("leave_channel")

    def change_nickname(self, nickname):
        return self._enqueue("change_nickname", nickname)

    def change_status(self, mode, message=""):
        return self._enqueue("change_status", mode, message)

    def send_user_message(self, content, to_user_id):
        if (self._account.get("user_type") != 2 and "user_rights" in self._account
                and not self._account["user_rights"] & 0x400000):
            self.notice("Your server account cannot send private messages.")
            return False
        return self._participant_request(to_user_id, "send_user_message", content, to_user_id)

    def send_channel_message(self, content, channel_id=0):
        return self._enqueue("send_channel_message", content, channel_id)

    def send_broadcast_message(self, content):
        return self._enqueue("send_broadcast_message", content)

    def cancel_transfer(self, command_id):
        return self._enqueue("cancel_transfer", command_id)

    def send_file(self, local_path, channel_id=0):
        return self._enqueue("send_file", local_path, channel_id)

    def recv_file(self, file_id, local_path, channel_id=0):
        return self._enqueue("recv_file", file_id, local_path, channel_id)

    def delete_file(self, file_id, channel_id=0):
        return self._enqueue("delete_file", file_id, channel_id)

    def create_channel(self, name, parent_id=0, topic="", password="", max_users=0, permanent=False, audiocodec=None):
        import json
        if not parent_id:
            parent_id = next((cid for cid, room in self._channels.items() if not room["parent_id"]), 0)
            if not parent_id:
                raise ValueError("Waiting for the server's root channel.")
        if any(c["parent_id"] == parent_id and c["name"].casefold() == name.casefold()
               for c in self._channels.values()):
            raise ValueError("A channel with this name already exists here.")
        # Temporary-only accounts must create and enter the room in a single request.
        command = "makechannel" if permanent else "join"
        return self._command(command, name=name, parentid=parent_id, topic=topic,
                             password=password, maxusers=max_users or 100, type=int(permanent),
                             audiocodec=json.loads(DEFAULT_OPUS) if audiocodec is None else audiocodec)

    def update_channel(self, channel_id, fields):
        details = self._channels[channel_id]
        params = {k: fields[k] for k in ("name", "topic", "password") if k in fields}
        if "max_users" in fields:
            params["maxusers"] = fields["max_users"]
        for key in ("oppassword", "diskquota", "voicetot", "mediafiletot", "switchdelay", "userdata", "audiocodec", "audiocfg"):
            if key in fields:
                params[key] = fields[key]
        if "mode_mask" in fields:
            mask = fields["mode_mask"] & 0x7e
            params["type"] = (details["channel_type"] & ~mask) | (fields["modes"] & mask)
        if "permanent" in fields:
            params["type"] = (params.get("type", details["channel_type"]) & ~1) | int(fields["permanent"])
        return self._command("updatechannel", chanid=channel_id, **params)

    def doRemoveChannel(self, channel_id):
        return self._command("removechannel", chanid=channel_id)

    def set_channel_operator(self, channel_id, user_id, enabled, password=""):
        user = self.get_user(user_id)
        if not channel_id or not user or user["channel_id"] != channel_id:
            raise ValueError("The participant is no longer in that channel.")
        params = dict(chanid=channel_id, userid=user_id, opstatus=int(enabled))
        if password:
            params["oppassword"] = password
        return self._participant_request(user_id, "command", "op", channel_id=channel_id, **params)

    def is_channel_operator(self, channel_id):
        return self.my_user_id in self.channel_details(channel_id).get("operators", ())

    _streams = {1: "voiceusers", 2: "videousers", 12: "mediafileusers", 16: "desktopusers",
                64: "chanmsgusers"}

    def is_user_transmit_allowed(self, channel_id, user_id, stream_type):
        details = self._channels[channel_id]
        listed = user_id in details.get(self._streams[stream_type], ())
        return listed == bool(details["channel_type"] & 4)

    def set_user_transmit_allowed(self, channel_id, user_id, stream_type, allow):
        field = self._streams[stream_type]
        details = self._channels[channel_id]
        users = set(details.get(field, ()))
        if bool(allow) == bool(details["channel_type"] & 4):
            users.add(user_id)
        else:
            users.discard(user_id)
        return self._participant_request(user_id, "command", "updatechannel", channel_id=channel_id,
                                         chanid=channel_id, **{field: sorted(users)})

    def kick_user(self, user_id, channel_id=0):
        cid = channel_id or self.my_channel_id
        return bool(cid) and self._participant_request(user_id, "command", "kick", channel_id=cid, userid=user_id, chanid=cid)

    def kick_user_from_server(self, user_id):
        return self._participant_request(user_id, "command", "kick", userid=user_id)

    def move_user(self, user_id, channel_id):
        return self._participant_request(user_id, "command", "moveuser", userid=user_id, chanid=channel_id)

    def ban_user(self, user_id, channel_id=0):
        cid = channel_id or self.my_channel_id
        return bool(cid) and self._participant_request(user_id, "command", "ban", channel_id=cid, userid=user_id, chanid=cid)

    def ban_user_from_server(self, user_id):
        return self._participant_request(user_id, "command", "ban", userid=user_id)

    def add_ban(self, *, username="", ip_address="", channel_id=0):
        from ipaddress import ip_address as parse_ip
        username, ip_address = username.strip(), ip_address.strip()
        if not (username or ip_address):
            raise ValueError("Enter a username or an IP address.")
        params = {}
        if ip_address:
            params["ipaddr"] = str(parse_ip(ip_address))
        if username:
            params["username"] = username
        if channel_id:
            path = self.channel_path(channel_id)
            if not path:
                raise ValueError("The channel is no longer available.")
            params["channel"] = path
        kind = (1 if channel_id else 0) | (2 if ip_address else 0) | (4 if username else 0)
        return self._command("ban", type=kind, **params)

    def unban_banned_entry(self, ban):
        return self._command("unban", ipaddr=ban["ip_address"], username=ban["username"],
                             type=ban["ban_types"], channel=ban["channel_path"])

    def doUnBanUser(self, ip, channel_id=0):
        matches = [b for b in self._bans if b["ip_address"] == ip and not b["channel_path"]]
        if channel_id or len(matches) != 1:
            raise ValueError("Select a unique server ban.")
        return self.unban_banned_entry(matches[0])

    def _query(self, command, **kwargs):
        self._query_id += 1
        self._cmd_complete = self._query_failed = False
        return self._enqueue("query", self._query_id, command, **kwargs)

    def begin_list_bans(self, channel_id=0):
        self._ban_scope = channel_id
        self._bans = []
        return self._query("listbans", index=0, count=1000, chanid=channel_id)

    def begin_list_user_accounts(self):
        self._user_accounts = []
        return self._query("listaccounts", index=0, count=1000)

    def begin_query_server_stats(self):
        self._server_stats = {}
        return self._query("querystats")

    def create_user_account(self, username, password, user_type, user_rights=0, **options):
        if options.keys() - {"note", "initchan", "userdata", "audiocodeclimit", "cmdflood", "opchannels"}:
            raise ValueError("Unknown account option.")
        return self._command("newaccount", username=username, password=password,
                             usertype=user_type, userrights=user_rights, **options)

    def delete_user_account(self, username):
        return self._command("delaccount", username=username)

    def doSaveConfig(self):
        return self._command("saveconfig")

    def update_server(self, props):
        fields = {}
        for key, value in props.items():
            if key == "szMOTD":
                key = "szMOTDRaw"
            fields[SERVER_FIELDS[key]] = value if key.startswith("sz") else int(value)
        if not fields:
            raise ValueError("No server settings changed.")
        return self._command("updateserver", **fields)

    def _avatar_peer(self, uid):
        name = self._users.get(uid, {}).get("client_name", "").lower()
        return uid != self.my_user_id and name.startswith("collidertalk") and "monitor" not in name

    def send_profile_picture(self, force=False):
        if not self.window.settings_store.get("share_profile_picture", False):
            return False
        if not force and time.monotonic() - self._last_avatar < 5:
            return False
        targets = [uid for uid, u in self._users.items() if self.my_channel_id
                   and u.get("channel_id") == self.my_channel_id and self._avatar_peer(uid)]
        if not targets:
            return False
        from backend import profile
        data = profile.get_wire_bytes()
        if not data or len(data) > 57000:
            return False
        self._last_avatar = time.monotonic()
        # The short identifier groups chunks. It does not authenticate a peer.
        digest = hashlib.md5(data, usedforsecurity=False).hexdigest()[:8]
        encoded = base64.b64encode(data).decode("ascii")
        chunks = [encoded[i:i+380] for i in range(0, len(encoded), 380)]
        for uid in targets:
            for index, chunk in enumerate(chunks, 1):
                self._command("message", type=4, destuserid=uid,
                              content=f"CTPFP|{digest}|{index}/{len(chunks)}|{chunk}")
        return True

    def _receive_avatar(self, message):
        uid = message["from_user_id"]
        if not self._avatar_peer(uid) or message["to_user_id"] != self.my_user_id:
            return
        user = self._users[uid]
        name = user.get("username") or user.get("nickname")
        if not name:
            return
        try:
            _, digest, seq, chunk = message["message"].split("|", 3)
            index, total = map(int, seq.split("/"))
            if len(digest) != 8 or not 1 <= index <= total <= 200 or len(chunk) > 380:
                return
            if index == 1:
                self._avatars[uid] = (digest, total, {})
            current, count, parts = self._avatars.get(uid, (None, 0, {}))
            if current != digest or count != total:
                return
            parts[index] = chunk
            if len(parts) != count:
                return
            self._avatars.pop(uid)
            data = base64.b64decode("".join(parts[i] for i in range(1, count+1)), validate=True)
            from PIL import Image
            with Image.open(BytesIO(data), formats=["JPEG"]) as image:
                if image.size != (192, 192):
                    return
            from backend import profile
            key = profile.participant_avatar_key(user)
            if key and profile.save_avatar(key, data):
                self._session_avatar_keys.add(key)
                self.handle(dict(_name="avatar_updated", user_id=uid, username=name))
        except (ValueError, OSError):
            return
