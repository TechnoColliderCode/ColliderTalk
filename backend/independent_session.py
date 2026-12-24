"""Experimental TeamTalk text and PCM session. Run blocking operations on a worker thread.

The preview supplies credentials at login. This module never reads saved profiles.
"""

import ctypes
import json
import secrets
import time
from pathlib import Path
from threading import Lock
if __package__:
    from .command_errors import describe
else:
    from command_errors import describe


SERVER_FIELDS = {
    "szServerName": "servername", "szMOTDRaw": "motdraw", "nMaxUsers": "maxusers",
    "nMaxLoginAttempts": "maxloginattempts", "nMaxLoginsPerIPAddress": "maxiplogins",
    "nLoginDelayMSec": "logindelay", "nUserTimeout": "usertimeout",
    "nMaxVoiceTxPerSecond": "voicetxlimit", "nMaxVideoCaptureTxPerSecond": "videotxlimit",
    "nMaxMediaFileTxPerSecond": "mediafiletxlimit", "nMaxDesktopTxPerSecond": "desktoptxlimit",
    "nMaxTotalTxPerSecond": "totaltxlimit", "bAutoSave": "autosave", "uServerLogEvents": "logevents",
}
SERVER_INFO = dict(SERVER_FIELDS, szMOTD="motd", szServerVersion="version",
                   nTcpPort="tcpport", nUdpPort="udpport")


ABI_VERSION = 1


class TransportError(Exception):
    pass


