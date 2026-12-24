"""Offline frame conversion for Qt. No captures, sockets or TeamTalk wire framing."""
import struct
import subprocess
import zlib

from screen_recorder import find_ffmpeg


def _size(width, height):
    if not (0 < width <= 4096 and 0 < height <= 2160):
        raise ValueError("Unsupported image dimensions")
    return width * height * 4


def vp8_keyframe(payload):
    """Convert one complete VP8 keyframe to the participant tile format."""
    if (not 10 <= len(payload) <= 8 * 1024 * 1024 or payload[0] & 1
            or payload[3:6] != b"\x9d\x01\x2a"):
        raise ValueError("Expected a VP8 keyframe")
    width, height = struct.unpack_from("<HH", payload, 6)
    size = _size(width, height)
    header = struct.pack("<4sHH4sHHIIII", b"DKIF", 0, 32, b"VP80", width, height, 30, 1, 1, 0)
    frame = struct.pack("<IQ", len(payload), 0) + payload
    executable = find_ffmpeg()
    if not executable:
        raise ValueError("VP8 decoder unavailable")
    proc = subprocess.run([executable, "-v", "error", "-xerror",
        "-protocol_whitelist", "pipe", "-f", "ivf", "-i", "pipe:0", "-frames:v", "1",
        "-pix_fmt", "bgra", "-f", "rawvideo", "pipe:1"], input=header+frame,
        capture_output=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode or len(proc.stdout) != size:
        raise ValueError("Could not decode VP8 keyframe")
    return dict(width=width, height=height, bytes=proc.stdout)


class DesktopSurface:
    """Assemble already-ordered zlib rectangles on a top-down RGB32 canvas."""
    def __init__(self, width, height):
        self._pixels = bytearray(_size(width, height))
        self.width, self.height = width, height
        self.sequence = 0

    def update(self, x, y, width, height, compressed, fmt=4):
        if fmt not in (1, 2, 3, 4):
            raise ValueError("Invalid bitmap format")
        size = _size(width, height) // 4 * fmt
        if x < 0 or y < 0 or x+width > self.width or y+height > self.height:
            raise ValueError("Rectangle outside desktop")
        if len(compressed) > size + size // 100 + 128:
            raise ValueError("Excessive rectangle size")
        decoder = zlib.decompressobj()
        try:
            raw = decoder.decompress(compressed, size+1)
        except zlib.error as exc:
            raise ValueError("Invalid compressed rectangle") from exc
        if not decoder.eof or decoder.unused_data or len(raw) != size:
            raise ValueError("Incomplete or oversized desktop rectangle")
        if fmt != 4:
            import numpy as np
            pixels = np.full((width * height, 4), 255, dtype=np.uint8)
            if fmt == 3:
                pixels[:, :3] = np.frombuffer(raw, np.uint8).reshape(-1, 3)
            elif fmt == 2:
                values = np.frombuffer(raw, "<u2")
                for channel in range(3):
                    pixels[:, channel] = ((values >> (5 * channel)) & 31) * 8
            else:
                # TeamTalk's 6x6x6 palette reserves the remaining entries for white.
                values = np.minimum(np.frombuffer(raw, np.uint8), 215)
                for channel, divisor in enumerate((36, 6, 1)):
                    pixels[:, channel] = values // divisor % 6 * 51
            raw = pixels.tobytes()
        stride = width*4
        for row in range(height):
            offset = ((y+row)*self.width + x)*4
            self._pixels[offset:offset+stride] = raw[row*stride:(row+1)*stride]
        self.sequence += 1

    def duplicate(self, source, target):
        x, y, width, height = source
        dx, dy, w, h = target
        if (width, height) != (w, h) or min(x, y, dx, dy) < 0 or (
                max(x, dx) + w > self.width or max(y, dy) + h > self.height):
            raise ValueError("Incompatible desktop blocks")
        for row in range(height):
            src = ((y + row) * self.width + x) * 4
            dst = ((dy + row) * self.width + dx) * 4
            self._pixels[dst:dst+w*4] = self._pixels[src:src+w*4]
        self.sequence += 1

    def frame(self):
        return dict(width=self.width, height=self.height, data=bytes(self._pixels),
                    seq=self.sequence, bytes_per_line=self.width*4, bmp_format=4)
