"""Bounded RGB32 desktop updates over the existing media socket."""
import secrets
import struct
import time
import zlib

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage

from independent_frames import DesktopSurface
from independent_video import field, fields


def clock():
    return int(time.monotonic() * 1000) & 0xffffffff


def rect(index, width, height):
    row, col = divmod(index, (width + 50) // 51)
    x, y = col * 51, row * 20
    if y >= height:
        raise ValueError("Block outside image")
    return x, y, min(51, width-x), min(20, height-y)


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
    def __init__(self):
        self.surface = self.session = self.timestamp = None
        self.updated = time.monotonic()
        self.parts = {}
        self.seen = set()
        self.seq = 0

    def receive(self, uid, stamp, body):
        parts = fields(body)
        if self.timestamp is not None and (stamp - self.timestamp) % (1 << 32) >= (1 << 31):
            return
        if 1 in parts:
            sid, width, height, fmt, index, count = struct.unpack("<BHHBHH", parts[1])
            if fmt != 4 or not (0 < width <= 1920 and 0 < height <= 1080) or index:
                return
            if sid != self.session or self.timestamp != stamp:
                self.surface = DesktopSurface(width, height)
                self.session = sid
        elif 2 in parts:
            sid, index, count = struct.unpack("<BHH", parts[2])
        else:
            return
        if sid != self.session or not sid or not 0 <= index < count <= 4096:
            return
        if stamp != self.timestamp:
            self.parts.clear()
            self.seen.clear()
            self.timestamp = stamp
        if index not in self.seen:
            for tag, length in ((3, 3), (5, 4)):
                if tag not in parts:
                    continue
                payload = parts[tag+1]
                offset = 0
                for pos in range(0, len(parts[tag]), length):
                    info = int.from_bytes(parts[tag][pos:pos+length], "little")
                    block, size = info & 4095, (info >> 12) & 4095
                    area = rect(block, self.surface.width, self.surface.height)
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
                    self.surface.update(*area, data)
                    self.seq += 1
            self.seen.add(index)
        self.updated = time.monotonic()
        return field(1, struct.pack("<BHI", sid, uid, stamp)) + field(2, struct.pack("<H", index))


class Desktop:
    def __init__(self, media):
        self.media = media
        self.views = {}
        self.session = 0
        self.previous = None
        self.pending = {}
        self.next_send = 0
        self.preview = None
        self.controller = self.marker = self.last_sequence = self.awaiting = None
        self.permission_generation = 0
        self.sequence = secrets.randbelow(256)

    def grant(self, uid):
        client = self.media.client
        user = client.get_user(uid)
        if (not self.session or not user or uid == client.my_user_id or self.controller
                or user["channel_id"] != client.my_channel_id
                or not client.window.server_page.user_subscriptions(user) & 128
                or not client.subscribe_user(uid, 128)):
            return False
        self.controller = uid
        self.permission_generation += 1
        self.expires = time.monotonic() + 60
        self.next_point = 0
        return True

    def revoke(self):
        self.permission_generation += 1
        uid, self.controller = self.controller, None
        self.marker = self.last_sequence = None
        if uid:
            self.media.client.unsubscribe_user(uid, 128)
            self.media.client.notice("Shared pointer access ended.")

    def point(self, uid, view, x, y):
        client = self.media.client
        account = client.my_account_info()
        if (not view or view is not self.views.get(uid) or not view.surface
                or time.monotonic() - view.updated > 8
                or not (0 <= x < view.surface.width and 0 <= y < view.surface.height)
                or (account.get("user_type") != 2 and not account.get("user_rights", 0) & 32768)):
            return False
        self.sequence = (self.sequence + 1) % 256
        self.awaiting = (uid, view.session, self.sequence, time.monotonic() + 3)
        self.media.send.append((client.my_channel_id, view, 19, clock(),
                                (uid, view.session, self.sequence, [(x, y, 0xffffffff, 0)])))
        return True

    def pointer_input(self, uid, kind, body):
        data = fields(body)[1]
        now = time.monotonic()
        client = self.media.client
        if kind == 21:
            if self.awaiting and (uid, *data) == self.awaiting[:3] and now < self.awaiting[3]:
                self.awaiting = None
                client.notice("Pointer acknowledged.")
            return
        if (uid != self.controller or not self.session or now >= self.expires
                or self.previous is None or now < self.next_point):
            return
        sid, seq, x, y, key, state = struct.unpack("<BBHHII", data)
        if (sid != self.session or key != 0xffffffff or state or x >= self.previous.shape[1]
                or y >= self.previous.shape[0] or (self.last_sequence is not None
                and not 0 < (seq - self.last_sequence) % 256 < 128)):
            return
        self.last_sequence = seq
        self.next_point = now + .25
        self.marker = (x, y, now + 4)
        self.media.send.append((client.my_channel_id, self, 21, clock(), (uid, sid, seq)))
        client.notice(f"Shared pointer at {x * 100 // self.previous.shape[1]} percent across, "
                      f"{y * 100 // self.previous.shape[0]} percent down.")

    def start(self):
        if self.session or not self.media.allowed(16384, 16):
            return False
        self.permission_generation += 1
        self.session = secrets.randbelow(255) + 1
        self.previous = None
        self.next_send = 0
        self.last_full = 0
        return True

    def stop(self):
        self.revoke()
        self.media.stop_audio()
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
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return None
        self.preview = screen.grabWindow(0).toImage().scaled(612, 340, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB32)
        if self.preview.isNull():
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
        if not self.pending:
            image = self.capture()
            if image is None:
                self.stop()
                self.media.client.notice("Screen capture unavailable.")
                return
            self.stamp = clock()
            if now - self.last_full >= 5:
                self.previous = None
                self.last_full = now
            self.pending = dict(enumerate(encode(image, self.session, self.previous)))
            if not self.pending:
                self.next_send = now + .5
                return
            self.previous = image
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
                viewer = self.views.setdefault(uid, Viewer())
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