class IndependentSession:
    """Own one connection. Poll regularly to process events and send keepalives."""

    def __init__(self, library):
        self._lock = Lock()
        dll = self._dll = ctypes.CDLL(str(Path(library).resolve(strict=True)))
        try:
            version = dll.ct_abi_version
            version.argtypes = []
            version.restype = ctypes.c_uint32
            if version() != ABI_VERSION:
                raise TransportError("The native transport ABI is incompatible. Rebuild matching libraries.")
        except AttributeError:
            raise TransportError("The native transport predates this ABI. Rebuild matching libraries.") from None
        ptr = ctypes.c_void_p
        dll.ct_new.argtypes = []
        dll.ct_new.restype = ptr
        dll.ct_request.argtypes = [ptr, ctypes.c_char_p]
        dll.ct_request.restype = ptr
        for release in (dll.ct_free, dll.ct_close):
            release.argtypes = [ptr]
            release.restype = None
        self._handle = dll.ct_new()
        self._web_access = ""
        self.account = {}
        self.server = {}
        self._users = {}
        self._channels = {}
        self._room_passwords = {}
        self._files = {}
        self._pending = {}
        self._block_id = None
        self._transfer = None
        self.user_id = self.channel_id = 0
        self._command_id = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        with self._lock:
            if self._handle:
                self._dll.ct_close(self._handle)
                self._handle = None
                self._web_access = ""
                self._pending.clear()
                self._room_passwords.clear()
                self._users.clear()
                self._files.clear()
                self._channels.clear()
                self.channel_id = self.user_id = 0

    def _request(self, **params):
        with self._lock:
            if not self._handle:
                raise TransportError("session closed")
            result = self._dll.ct_request(self._handle, json.dumps(params).encode())
            if not result:
                raise TransportError("missing native response")
            try:
                response = json.loads(ctypes.string_at(result))
            finally:
                self._dll.ct_free(result)
        if "error" in response:
            raise TransportError(response["error"])
        return response["result"]

    def connect(self, host, port, *, encrypted, ca_pem=None):
        """An explicit local CA is scoped to this session and its file sockets."""
        options = {}
        if ca_pem is not None:
            if not encrypted:
                raise TransportError("A private CA requires TLS")
            options["ca_pem"] = ca_pem
        self._web_access = ""
        hello = self._request(op="connect", host=host, port=port, tls=encrypted, **options)
        self._web_access = hello["fields"].pop("accesstoken", "")
        self.user_id = int(hello["fields"]["userid"])
        return hello["fields"]

    def open_voice(self, udp_port):
        """Open UDP. TLS sessions require a server-issued key for media."""
        self._request(op="open_voice", port=udp_port)

    def send_voice(self, samples):
        """Send one channel-sized block of 48 kHz mono PCM16."""
        self._request(op="send_voice", pcm=samples)

    def send_media_audio(self, samples):
        self._request(op="send_voice", pcm=samples, media=True)

    def send_media(self, kind, timestamp, body):
        self._request(op="send_media", kind=kind, timestamp=timestamp, body=list(body))

    def desktop_input_packet(self, recipient, session, sequence, events=()):
        """Encode directed records or their acknowledgement. Never apply OS input."""
        import struct
        if not 1 <= session <= 255 or not 0 <= sequence <= 255 or len(events) > 64:
            raise ValueError("Invalid desktop input packet")
        data = bytes((session, sequence)) + b"".join(struct.pack("<HHII", *e) for e in events)
        self._request(op="send_media", kind=19 if events else 21, recipient=recipient,
                      timestamp=int(time.monotonic()*1000) & 0xffffffff,
                      body=list(struct.pack("<H", 4096 | len(data)) + data))

    def receive_packet(self):
        return self._request(op="receive_voice")

    def receive_voice(self):
        packet = self.receive_packet()
        return None if packet and ("kind" in packet or packet.get("media")) else packet

    def command(self, name, /, **fields):
        self._command_id += 1
        self._request(op="send", command=name, fields=dict(fields, id=self._command_id))
        return self._command_id

    def do_login(self, nickname, username, password, clientname="ColliderTalk"):
        return self.command("login", username=username, password=password, nickname=nickname,
                            clientname=clientname, version=100, protocol="5.14")

    def web_login(self, nickname, account, cancelled):
        access, self._web_access = self._web_access, ""
        username = account.authorize(access, cancelled)
        if username and not cancelled.is_set():
            return self.do_login(nickname, username, "")

    def join_channel(self, channel_id, password=""):
        if not password and self.account.get("user_type") == 2:
            password = self._room_passwords.get(channel_id, "")
        return self.command("join", chanid=channel_id, password=password)

    def leave_channel(self):
        return self.command("leave")

    def my_channel(self):
        return self.channel_id

    def channel_path(self, channel_id):
        parts = []
        visited = set()
        while channel_id:
            if channel_id in visited or channel_id not in self._channels:
                return ""
            visited.add(channel_id)
            channel = self._channels[channel_id]
            if channel["parent_id"]:
                parts.append(channel["name"])
            channel_id = channel["parent_id"]
        return "/" + "/".join(reversed(parts)) if visited else ""

    def join_channel_by_path(self, path, password=""):
        target = "/" + path.strip("/")
        for cid in self._channels:
            if self.channel_path(cid) == target:
                return self.join_channel(cid, password)
        return 0

    def change_nickname(self, nickname):
        return self.command("changenick", nickname=nickname)

    def change_status(self, mode, message=""):
        return self.command("changestatus", statusmode=mode, statusmsg=message)

    def get_user(self, user_id):
        user = self._users.get(user_id)
        return dict(user) if user else None

    user = get_user

    def _message(self, content, **destination):
        # Bound each frame by encoded bytes without splitting a Unicode character.
        part = []
        size = 0
        for char in content:
            width = len(char.encode("utf-8"))
            if size + width > 480:
                self.command("message", content="".join(part), more=True, **destination)
                part.clear()
                size = 0
            part.append(char)
            size += width
        self.command("message", content="".join(part), more=False, **destination)
        return True

    def send_channel_message(self, content, channel_id=0):
        cid = channel_id or self.channel_id
        if not cid:
            raise TransportError("join a channel first")
        return self._message(content, type=2, chanid=cid)

    def send_user_message(self, content, to_user_id):
        return self._message(content, type=1, destuserid=to_user_id)

    def send_broadcast_message(self, content):
        return self._message(content, type=3)

    def channel_files(self, channel_id=0):
        cid = channel_id or self.channel_id
        return [dict(f) for f in self._files.values() if f["channel_id"] == cid]

    def _register_file(self, path, name, size, cid, upload):
        if self._pending or self._transfer:
            raise TransportError("Wait for the current transfer to finish.")
        if not cid or not 0 < size < 2**63:
            raise TransportError("Select a nonempty file and join a channel first.")
        if upload and any(f["name"].casefold() == name.casefold() for f in self.channel_files(cid)):
            raise TransportError("A file with that name is already in this channel. Choose a different name.")
        key = secrets.token_hex(16)
        fields = dict(filename=name, chanid=cid, filetxkey=key)
        if upload:
            fields["filesize"] = size
        cmd = self.command("regsendfile" if upload else "regrecvfile", **fields)
        self._pending[cmd] = dict(key=key, path=str(path.absolute()), size=size, upload=upload, channel=cid, remote=name)
        return cmd

    def cancel_transfer(self, command_id):
        if self._pending.pop(command_id, None) is not None:
            return True
        if self._transfer and self._transfer[0] == command_id:
            self._request(op="cancel_transfer")
        return False

    def send_file(self, local_path, channel_id=0):
        path = Path(local_path)
        return self._register_file(path, path.name, path.stat().st_size, channel_id or self.channel_id, True)

    def recv_file(self, file_id, local_path, channel_id=0):
        cid = channel_id or self.channel_id
        file = self._files[cid, file_id]
        return self._register_file(Path(local_path), file["name"], file["size"], cid, False)

    def delete_file(self, file_id, channel_id=0):
        cid = channel_id or self.channel_id
        return self.command("deletefile", filename=self._files[cid, file_id]["name"], chanid=cid)

    def server_users(self):
        return [dict(user) for user in self._users.values()]

    def channel_users(self, channel_id):
        return [u for u in self.server_users() if u["channel_id"] == channel_id]

    def channels(self):
        return [dict(c, user_count=len(self.channel_users(cid))) for cid, c in self._channels.items()]

    def poll(self):
        """Consume one frame. Return None on timeout or (event, data) for the UI."""
        if self._transfer:
            command_id, params = self._transfer
            try:
                size = self._request(op="transfer_result")
            except TransportError as exc:
                self._transfer = None
                event = "transfer_cancelled" if str(exc) == "transfer cancelled" else "transfer_failed"
                return event, dict(command_id=command_id, reason=str(exc),
                                   inbound=not params["upload"], remote_name=params["remote"])
            if isinstance(size, dict):
                now = time.monotonic()
                if now >= self._next_progress:
                    self._next_progress = now + 0.2
                    return "transfer_progress", dict(command_id=command_id, size=params["size"],
                        transferred=size["bytes"], inbound=not params["upload"])
            elif size is not None:
                self._transfer = None
                return "file_complete", dict(command_id=command_id, size=size,
                    local_path=params["path"], remote_name=params["remote"],
                    inbound=not params["upload"], channel_id=params["channel"], status=3)
        frame = self._request(op="poll")
        if frame is None:
            return None
        event, fields = frame["event"], frame["fields"]
        uid = int(fields.get("userid", 0))
        cid = int(fields.get("chanid", 0))
        if "media_ready" in frame and event in ("joined", "addchannel", "updatechannel"):
            room = self._channels.setdefault(cid, dict(channel_id=cid, name="", parent_id=0))
            room["media_ready"] = frame["media_ready"]
        if event == "accepted":
            self.account = dict(user_type=int(fields.get("usertype", 1)),
                                user_rights=int(fields.get("userrights", 0)),
                                username=fields.get("username", ""))
        elif event == "serverupdate":
            for alias, key in SERVER_INFO.items():
                if key in fields:
                    self.server[alias] = fields[key] if alias.startswith("sz") else int(fields[key])
        elif event == "useraccount":
            # Server replies can contain passwords. Only project non-secret fields.
            account = dict(username=fields.get("username", ""), note=fields.get("note", ""),
                           user_type=int(fields["usertype"]), user_rights=int(fields["userrights"]),
                           initchan=fields.get("initchan", ""), userdata=int(fields.get("userdata", 0)),
                           audiocodeclimit=int(fields.get("audiocodeclimit", 0)))
            for key, default in (("opchannels", "[]"), ("cmdflood", "[0,0]")):
                account[key] = tuple(int(i) for i in fields.get(key, default).strip("[]").split(",") if i.strip())
            return event, account
        elif event == "userbanned":
            return event, dict(username=fields.get("username", ""), nickname=fields.get("nickname", ""),
                               ip_address=fields.get("ipaddr", ""), channel_path=fields.get("channel", ""),
                               ban_types=int(fields.get("type", 0)), ban_time=fields.get("bantime", ""))
        elif event == "stats":
            keys = dict(totalrx="bytes_rx", totaltx="bytes_tx", voicerx="voice_bytes_rx",
                        voicetx="voice_bytes_tx", usersserved="users_served", userspeak="users_peak",
                        desktoprx="desktop_rx", desktoptx="desktop_tx", videocaprx="video_rx",
                        videocaptx="video_tx", mediafilerx="media_rx", mediafiletx="media_tx",
                        filesrx="files_rx", filestx="files_tx", uptime="uptime_ms")
            return event, {alias: int(fields[k]) for k, alias in keys.items() if k in fields}
        elif event == "begin":
            self._block_id = int(fields["id"])
        elif event == "error" and self._block_id in self._pending:
            params = self._pending.pop(self._block_id)
            number = fields.get("number", "unknown")
            server_message = fields.get("message") or fields.get("msg") or ""
            reason = describe(number, server_message, upload=params["upload"])
            return "transfer_failed", dict(command_id=self._block_id, reason=reason,
                                           number=number, inbound=not params["upload"],
                                           remote_name=params["remote"],
                                           retry_upload=params["upload"] and str(number) == "3009")
        elif event in ("ok", "error"):
            return event, dict(command_id=self._block_id, number=fields.get("number", ""),
                               message=fields.get("message") or fields.get("msg") or "")
        elif event == "end":
            block, self._block_id = self._block_id, None
            params = self._pending.pop(block, None)
            if params is not None:
                return "transfer_failed", dict(command_id=block, reason="The server did not accept the transfer registration.",
                                               inbound=not params["upload"], remote_name=params["remote"])
        elif event == "fileaccepted" and self._block_id in self._pending:
            params = self._pending.pop(self._block_id)
            try:
                self._request(op="transfer", id=int(fields["transferid"]), **params)
            except TransportError as exc:
                return "transfer_failed", dict(command_id=self._block_id, reason=str(exc),
                                               inbound=not params["upload"], remote_name=params["remote"])
            self._next_progress = 0
            self._transfer = self._block_id, params
        elif event == "addfile":
            fid = int(fields["fileid"])
            self._files[cid, fid] = dict(file_id=fid, channel_id=cid, name=fields["filename"],
                                         size=int(fields["filesize"]), username=fields.get("owner", ""),
                                         upload_time=fields.get("uploadtime", ""))
            return event, dict(self._files[cid, fid])
        elif event == "removefile":
            for f in self.channel_files(cid):
                if f["name"] == fields["filename"]:
                    del self._files[cid, f["file_id"]]
                    return event, f
        elif event in ("addchannel", "updatechannel"):
            channel = self._channels.setdefault(cid, dict(channel_id=cid, name="", parent_id=0))
            channel["name"] = fields.get("name", fields.get("channel", channel["name"]))
            channel["parent_id"] = int(fields.get("parentid", channel["parent_id"]))
            for key in ("topic", "audiocodec"):
                if key in fields:
                    channel[key] = fields[key]
            if "audiocfg" in fields:
                # An invalid target must never become microphone gain.
                channel.pop("audiocfg", None)
                try:
                    cfg = json.loads(fields["audiocfg"])
                    if (isinstance(cfg, list) and len(cfg) == 2 and all(type(v) is int for v in cfg)
                            and cfg[0] in (0, 1) and 0 <= cfg[1] <= 32000):
                        channel["audiocfg"] = tuple(cfg)
                except (TypeError, ValueError, RecursionError):
                    pass
            for key, alias in (("type", "channel_type"), ("maxusers", "max_users"),
                               ("diskquota", "disk_quota"), ("voicetot", "voicetot"),
                               ("mediafiletot", "mediafiletot"), ("userdata", "userdata"),
                               ("switchdelay", "switchdelay")):
                if key in fields:
                    channel[alias] = int(fields[key])
            if "audiocodec" in fields:
                channel["voice_samples"] = frame.get("voice_samples", 0)
            channel["permanent"] = bool(channel.get("channel_type", 0) & 1)
            for key in ("operators", "voiceusers", "videousers", "desktopusers", "mediafileusers", "chanmsgusers"):
                # Full channel snapshots omit empty transmission lists.
                if key in fields or "audiocodec" in fields:
                    value = fields.get(key, "[]")
                    channel[key] = tuple(int(i) for i in value.strip("[]").split(",") if i.strip())
            if "protected" in fields:
                channel["has_password"] = fields["protected"] == "1"
            if self.account.get("user_type") == 2 and "password" in fields:
                self._room_passwords[cid] = fields["password"]
            if not channel.get("has_password"):
                self._room_passwords.pop(cid, None)
            channel["can_join_directly"] = bool(self._room_passwords.get(cid))
        elif event == "removechannel":
            self._room_passwords.pop(cid, None)
            self._channels.pop(cid, None)
            for f in self.channel_files(cid):
                self._files.pop((cid, f["file_id"]), None)
        elif event in ("loggedin", "adduser", "updateuser") and uid:
            if uid not in self._users:
                self._users[uid] = dict(user_id=uid, channel_id=0, connection_id=secrets.token_hex(16))
            user = self._users[uid]
            for key in ("username", "nickname"):
                if key in fields:
                    user[key] = fields[key]
            if "chanid" in fields:
                user["channel_id"] = cid
            for key, alias in (("ipaddr", "ip_address"), ("clientname", "client_name"), ("version", "version")):
                if key in fields:
                    user[alias] = fields[key]
            if "sublocal" in fields:
                user["local_subscriptions"] = int(fields["sublocal"])
            if "usertype" in fields:
                user["user_type"] = int(fields["usertype"])
            if "statusmode" in fields:
                user["status_mode"] = int(fields["statusmode"])
            if "statusmsg" in fields:
                user["status_message"] = fields["statusmsg"]
        elif event == "loggedout":
            return event, self._users.pop(uid, {"user_id": uid})
        elif event == "removeuser" and uid not in self._users:
            return event, dict(user_id=uid, channel_id=cid)
        elif event == "removeuser":
            previous = dict(self._users[uid])
            if (uid != self.user_id and self.account.get("user_type") != 2
                    and not self.account.get("user_rights", 0) & 2):
                # Without server-wide visibility, a channel departure can be
                # the last event received for this connection.
                self._users.pop(uid)
                previous["visible"] = False
            else:
                self._users[uid]["channel_id"] = 0
            return event, previous
        elif event in ("joined", "left", "kicked"):
            self.channel_id = cid if event == "joined" else 0
            if self.user_id in self._users:
                self._users[self.user_id]["channel_id"] = self.channel_id
        elif event == "messagedeliver":
            sender = int(fields["srcuserid"])
            return "text_message", dict(
                msg_type=int(fields["type"]), from_user_id=sender,
                from_connection_id=self._users.get(sender, {}).get("connection_id"),
                from_username=self._users.get(sender, {}).get("username", ""),
                to_user_id=int(fields.get("destuserid", 0)), channel_id=cid,
                message=fields["content"], more=fields.get("more") == "1",
            )
        # Do not propagate raw server fields such as account or channel passwords.
        return event, {k: fields[k] for k in ("id", "number", "userid", "chanid") if k in fields}
