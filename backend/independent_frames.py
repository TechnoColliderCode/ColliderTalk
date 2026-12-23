"""Offline frame conversion for Qt. No captures, sockets or TeamTalk wire framing."""
import struct
import subprocess
import zlib

import imageio_ffmpeg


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
    proc = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-xerror",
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

    def update(self, x, y, width, height, compressed):
        size = _size(width, height)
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
        stride = width*4
        for row in range(height):
            offset = ((y+row)*self.width + x)*4
            self._pixels[offset:offset+stride] = raw[row*stride:(row+1)*stride]
        self.sequence += 1

    def frame(self):
        return dict(width=self.width, height=self.height, data=bytes(self._pixels),
                    seq=self.sequence, bytes_per_line=self.width*4, bmp_format=4)
