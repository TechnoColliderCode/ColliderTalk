"""TeamTalk SDK connection for the media bot.

The bot is its own TeamTalk user. It connects with the client name
"ColliderTalk Media Box", joins the configured channel, sends channel
messages and updates its own status message.
"""

import ctypes
import os
import queue
import threading
import time

from TeamTalk5 import (
    TeamTalk,
    buildTextMessage,
    TextMsgType,
)

CLIENT_NAME = "ColliderTalk Media Box"
STATUSMODE_AVAILABLE = 0


def _clean(value):
    try:
        s = str(value)
    except Exception:
        return ""
    return s.replace("\x00", "").strip()


def _split_for_teamtalk(text, max_chars=400, max_bytes=480):
    """Split text into safe, separate TeamTalk messages (no bMore chunks).

    PareKoy splits replies into small pieces and sends each piece as its own
    complete message, with a short pause between pieces.  This keeps long
    replies (like the help text) readable for every TeamTalk client.
    """
    text = str(text or "")
    if not text:
        return []

    def fits(t):
        return len(t) <= max_chars and len(t.encode("utf-8")) <= max_bytes

    if fits(text):
        return [text]
    chunks = []
    cur = ""

    def flush():
        nonlocal cur
        if cur:
            chunks.append(cur)
            cur = ""

    def push_piece(piece, sep=" "):
        nonlocal cur
        cand = (cur + sep + piece) if cur else piece
        if fits(cand):
            cur = cand
            return
        flush()
        if fits(piece):
            cur = piece
            return
        for word in piece.split(" "):
            if not word:
                continue
            cand = (cur + " " + word) if cur else word
            if fits(cand):
                cur = cand
                continue
            flush()
            w = word
            while not fits(w):
                lo, hi = 1, min(len(w), max_chars)
                n = 1
                while lo <= hi:
                    mid = (lo + hi) // 2
                    if fits(w[:mid]):
                        n = mid
                        lo = mid + 1
                    else:
                        hi = mid - 1
                chunks.append(w[:n])
                w = w[n:]
            cur = w

    for line in text.split("\n"):
        push_piece(line, "\n")
    flush()
    return chunks


