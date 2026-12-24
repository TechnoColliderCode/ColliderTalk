"""Loopback-only Opus probe. FFmpeg codecs, test framing, no TeamTalk client SDK."""
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time

import imageio_ffmpeg
import numpy as np

from codec_reference import decode_packets


def tones():
    # Only unpack the Ogg pages from this invocation of FFmpeg.
    data = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
        "-f", "lavfi", "-i", "sine=frequency=750:sample_rate=48000:duration=0.4",
        "-c:a", "libopus", "-frame_duration", "40", "-b:a", "32000", "-f", "ogg", "pipe:1"],
        capture_output=True, timeout=8, check=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    packets, partial = [], bytearray()
    while data:
        if not data.startswith(b"OggS"):
            raise ValueError("Bad test audio")
        sizes = data[27:27+data[26]]
        data = data[27+len(sizes):]
        for size in sizes:
            partial.extend(data[:size])
            data = data[size:]
            if size < 255:
                packets.append(bytes(partial))
                partial.clear()
    return packets[2:10]


def exercise(session, port, username, password, packaged=True):
    """Call with an authenticated, otherwise empty local server and an unused test account."""
    root = Path(__file__).resolve().parents[1]
    local = ("127.0.0.1", port)
    uid = session.user_id
    room = next(c for c in session.channels() if not c["parent_id"])
    cid = room["channel_id"]
    codec = [int(v) for v in room["audiocodec"].strip("[]").split(",")]
    if codec[:3] != [3, 48000, 1] or codec[10:] != [1920, 1] or room["user_count"]:
        raise RuntimeError("Requires an empty 40 ms mono Opus root channel")
    if any(u["user_id"] != uid for u in session.server_users()):
        raise RuntimeError("Another user is online")
    outgoing = tones()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp, tempfile.TemporaryDirectory() as tmp:
        udp.connect(local)
        udp.settimeout(2)
        udp.send(struct.pack("<II", 1 | (uid << 8), 0) + bytes([1,16,1]))
        if udp.recv(64) != bytes([1]) + bytes(7) + bytes([1,16,1]):
            raise RuntimeError("UDP handshake failed")
        udp.setblocking(False)
        session.join_channel(cid)
        deadline = time.monotonic() + 12
        while session.channel_id != cid:
            if time.monotonic() > deadline:
                raise RuntimeError("Join timed out")
            frame = session.poll()
            if frame and frame[0] == "error":
                raise RuntimeError("Join rejected. Server error " + str(frame[1].get("number")))
        env = dict(os.environ, APPDATA=tmp, COLLIDER_CHECK_PORT=str(port), COLLIDER_CHECK_PASSWORD=password,
                   COLLIDER_CHECK_USER=username, COLLIDER_CHECK_ROOM="/", COLLIDER_CHECK_BOT="0",
                   COLLIDER_CHECK_PEER=str(uid), COLLIDER_CHECK_LOG=str(Path(tmp) / "voice-check-error.log"))
        exe = root / "dist/ColliderTalk-Independent/ColliderTalk-Independent.exe"
        command = [exe] if packaged else [sys.executable, root / "independent.py"]
        child = subprocess.Popen([*command, "--loopback-voice-check"], cwd=tmp, env=env,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 24
        peer = None
        heard, replied, received = [], False, False
        sent = 0
        try:
            while child.poll() is None and time.monotonic() < deadline:
                frame = session.poll()
                if frame:
                    name, data = frame
                    members = [u for u in session.server_users() if u["user_id"] != uid]
                    if len(members) > 1 or any(u.get("nickname") != "Collider synthetic check" for u in members):
                        raise RuntimeError("Unexpected user joined, ending check")
                    if name == "text_message" and data["msg_type"] == 1 and data["to_user_id"] == uid:
                        if data["message"] == "Loopback ready" and members:
                            peer = data["from_user_id"]
                            if peer != members[0]["user_id"] or members[0]["channel_id"] != cid:
                                raise RuntimeError("Peer mismatch")
                            session.send_user_message("Loopback reply", peer)
                            replied = True
                            start = time.monotonic()
                        if peer and data["from_user_id"] == peer and data["message"] == "Loopback received":
                            session.send_user_message("Loopback confirmed", peer)
                            received = True
                if peer and sent < len(outgoing) and time.monotonic() >= start + sent * .04:
                    if (session.get_user(peer) or {}).get("channel_id") != cid:
                        raise RuntimeError("Peer left during test")
                    payload = outgoing[sent]
                    udp.send(struct.pack("<IIH", 3 | uid << 8 | cid << 20, sent * 40, 0x4000 | len(payload))
                             + payload + struct.pack("<BBBH", 3, 16, 1, sent))
                    sent += 1
                try:
                    packet = udp.recv(2048)
                except BlockingIOError:
                    continue
                if peer and int.from_bytes(packet[:4], "little") == (3 | peer << 8 | cid << 20):
                    size = int.from_bytes(packet[8:10], "little") & 4095
                    if len(packet) == size + 15:
                        heard.append(packet[10:10+size])
            code = child.poll()
            if code != 0 or not received or not replied or len(heard) < 4:
                log = Path(env["COLLIDER_CHECK_LOG"])
                details = log.read_text(encoding="utf-8") if log.exists() else ""
                raise RuntimeError(f"Check failed. Exit {code}, sent {sent}, received {len(heard)}, chat {received}\n{details}")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    pcm = decode_packets(codec, 1920, heard).astype(float)
    pcm = pcm[1920:]
    frequency = np.argmax(abs(np.fft.rfft(pcm))) * 48000 / len(pcm)
    if max(abs(pcm)) < 500 or abs(frequency - 500) > 20:
        raise RuntimeError("Could not verify return tone")
    return dict(sent=sent, received=len(heard), frequency=round(frequency), chat=received)
