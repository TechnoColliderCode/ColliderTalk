"""Decode local transport payloads using FFmpeg native decoders, outside TeamTalk."""
import socket
import struct
import subprocess
import threading

import imageio_ffmpeg
import numpy as np


def page(packet, index, granule, flags):
    segments = bytes([255] * (len(packet) // 255) + [len(packet) % 255])
    raw = bytearray(struct.pack("<4sBBQIIIB", b"OggS", 0, flags, granule, 1, index, 0,
                                len(segments)) + segments + packet)
    crc = 0
    for byte in raw:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xffffffff
    struct.pack_into("<I", raw, 22, crc)
    return raw


def capture(client, samples):
    # Only the synthetic UDP destination changes. TCP remains on the test server.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(3)
        def hello():
            data, peer = udp.recvfrom(64)
            udp.sendto(data[:1] + bytes(3) + data[4:], peer)
        worker = threading.Thread(target=hello, daemon=True)
        worker.start()
        client.open_voice(udp.getsockname()[1])
        worker.join(3)
        for _ in range(12):
            client.send_voice(samples)
            packet = udp.recv(2048)
            size = int.from_bytes(packet[8:10], "little") & 4095
            yield packet[10:10+size]


def reference_decode(client, codec, samples):
    return decode_packets(codec, len(samples), list(capture(client, samples)))


def decode_packets(codec, samples_per_packet, packets):
    if codec[0] == 3:
        name = "opus"
        rate = 48000
        head = struct.pack("<8sBBHIhB", b"OpusHead", 1, codec[2], 0, rate, 0, 0)
        tags = b"OpusTags" + bytes(8)
    else:
        name = "speex"
        band = codec[1]
        rate = 8000 << band
        head = struct.pack("<8s20s13i", b"Speex   ", b"speex-1.2.1", 1, 80, rate, band,
                           4, 1, -1, rate // 50, int(codec[0] == 2), codec[-2], 0, 0, 0)
        tags = bytes(8)
    ogg = page(head, 0, 0, 2) + page(tags, 1, 0, 0)
    for i, payload in enumerate(packets, 1):
        ogg += page(payload, i+1, i * samples_per_packet * rate // 48000, 4 if i == len(packets) else 0)
    result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-xerror",
        "-f", "ogg", "-c:a", name, "-i", "pipe:0", "-ac", "1", "-ar", "48000", "-f", "s16le", "pipe:1"],
        input=ogg, capture_output=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise AssertionError(result.stderr.decode(errors="replace")[:300])
    return np.frombuffer(result.stdout, dtype="<i2")
