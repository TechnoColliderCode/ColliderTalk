"""TeamTalk VP8 frame packetization and bounded per-participant decoders."""
from fractions import Fraction
import struct
import time

import av
import numpy as np


def field(number, payload):
    if not 0 < number <= 15 or not 0 < len(payload) <= 4095:
        raise ValueError("Invalid media field")
    return struct.pack("<H", number << 12 | len(payload)) + payload


def fields(data):
    data = bytes(data)
    pos = 0
    result = {}
    while pos < len(data):
        if len(data) - pos < 2:
            raise ValueError("Short field")
        header = int.from_bytes(data[pos:pos+2], "little")
        tag, size = header >> 12, header & 4095
        pos += 2
        if not tag or not size or tag in result or pos + size > len(data):
            raise ValueError("Invalid media field")
        result[tag] = data[pos:pos+size]
        pos += size
    return result


def packets(payload, width, height, stream, number):
    size = 1050
    count = (len(payload) + size - 1) // size
    if not 1 <= count <= 256 or not (0 < width <= 1920 and 0 < height <= 1080):
        raise ValueError("Unsupported video dimensions or frame size")
    meta = struct.pack("<BI", stream, number)
    for index in range(count):
        if not index:
            info = meta + (struct.pack("<H", count) if count > 1 else b"")
            info += (width | height << 12).to_bytes(3, "little")
            prefix = field(2 if count > 1 else 1, info)
        else:
            prefix = field(5, meta + struct.pack("<H", index))
        yield prefix + field(6, payload[index*size:(index+1)*size])


class Encoder:
    def __init__(self, stream, width=320, height=240):
        self.stream = stream
        self.number = 0
        codec = self.codec = av.CodecContext.create("libvpx", "w")
        codec.width, codec.height = width, height
        codec.pix_fmt = "yuv420p"
        codec.time_base = Fraction(1, 10)
        codec.bit_rate = 250000
        codec.gop_size = 10
        codec.thread_count = 1
        codec.options = {"deadline": "realtime", "cpu-used": "8", "lag-in-frames": "0"}

    def encode(self, bgra):
        frame = av.VideoFrame.from_ndarray(bgra, format="bgra")
        frame = frame.reformat(self.codec.width, self.codec.height, "yuv420p")
        frame.pts = self.number
        for packet in self.codec.encode(frame):
            yield from packets(bytes(packet), frame.width, frame.height, self.stream, self.number)
            self.number = (self.number + 1) & 0xffffffff


class Decoder:
    def __init__(self):
        self.pending = {}
        self.last = None
        self.codec = None
        self.stream = None
        self.updated = time.monotonic()

    def feed(self, body):
        parts = fields(body)
        if len(parts) != 2 or 6 not in parts:
            return
        data = parts.pop(6)
        tag, meta = parts.popitem()
        if tag not in (1, 2, 3, 4, 5) or len(meta) != (0, 8, 10, 5, 7, 7)[tag]:
            return
        stream, number = struct.unpack_from("<BI", meta)
        if not stream:
            return
        if stream == self.stream and self.last is not None and not 0 < (number-self.last) % (1 << 32) < (1 << 31):
            return
        self.updated = time.monotonic()
        if tag in (2, 4, 5):
            value = int.from_bytes(meta[5:7], "little")
            if not 1 <= value <= (255 if tag == 5 else 256):
                return
            key = (stream, number)
            if key not in self.pending and len(self.pending) >= 3:
                self.pending.pop(next(iter(self.pending)))
            fragments = self.pending.setdefault(key, {})
            if tag == 5:
                fragments[value] = data
            else:
                fragments[0], fragments[-1] = data, value
            count = fragments.get(-1, 0)
            if not count or not all(i in fragments for i in range(count)):
                return
            data = b"".join(fragments[i] for i in range(count))
            del self.pending[key]
        if len(data) < 3:
            return
        if not data[0] & 1:
            if len(data) < 10 or data[3:6] != bytes.fromhex("9d012a"):
                return
            w, h = struct.unpack_from("<HH", data, 6)
            if not (0 < w <= 1920 and 0 < h <= 1080):
                return
            self.codec = av.CodecContext.create("vp8", "r")
            self.codec.thread_count = 1
            self.stream = stream
        elif self.stream != stream or self.codec is None:
            return
        self.last = number
        try:
            for frame in self.codec.decode(av.Packet(data)):
                return dict(width=frame.width, height=frame.height,
                            bytes=frame.to_ndarray(format="bgra").tobytes())
        except av.error.FFmpegError:
            self.codec = None
