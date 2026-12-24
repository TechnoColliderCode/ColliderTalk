"""Receive TeamTalk bitmap updates and send RGB32 over the media socket."""
import hashlib
import secrets
import struct
import time
import zlib

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage

from independent_frames import DesktopSurface
from independent_video import field, fields
from marker_auth import MarkerGrant, MarkerSigner, unpack
from backend.platforms.runtime import target


def clock():
    return int(time.monotonic() * 1000) & 0xffffffff


BLOCKS = {1: (120, 34), 2: (102, 20), 3: (85, 16), 4: (51, 20)}


def rect(index, width, height, fmt=4):
    w, h = BLOCKS[fmt]
    row, col = divmod(index, (width + w - 1) // w)
    x, y = col * w, row * h
    if y >= height:
        raise ValueError("Block outside image")
    return x, y, min(w, width-x), min(h, height-y)


def _numbers(data):
    if len(data) % 3 == 1:
        raise ValueError("Incomplete desktop reference")
    for i in range(0, len(data), 3):
        pair = int.from_bytes(data[i:i+3], "little")
        yield pair & 4095
        if i + 2 < len(data):
            yield pair >> 12


def _copies(parts):
    source = None
    for value in _numbers(parts.get(7, b"")):
        if value == 4095:
            source = None
        elif source is None:
            source = value
        else:
            yield source, value
    if source is not None:
        raise ValueError("Unterminated desktop references")
    values = list(_numbers(parts.get(8, b"")))
    for i in range(0, len(values), 3):
        source, start, end = values[i:i+3]
        if end < start:
            raise ValueError("Invalid duplicate range")
        for target in range(start, end + 1):
            yield source, target


def encode(image, session, previous):
    height, width, _ = image.shape
    if not (0 < width <= 1024 and 0 < height <= 768):
        raise ValueError("Unsupported desktop dimensions")
    initial = previous is None or previous.shape != image.shape
    bodies, metadata, data = [], bytearray(), bytearray()

    def flush():
        if metadata:
            bodies.append(field(3, metadata) + field(4, data))
            metadata.clear()
            data.clear()

    for index in range(((width+50)//51) * ((height+19)//20)):
        x, y, w, h = rect(index, width, height)
        block = image[y:y+h, x:x+w]
        if not initial and np.array_equal(block, previous[y:y+h, x:x+w]):
            continue
        compressed = zlib.compress(block.tobytes(), 2)
        if len(data) + len(metadata) + len(compressed) > 1000:
            flush()
        if len(compressed) <= 1000:
            metadata.extend((index | len(compressed) << 12).to_bytes(3, "little"))
            data.extend(compressed)
        else:
            count = (len(compressed) + 999) // 1000
            for part in range(count):
                piece = compressed[part*1000:(part+1)*1000]
                desc = index | len(piece) << 12 | part << 24 | count << 28
                bodies.append(field(5, struct.pack("<I", desc)) + field(6, piece))
    flush()
    if not bodies:
        return []
    for i, body in enumerate(bodies):
        if initial and not i:
            prefix = field(1, struct.pack("<BHHBHH", session, width, height, 4, i, len(bodies)))
        else:
            prefix = field(2, struct.pack("<BHH", session, i, len(bodies)))
        bodies[i] = prefix + body
    return bodies


class Viewer:
    def __init__(self, signed_only=False):
        self.signed_only = signed_only
        self.signer = None
        self.surface = self.session = self.timestamp = None
        self.updated = time.monotonic()
        self.parts = {}
        self.copies = {}
        self.fmt = 4
        self.seen = set()
        self.seq = 0
        self.count = 0
        self._checked = self._snapshot = None

    def presentation(self):
        """Only return a complete immutable snapshot during a signed grant."""
        signer = self.signer
        if not self.surface or not signer:
            return None
        if not signer.context:
            if self.signed_only:
                return {"blocked": "Screen session changed. Verify a new grant."}
            return dict(self.surface.frame(), seq=self.seq, verification="Unsigned screen")
        now = time.monotonic()
        if signer.ended or now >= signer.deadline:
            return {"blocked": "Signed viewing ended. Request a new grant."}
        if not signer.verified:
            return {"blocked": "Screen hidden. Verify the sharer's code in Send pointer."}
        descriptor = signer.screen
        if (not descriptor or descriptor.stamp != self.timestamp or len(self.seen) != self.count
                or self.parts or now - descriptor.received >= 8):
            return {"blocked": "Waiting for a complete signed screen."}
        key = (signer.context, self.timestamp, self.seq, descriptor)
        if key != self._checked:
            frame = self.surface.frame()
            self._checked, self._snapshot = key, None
            if (frame["width"] == descriptor.width and frame["height"] == descriptor.height
                    and hashlib.sha256(frame["data"]).digest() == descriptor.digest):
                self._snapshot = dict(frame, seq=self.seq, verification="Verified screen")
        if self._snapshot is None:
            return {"blocked": "Screen verification failed. Image hidden."}
        return dict(self._snapshot)

    def receive(self, uid, stamp, body):
        parts = fields(body)
        if self.timestamp is not None and (stamp - self.timestamp) % (1 << 32) >= (1 << 31):
            return
        if 1 in parts:
            sid, width, height, fmt, index, count = struct.unpack("<BHHBHH", parts[1])
            if fmt not in BLOCKS or not (0 < width <= 1920 and 0 < height <= 1080) or index:
                return
            if not sid or not 0 < count <= 4096:
                return
            if sid != self.session:
                if self.signer and self.signer.context:
                    return
                self.signer = MarkerSigner()
            if sid != self.session or self.timestamp != stamp:
                self.surface = DesktopSurface(width, height)
                self.fmt = fmt
                self.session = sid
        elif 2 in parts:
            sid, index, count = struct.unpack("<BHH", parts[2])
        else:
            return
        if sid != self.session or not sid or not 0 <= index < count <= 4096:
            return
        if stamp != self.timestamp:
            self.parts.clear()
            self.copies.clear()
            self.seen.clear()
            self.timestamp = stamp
            self.count = count
        elif count != self.count:
            return
        if index not in self.seen:
            pending = {}
            for src, dst in _copies(parts):
                a = rect(src, self.surface.width, self.surface.height, self.fmt)
                b = rect(dst, self.surface.width, self.surface.height, self.fmt)
                if a[2:] != b[2:] or dst in pending or dst in self.copies or src == dst:
                    raise ValueError("Invalid duplicate desktop block")
                pending[dst] = src
            for tag, length in ((3, 3), (5, 4)):
                if tag not in parts:
                    continue
                payload = parts[tag+1]
                offset = 0
                for pos in range(0, len(parts[tag]), length):
                    info = int.from_bytes(parts[tag][pos:pos+length], "little")
                    block, size = info & 4095, (info >> 12) & 4095
                    area = rect(block, self.surface.width, self.surface.height, self.fmt)
                    data = payload[offset:offset+size]
                    offset += size
                    if len(data) != size:
                        raise ValueError("Truncated desktop data")
                    if tag == 5:
                        fragment, total = (info >> 24) & 15, info >> 28
                        if not fragment < total <= 8:
                            raise ValueError("Invalid fragment")
                        pieces = self.parts.setdefault(block, {})
                        pieces[fragment] = data
                        if not all(i in pieces for i in range(total)):
                            continue
                        data = b"".join(pieces[i] for i in range(total))
                        del self.parts[block]
                    self.surface.update(*area, data, self.fmt)
                    self.seq += 1
            self.copies.update(pending)
            self.seen.add(index)
            if len(self.seen) == self.count and not self.parts:
                for dst, src in sorted(self.copies.items(), key=lambda item: item[1]):
                    args = self.surface.width, self.surface.height, self.fmt
                    self.surface.duplicate(rect(src, *args), rect(dst, *args))
                    self.seq += 1
                self.copies.clear()
        self.updated = time.monotonic()
        return field(1, struct.pack("<BHI", sid, uid, stamp)) + field(2, struct.pack("<H", index))


class Desktop:
    def __init__(self, media):
        self.media = media
        self.views = {}
        self.signed_views = set()
        self.session = 0
        self.previous = None
        self.pending = {}
        self.next_send = 0
        self.preview = None
        self.source = None
        self.source_deadline = 0
        self.controller = self.marker = self.last_sequence = self.awaiting = None
        self.permission_generation = 0
        self.auth = None
        self.sequence = secrets.randbelow(256)

    def grant(self, uid, code, identity=None):
        client = self.media.client
        user = client.get_user(uid)
        if code is not None and (len(code) != 32 or any(c not in "0123456789abcdef" for c in code)):
            return False
        if (not self.session or not user or uid == client.my_user_id or self.controller
                or user["channel_id"] != client.my_channel_id
                or not client.window.server_page.user_subscriptions(user) & 128
                or not client.subscribe_user(uid, 128)):
            return False
        self.controller = uid
        self.permission_generation += 1
        self.expires = time.monotonic() + 60
        self.next_point = 0
        if code is not None:
            self.auth = MarkerGrant(code, client.my_channel_id, client.my_user_id, uid, self.session, identity)
            if not client._command("message", type=4, destuserid=uid, content=self.auth.challenge):
                self.revoke()
                return False
            if self.previous is not None:
                self._sign_screen()
        return True

    def _sign_screen(self):
        height, width, _ = self.previous.shape
        proof = self.auth.screen(self.stamp, width, height, self.previous.tobytes())
        self.media.client._command("message", type=4, destuserid=self.controller, content=proof)

    def revoke(self):
        self.permission_generation += 1
        uid, self.controller = self.controller, None
        grant, self.auth = self.auth, None
        self.marker = self.last_sequence = None
        if uid:
            client = self.media.client
            client.unsubscribe_user(uid, 128)
            if grant and client.get_user(uid):
                client._command("message", type=4, destuserid=uid, content=grant.end_notice)
            client.notice("Shared pointer access ended.")

    def end_viewer_grant(self, uid, view, signature=None):
        if view.signer.end(signature):
            if self.awaiting and self.awaiting[0] == uid:
                self.awaiting = None
            self.media.client.notice("Signed pointing ended. Ask the sharer for a new grant.")

    def point(self, uid, view, x, y, *, legacy=False):
        client = self.media.client
        account = client.my_account_info()
        if (not view or view is not self.views.get(uid) or not view.surface or not view.signer
                or time.monotonic() - view.updated > 8
                or not (0 <= x < view.surface.width and 0 <= y < view.surface.height)
                or (account.get("user_type") != 2 and not account.get("user_rights", 0) & 32768)):
            return False
        if legacy != (view.signer.context is None):
            return False
        if legacy and view.signed_only:
            return False
        if not legacy and not (view.presentation() or {}).get("data"):
            return False
        self.sequence = (self.sequence + 1) % 256
        if not legacy:
            proof = view.signer.proof(view.session, self.sequence, x, y)
            if not proof or not client._command("message", type=4, destuserid=uid, content=proof):
                client.notice("Signed pointing expired. Ask for a new grant.")
                return False
        self.awaiting = (uid, view.session, self.sequence, time.monotonic() + 3)
        self.media.send.append((client.my_channel_id, (view, view.signer.context), 19, clock(),
                                (uid, view.session, self.sequence, [(x, y, 0xffffffff, 0)])))
        return True

    def custom(self, message):
        client = self.media.client
        uid = message["from_user_id"]
        user = client.get_user(uid)
        if (message.get("more") or not user or not client.my_channel_id
                or message["to_user_id"] != client.my_user_id or uid == client.my_user_id
                or user["channel_id"] != client.my_channel_id):
            return
        try:
            tag, data = unpack(message["message"])
        except ValueError:
            return
        if tag == "proof" and uid == self.controller and self.auth:
            if client.window.server_page.user_subscriptions(user) & 128:
                self._marker(uid, data, proof=True)
        elif tag == "screen" and (view := self.views.get(uid)) and view.signer:
            if client.window.server_page.user_subscriptions(user) & 64:
                view.signer.accept_screen(data)
        elif tag == "end" and (view := self.views.get(uid)) and view.signer:
            self.end_viewer_grant(uid, view, data)
        elif tag == "receipt" and (view := self.views.get(uid)) and view.signer:
            if (self.awaiting and self.awaiting[:2] == (uid, view.session)
                    and time.monotonic() < self.awaiting[3] and view.signer.receipt(data, self.awaiting[2])):
                self.awaiting = None
                client.notice("Sharer confirmed the signed pointer.")
        elif tag == "challenge" and (view := self.views.get(uid)) and view.signer:
            if view.signer.challenge(data, client.my_channel_id, uid, client.my_user_id, view.session):
                self.signed_views.add(uid)
                view.signed_only = True
                client.notice("Pointing invitation received. Verify the sharer's code in Send pointer.")

    def pointer_input(self, uid, kind, body):
        data = fields(body)[1]
        now = time.monotonic()
        client = self.media.client
        if kind == 21:
            view = self.views.get(uid)
            if not view or (view.signer and view.signer.context):
                return
            if self.awaiting and (uid, *data) == self.awaiting[:3] and now < self.awaiting[3]:
                self.awaiting = None
                client.notice("Pointer acknowledged.")
            return
        self._marker(uid, data)

    def _marker(self, uid, data, proof=False):
        now = time.monotonic()
        client = self.media.client
        if (uid != self.controller or not self.session or now >= self.expires
                or self.previous is None or now < self.next_point):
            return
        if self.auth:
            data = self.auth.match(data, proof)
            if not data:
                return
        elif proof:
            return
        sid, seq, x, y, key, state = struct.unpack("<BBHHII", data)
        if (sid != self.session or key != 0xffffffff or state or x >= self.previous.shape[1]
                or y >= self.previous.shape[0] or (self.last_sequence is not None
                and not 0 < (seq - self.last_sequence) % 256 < 128)):
            return
        self.last_sequence = seq
        self.next_point = now + .25
        self.marker = (x, y, now + 4)
        if self.auth:
            client._command("message", type=4, destuserid=uid, content=self.auth.receipt(seq))
        self.media.send.append((client.my_channel_id, self, 21, clock(), (uid, sid, seq)))
        label = "Signed pointer" if self.auth else "Unverified pointer"
        client.notice(f"{label} at {x * 100 // self.previous.shape[1]} percent across, "
                      f"{y * 100 // self.previous.shape[0]} percent down.")

    def start(self):
        if self.session or not self.media.allowed(16384, 16):
            return False
        self.permission_generation += 1
        self.session = secrets.randbelow(255) + 1
        self.previous = None
        self.next_send = 0
        self.last_full = 0
        if target() in ("macos", "linux"):
            from backend.platforms.qt_screen import ScreenSource
            try:
                self.source = ScreenSource()
                self.source_deadline = time.monotonic() + 60
                self.source.start()
            except Exception:
                self.stop()
                self.media.client.notice("Screen capture could not be initialized.")
                return False
            if self.source.error:
                reason = self.source.error
                self.stop()
                self.media.client.notice(reason)
                return False
            self.media.client.notice("Waiting for the operating system to approve screen capture.")
        return True

    def stop(self):
        self.revoke()
        self.media.stop_audio()
        if self.source is not None:
            self.source.stop()
            self.source = None
            self.source_deadline = 0
        if self.session:
            self.media.send.append((self.media.client.my_channel_id, self, 15, clock(),
                                    [field(1, bytes([self.session]))]))
            self.session = 0
            self.pending.clear()
            self.previous = self.preview = None
            bar = self.media.client.window.server_page.control_bar
            bar.share_btn.setChecked(False)
            bar._style_share(False)
            bar.share_btn.setAccessibleDescription("Screen sharing off")

    def capture(self):
        if self.source is not None:
            self.preview = self.source.image
        else:
            screen = QGuiApplication.primaryScreen()
            if not screen:
                return None
            self.preview = screen.grabWindow(0).toImage().scaled(612, 340, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB32)
        if self.preview is None or self.preview.isNull():
            return None
        return np.frombuffer(bytes(self.preview.constBits()), np.uint8).reshape(
            self.preview.height(), self.preview.width(), 4)

    def tick(self, now):
        if self.controller:
            client = self.media.client
            user = client.get_user(self.controller)
            if (now >= self.expires or not user or user["channel_id"] != client.my_channel_id
                    or not client.window.server_page.user_subscriptions(user) & 128):
                self.revoke()
        if not self.session or now < self.next_send:
            return
        if not self.media.allowed(16384, 16):
            self.stop()
            return
        if self.source is not None:
            reason = self.source.error
            if not reason and self.source.image is None and now >= self.source_deadline:
                reason = "The operating system did not provide a screen capture."
            if reason:
                self.stop()
                self.media.client.notice(reason)
                return
            if self.source.image is None:
                return
            if self.source_deadline:
                self.source_deadline = 0
                self.media.client.notice("Screen sharing started.")
        if not self.pending:
            image = self.capture()
            if image is None:
                self.stop()
                self.media.client.notice("Screen capture unavailable.")
                return
            if now - self.last_full >= 5:
                self.previous = None
                self.last_full = now
            self.pending = dict(enumerate(encode(image, self.session, self.previous)))
            if not self.pending:
                self.next_send = now + .5
                return
            self.stamp = clock()
            self.previous = image
            if self.auth:
                self._sign_screen()
            self.last_progress = now
        if now - self.last_progress > 8:
            self.stop()
            self.media.client.notice("Screen sharing stopped. The server did not acknowledge the update.")
            return
        self.next_send = now + .05
        self.media.send.append((self.media.client.my_channel_id, self, 11, self.stamp,
                                list(self.pending.values())[:12]))

    def receive(self, packet):
        uid, kind = packet["user_id"], packet["kind"]
        try:
            if kind in (19, 21) and uid:
                self.pointer_input(uid, kind, packet["body"])
            elif kind == 11 and uid:
                if uid not in self.views and len(self.views) >= 4:
                    return
                if uid not in self.views:
                    self.views[uid] = Viewer(uid in self.signed_views)
                viewer = self.views[uid]
                ack = viewer.receive(uid, packet["timestamp"], packet["body"])
                if ack:
                    self.media.send.append((self.media.client.my_channel_id, self, 13, clock(), [ack]))
            elif kind == 13 and not uid and self.pending:
                data = fields(packet["body"])
                sid, owner, sent = struct.unpack("<BHI", data[1])
                if sid != self.session or owner != self.media.client.my_user_id or sent != self.stamp:
                    return
                remaining = len(self.pending)
                for i, in struct.iter_unpack("<H", data.get(2, b"")):
                    self.pending.pop(i, None)
                for first, last in struct.iter_unpack("<HH", data.get(3, b"")):
                    for i in list(self.pending):
                        if first <= i <= last:
                            del self.pending[i]
                if len(self.pending) < remaining:
                    self.last_progress = time.monotonic()
                if not self.pending:
                    self.next_send = time.monotonic() + .5
            elif kind == 15:
                self.views.pop(uid, None)
        except (ValueError, KeyError, struct.error, zlib.error):
            return
