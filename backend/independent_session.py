"""Experimental TeamTalk text and PCM session. Run blocking operations on a worker thread.

The application still uses the full native SDK. This module is deliberately
independent of that SDK and has no access to saved server credentials.
"""

import ctypes
import json
import secrets
from pathlib import Path
from threading import Lock


class TransportError(Exception):
    pass


class IndependentSession:
    """Own one connection. Poll regularly to process events and send keepalives."""

    def __init__(self, library):
        self._lock = Lock()
        dll = self._dll = ctypes.CDLL(str(Path(library).resolve(strict=True)))
        ptr = ctypes.c_void_p
        dll.ct_new.argtypes = []
        dll.ct_new.restype = ptr
        dll.ct_request.argtypes = [ptr, ctypes.c_char_p]
        dll.ct_request.restype = ptr
        for release in (dll.ct_free, dll.ct_close):
            release.argtypes = [ptr]
            release.restype = None
        self._handle = dll.ct_new()
        self._users = {}
        self._channels = {}
        self._files = {}
        self._pending = {}
        self._block_id = None
        self._encrypted = True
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
                self._pending.clear()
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

    def connect(self, host, port, *, encrypted):
        hello = self._request(op="connect", host=host, port=port, tls=encrypted)
        self._encrypted = encrypted
        self.user_id = int(hello["fields"]["userid"])
        return hello["fields"]

    def open_voice(self, udp_port):
        """Opt in to UDP on an unencrypted test server before login."""
        self._request(op="open_voice", port=udp_port)

    def send_voice(self, samples):
        """Send one 40 ms block of 48 kHz mono PCM16."""
        self._request(op="send_voice", pcm=samples)

    def receive_voice(self):
        return self._request(op="receive_voice")

    def command(self, name, **fields):
        self._command_id += 1
        self._request(op="send", command=name, fields=dict(fields, id=self._command_id))
        return self._command_id

    def do_login(self, nickname, username, password, clientname="ColliderTalk"):
        return self.command("login", username=username, password=password, nickname=nickname,
                            clientname=clientname, version=100, protocol="5.14")

    def join_channel(self, channel_id, password=""):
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
        if self._encrypted or not cid or not 0 < size <= 8 * 1024 * 1024:
            raise TransportError("requires a plaintext test channel and a file of 1 byte to 8 MiB")
        key = secrets.token_hex(16)
        fields = dict(filename=name, chanid=cid, filetxkey=key)
        if upload:
            fields["filesize"] = size
        cmd = self.command("regsendfile" if upload else "regrecvfile", **fields)
        self._pending[cmd] = dict(key=key, path=str(path.absolute()), size=size, upload=upload)
        return cmd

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
        frame = self._request(op="poll")
        if frame is None:
            return None
        event, fields = frame["event"], frame["fields"]
        uid = int(fields.get("userid", 0))
        cid = int(fields.get("chanid", 0))
        if event == "begin":
            self._block_id = int(fields["id"])
        elif event == "end":
            self._pending.pop(self._block_id, None)
            self._block_id = None
        elif event == "fileaccepted" and self._block_id in self._pending:
            params = self._pending.pop(self._block_id)
            size = self._request(op="transfer", id=int(fields["transferid"]), **params)
            return "file_complete", dict(command_id=self._block_id, size=size)
        elif event == "addfile":
            fid = int(fields["fileid"])
            self._files[cid, fid] = dict(file_id=fid, channel_id=cid, name=fields["filename"],
                                         size=int(fields["filesize"]), username=fields.get("owner", ""),
                                         upload_time=fields.get("uploadtime", ""))
        elif event == "removefile":
            for f in self.channel_files(cid):
                if f["name"] == fields["filename"]:
                    del self._files[cid, f["file_id"]]
        elif event in ("addchannel", "updatechannel"):
            channel = self._channels.setdefault(cid, dict(channel_id=cid, name="", parent_id=0))
            channel["name"] = fields.get("channel", channel["name"])
            channel["parent_id"] = int(fields.get("parentid", channel["parent_id"]))
            if "protected" in fields:
                channel["has_password"] = fields["protected"] == "1"
        elif event == "removechannel":
            self._channels.pop(cid, None)
            for f in self.channel_files(cid):
                self._files.pop((cid, f["file_id"]), None)
        elif event in ("loggedin", "adduser", "updateuser") and uid:
            user = self._users.setdefault(uid, dict(user_id=uid, channel_id=0))
            for key in ("username", "nickname"):
                if key in fields:
                    user[key] = fields[key]
            if "chanid" in fields:
                user["channel_id"] = cid
            if "statusmode" in fields:
                user["status_mode"] = int(fields["statusmode"])
            if "statusmsg" in fields:
                user["status_message"] = fields["statusmsg"]
        elif event == "loggedout":
            self._users.pop(uid, None)
        elif event == "removeuser" and uid in self._users:
            self._users[uid]["channel_id"] = 0
        elif event in ("joined", "left", "kicked"):
            self.channel_id = cid if event == "joined" else 0
            if self.user_id in self._users:
                self._users[self.user_id]["channel_id"] = self.channel_id
        elif event == "messagedeliver":
            sender = int(fields["srcuserid"])
            return "text_message", dict(
                msg_type=int(fields["type"]), from_user_id=sender,
                from_username=self._users.get(sender, {}).get("username", ""),
                to_user_id=int(fields.get("destuserid", 0)), channel_id=cid,
                message=fields["content"], more=fields.get("more") == "1",
            )
        # Do not propagate raw server fields such as account or channel passwords.
        return event, {k: fields[k] for k in ("id", "number", "userid", "chanid") if k in fields}