class BotClient(TeamTalk):
    """Minimal TeamTalk client for the media bot."""

    def __init__(self, cfg, on_event=None, on_text=None, on_log=None):
        super().__init__()
        self.cfg = dict(cfg or {})
        self._on_event = on_event
        self._on_text = on_text
        self._on_log = on_log or (lambda msg: None)
        self._post = queue.Queue()
        self._running = False
        self._thread = None
        self.connected = False
        self.logged_in = False
        self.my_user_id = 0
        self.my_channel_id = 0
        self._join_deadline = 0.0
        self._join_sent = False
        self._closing = False
        self._upload_lock = threading.Lock()
        self._upload_active = None
        self._pending_channel = None
        self._desktop_frame_keep = None

    # ------------------------------------------------------------------ public
    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="MediaBotTT")
        self._thread.start()

    def stop(self):
        self._closing = True
        self._running = False
        try:
            if self.logged_in:
                self.doLogout()
        except Exception:
            pass
        try:
            self.disconnect()
        except Exception:
            pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        try:
            self.closeTeamTalk()
        except Exception:
            pass

    def post(self, fn):
        """Run fn on the TeamTalk poll thread."""
        try:
            self._post.put_nowait(fn)
        except Exception:
            pass

    def call_on_tt(self, fn, timeout=6.0):
        """Run fn on the TeamTalk poll thread and return its result."""
        event = threading.Event()
        box = {}
        def _runner():
            try:
                box["result"] = fn()
            except Exception as exc:
                box["error"] = exc
            finally:
                event.set()
        self.post(_runner)
        if not event.wait(float(timeout)):
            return None
        return box.get("result")

    def _service_channel_request(self):
        req = self._pending_channel
        if not req:
            return
        elapsed = time.time() - req["started"]
        cid = 0
        try:
            for ch in self.getServerChannels() or []:
                if _clean(ch.szName).lower() == req["name"].lower():
                    cid = int(ch.nChannelID)
                    break
        except Exception:
            cid = 0
        if cid:
            ok = False
            try:
                if req.get("uid"):
                    self.doMoveUser(int(req["uid"]), int(cid))
                    ok = True
            except Exception:
                ok = False
            req["result"] = (True, cid, ok)
            req["event"].set()
            self._pending_channel = None
        elif elapsed > 8.0:
            req["result"] = (False, 0, False)
            req["event"].set()
            self._pending_channel = None

    def create_channel_and_move(self, name, max_users, user_id, timeout=10.0):
        """Create a channel and move user_id into it. Returns (ok, channel_id, moved)."""
        if not self.logged_in:
            return False, 0, False
        with self._upload_lock:
            event = threading.Event()
            req = {"name": str(name or "").strip(), "uid": int(user_id or 0),
                   "started": time.time(), "event": event, "result": None}
            self._pending_channel = req
            def _make():
                try:
                    c = self._make_channel_raw(req["name"], int(max_users or 0))
                    if not c:
                        req["result"] = (False, 0, False)
                        event.set()
                        self._pending_channel = None
                except Exception as exc:
                    self._log(f"Create channel failed: {exc}")
                    req["result"] = (False, 0, False)
                    event.set()
                    self._pending_channel = None
            self.post(_make)
            event.wait(timeout=float(timeout))
            if self._pending_channel is req:
                self._pending_channel = None
            return req.get("result") or (False, 0, False)

    def _make_channel_raw(self, name, max_users=0, parent_id=0, password=None):
        from TeamTalk5 import Channel
        ch = Channel()
        ch.nParentID = int(parent_id or 0)
        ch.szName = str(name or "").strip()
        if max_users:
            ch.nMaxUsers = int(max_users)
        if password:
            ch.szPassword = str(password)
            ch.bPassword = True
        return self.doMakeChannel(ch)

    def connect_bot(self):
        host = str(self.cfg.get("host") or "").strip()
        if not host:
            self._log("Server host is empty.")
            return False
        try:
            tcp = int(self.cfg.get("tcp_port") or 10333)
            udp = int(self.cfg.get("udp_port") or tcp)
            encrypted = bool(self.cfg.get("encrypted"))
        except Exception:
            tcp, udp, encrypted = 10333, 10333, False
        self._log(f"Connecting to {host}:{tcp} ...")
        try:
            return bool(self.connect(host, tcp, udp, 0, 0, encrypted))
        except Exception as exc:
            self._log(f"Connect failed: {exc}")
            return False

    def change_status(self, text, mode=0):
        """Set the bot's own status message (call on the poll thread or post it)."""
        try:
            if self.logged_in:
                self.doChangeStatus(int(mode), str(text or ""))
        except Exception as exc:
            self._log(f"Status update failed: {exc}")

    def _send_chunks(self, text, msg_type, to_user_id=0, channel_id=0, delay=0.25):
        chunks = _split_for_teamtalk(text)
        for i, chunk in enumerate(chunks):
            for msg in buildTextMessage(chunk, msg_type, nToUserID=int(to_user_id),
                                        nChannelID=int(channel_id)):
                self.doTextMessage(msg)
            if i < len(chunks) - 1:
                time.sleep(float(delay))
        return True

    def send_channel_message(self, text):
        channel_id = int(self.my_channel_id or 0)
        if not channel_id or not text:
            return False
        try:
            return self._send_chunks(text, TextMsgType.MSGTYPE_CHANNEL, channel_id=channel_id)
        except Exception as exc:
            self._log(f"Channel message failed: {exc}")
            return False

    def send_private_message(self, text, to_user_id):
        if not text or not to_user_id:
            return False
        try:
            return self._send_chunks(text, TextMsgType.MSGTYPE_USER, to_user_id=int(to_user_id))
        except Exception as exc:
            self._log(f"Private message failed: {exc}")
            return False

    # ------------------------------------------------------------------ desktop sharing
    def desktop_tx_active(self):
        """True while TeamTalk is sending a desktop bitmap."""
        try:
            return bool(int(self.getFlags()) & 0x00000400)
        except Exception:
            return False

    def send_desktop_frame(self, frame_bytes, width, height,
                           source_format=3, transmit_format=2, timeout=3.0):
        """Queue one bitmap for desktop sharing. Returns TT result or None.

        source_format: DesktopWindow.bmpFormat (3 = BMP_RGB24).
        transmit_format: nConvertBmpFormat (2 = BMP_RGB16_555).
        """
        try:
            from TeamTalk5 import DesktopWindow, _SendDesktopWindow
            data = bytes(frame_bytes)
            if not data:
                return None
            buf = ctypes.create_string_buffer(data, len(data))
            dw = DesktopWindow()
            dw.nWidth = int(width)
            dw.nHeight = int(height)
            dw.bmpFormat = int(source_format)
            dw.nBytesPerLine = int(width) * 3
            dw.nSessionID = 0
            dw.nProtocol = 1  # DESKTOPPROTOCOL_ZLIB_1
            dw.frameBuffer = ctypes.cast(buf, ctypes.c_void_p)
            dw.nFrameBufferSize = len(data)
            # Keep the bitmap and struct alive until the next frame. TeamTalk
            # can still read the buffer while the desktop transfer is active.
            self._desktop_frame_keep = (buf, dw, data)

            def _send():
                return int(_SendDesktopWindow(
                    self._tt, ctypes.byref(dw), int(transmit_format)))

            return self.call_on_tt(_send, timeout=timeout)
        except Exception as exc:
            self._log(f"Desktop frame failed: {exc}")
            return None

    def close_desktop_window(self, timeout=2.0):
        """Close the bot's shared desktop session."""
        try:
            from TeamTalk5 import _CloseDesktopWindow
            res = self.call_on_tt(
                lambda: bool(_CloseDesktopWindow(self._tt)), timeout=timeout)
            self._desktop_frame_keep = None
            return res
        except Exception:
            self._desktop_frame_keep = None
            return False

    def change_nickname(self, nickname):
        try:
            self.doChangeNickname(str(nickname))
            return True
        except Exception as exc:
            self._log(f"Nickname change failed: {exc}")
            return False

    def server_users(self):
        try:
            return list(self.getServerUsers() or [])
        except Exception:
            return []

    def server_channels(self):
        try:
            return list(self.getServerChannels() or [])
        except Exception:
            return []

    def subscribe_messages(self, user_id):
        """Subscribe to a user's private messages (and channel messages)."""
        try:
            from TeamTalk5 import Subscription
            subs = (int(Subscription.SUBSCRIBE_USER_MSG) | int(Subscription.SUBSCRIBE_CHANNEL_MSG)
                    | int(Subscription.SUBSCRIBE_BROADCAST_MSG))
            self.doSubscribe(int(user_id), subs)
        except Exception:
            pass

    def _subscribe_all_users(self):
        for u in self.server_users():
            try:
                uid = int(u.nUserID)
            except Exception:
                continue
            if uid and uid != int(self.my_user_id or 0):
                self.subscribe_messages(uid)

    def move_user(self, user_id, channel_id):
        try:
            return self.doMoveUser(int(user_id), int(channel_id))
        except Exception as exc:
            self._log(f"Move user failed: {exc}")
            return 0

    def create_channel(self, name, max_users=0, parent_id=0, password=None, permanent=False):
        from TeamTalk5 import Channel, ChannelType
        ch = Channel()
        ch.nParentID = int(parent_id or 0)
        ch.szName = str(name or "").strip()
        if max_users:
            ch.nMaxUsers = int(max_users)
        if password:
            ch.szPassword = str(password)
            ch.bPassword = True
        if permanent:
            ch.uChannelType = int(ch.uChannelType) | int(ChannelType.CHANNEL_PERMANENT)
        try:
            return self.doMakeChannel(ch)
        except Exception as exc:
            self._log(f"Create channel failed: {exc}")
            return 0

    def update_channel(self, channel_id, name=None, max_users=None, password=None):
        try:
            c = self.getChannel(int(channel_id))
            if not c:
                return 0
            if name is not None:
                c.szName = str(name)
            if max_users is not None:
                c.nMaxUsers = int(max_users)
            if password is not None:
                pw = str(password or "")
                c.szPassword = pw
                c.bPassword = bool(pw)
            return self.doUpdateChannel(c)
        except Exception as exc:
            self._log(f"Update channel failed: {exc}")
            return 0

    def find_channel_id(self, name):
        target = str(name or "").strip().lower()
        if not target:
            return 0
        for ch in self.server_channels():
            try:
                if _clean(ch.szName).lower() == target:
                    return int(ch.nChannelID)
            except Exception:
                continue
        return 0

    def upload_file(self, path, timeout=300.0):
        """Upload a local file to the bot's current channel. Returns (ok, message)."""
        path = os.path.abspath(os.path.expanduser(str(path or "").strip().strip('"')))
        if not os.path.isfile(path):
            return False, "File not found: " + path
        if not os.path.isfile(path):
            return False, "File not found."
        with self._upload_lock:
            if not self.logged_in or not self.my_channel_id:
                return False, "The bot is not in a channel."
            event = threading.Event()
            active = {"event": event, "result": None, "started": time.time()}
            self._upload_active = active
            def _send():
                try:
                    cid = int(self.my_channel_id or 0)
                    if not cid:
                        active["result"] = (False, "The bot is not in a channel.")
                        event.set()
                        return
                    self.doSendFile(cid, path)
                except Exception as exc:
                    active["result"] = (False, f"Upload failed: {exc}")
                    event.set()
            self.post(_send)
            got = event.wait(timeout=float(timeout))
            self._upload_active = None
            if isinstance(active.get("result"), tuple):
                return active["result"]
            if got:
                return True, "Uploaded: " + os.path.basename(path)
            return False, "Upload timed out."

    # ------------------------------------------------------------------ loop
    def _loop(self):
        while self._running:
            try:
                self.runEventLoop(50)
            except Exception:
                time.sleep(0.05)
            while True:
                try:
                    fn = self._post.get_nowait()
                except queue.Empty:
                    break
                try:
                    fn()
                except Exception as exc:
                    self._log(f"Bot task error: {exc}")
            if self._pending_channel:
                self._service_channel_request()
            if self.logged_in and not self.my_channel_id and not self._closing:
                if time.time() < self._join_deadline:
                    self._try_join()
                elif self._join_deadline and not self._join_sent:
                    self._join_sent = True
                    self._emit("join_failed", "Channel not found: %s" % (self.cfg.get("channel") or ""))

    def _emit(self, name, payload=None):
        if self._on_event and not self._closing:
            try:
                self._on_event(name, payload)
            except Exception:
                pass

    def _log(self, text):
        try:
            self._on_log(text)
        except Exception:
            pass

    def _try_join(self):
        if self._join_sent:
            return
        target = str(self.cfg.get("channel") or "").strip()
        if not target:
            self._join_sent = True
            self._emit("join_failed", "No channel is configured for the media bot.")
            return
        cid = 0
        try:
            path = "/" + target.lstrip("/")
            cid = int(self.getChannelIDFromPath(path) or 0)
        except Exception:
            cid = 0
        if not cid:
            try:
                for ch in self.getServerChannels() or []:
                    if _clean(ch.szName).lower() == target.lower():
                        cid = int(ch.nChannelID)
                        break
            except Exception:
                cid = 0
        if not cid:
            return
        self._join_sent = True
        password = str(self.cfg.get("channel_password") or "")
        try:
            self.doJoinChannelByID(cid, password)
            self._log(f"Joining channel: {target}")
        except Exception as exc:
            self._log(f"Join channel failed: {exc}")

    # ------------------------------------------------------------------ callbacks
    def onConnectSuccess(self):
        self.connected = True
        cfg = self.cfg
        nick = str(cfg.get("nickname") or CLIENT_NAME).strip() or CLIENT_NAME
        username = str(cfg.get("username") or "").strip()
        password = str(cfg.get("password") or "")
        self._log("Connected. Logging in ...")
        try:
            self.doLogin(nick, username, password, CLIENT_NAME)
        except Exception as exc:
            self._log(f"Login failed: {exc}")
            self._emit("error", f"Login failed: {exc}")

    def onConnectFailed(self):
        self.connected = False
        self._log("Connection failed.")
        self._emit("error", "Connection failed. Check the server address and port.")

    def onConnectCryptError(self, clienterrormsg):
        self.connected = False
        self._log("Encryption error.")
        self._emit("error", "Encryption error.")

    def onConnectionLost(self):
        was = self.connected or self.logged_in
        self.connected = False
        self.logged_in = False
        self.my_channel_id = 0
        try:
            from TeamTalk5 import _CloseDesktopWindow
            _CloseDesktopWindow(self._tt)
        except Exception:
            pass
        if was:
            self._log("Connection lost.")
            self._emit("connection_lost", None)

    def onCmdError(self, cmdId, errmsg):
        try:
            code = int(getattr(errmsg, "nErrorNo", 0) or 0)
            text = _clean(getattr(errmsg, "szErrorMsg", "")) or f"code {code}"
        except Exception:
            code, text = 0, "unknown error"
        self._log(f"Server error ({code}): {text}")
        self._emit("cmd_error", {"code": code, "text": text})

    def onCmdMyselfLoggedIn(self, userid, useraccount):
        self.logged_in = True
        self.my_user_id = int(userid)
        self._join_sent = False
        self._join_deadline = time.time() + 15.0
        self._log(f"Logged in as user {userid}.")
        self._emit("logged_in", {"user_id": int(userid)})
        self._try_join()

    def onCmdMyselfLoggedOut(self):
        self.logged_in = False
        self.my_channel_id = 0
        self._emit("logged_out", None)

    def onCmdMyselfKickedFromChannel(self, channelid, user):
        self.my_channel_id = 0
        self._log("Bot was removed from the channel.")
        self._emit("kicked", None)

    def onCmdUserJoinedChannel(self, user):
        try:
            uid = int(user.nUserID)
        except Exception:
            return
        if uid == self.my_user_id:
            self.my_channel_id = int(user.nChannelID)
            # Only the media audio blocks go out; normal voice input stays off.
            try:
                self.enableVoiceTransmission(False)
            except Exception:
                pass
            self._log("Joined channel.")
            self._emit("joined", {"channel_id": self.my_channel_id})

    def onCmdUserLeftChannel(self, channelid, user):
        try:
            uid = int(user.nUserID)
        except Exception:
            return
        if uid == self.my_user_id:
            self.my_channel_id = 0
            self._emit("left_channel", None)

    def onCmdUserTextMessage(self, textmessage):
        try:
            mtype = int(textmessage.nMsgType)
            from_id = int(textmessage.nFromUserID)
            channel_id = int(textmessage.nChannelID)
            text = _clean(textmessage.szMessage)
            username = _clean(textmessage.szFromUsername)
        except Exception:
            return
        if not text or from_id == self.my_user_id:
            return
        mtype_channel = int(TextMsgType.MSGTYPE_CHANNEL)
        mtype_user = int(TextMsgType.MSGTYPE_USER)
        if mtype == mtype_channel:
            if channel_id and self.my_channel_id and channel_id != self.my_channel_id:
                return
        elif mtype == mtype_user:
            # Private messages arrive only when addressed to this client.
            pass
        else:
            return
        if self._on_text:
            try:
                self._on_text({
                    "username": username,
                    "user_id": from_id,
                    "channel_id": channel_id,
                    "text": text,
                    "msg_type": mtype,
                })
            except Exception:
                pass

    def onFileTransfer(self, filetransfer):
        active = self._upload_active
        if not active:
            return
        try:
            if bool(getattr(filetransfer, "bInbound", False)):
                return
            status = int(filetransfer.nStatus)
            if status == 3:  # FILETRANSFER_FINISHED
                name = _clean(getattr(filetransfer, "szRemoteFileName", ""))
                active["result"] = (True, "Uploaded: " + (name or "file"))
                active["event"].set()
            elif status == 1:  # FILETRANSFER_ERROR
                active["result"] = (False, "Upload failed or was rejected by the server.")
                active["event"].set()
        except Exception:
            pass
