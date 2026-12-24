"""Signed preview markers between ColliderTalk peers. No OS input is accepted."""
import base64
import hashlib
import secrets
import struct
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


PREFIX = "CTPOINT1|"
_CONTEXT = struct.Struct(">IHHB16s")  # channel, owner, viewer, desktop, grant nonce
_MARK = struct.Struct("<BBHHII")


def fingerprint(public):
    return hashlib.sha256(public).digest()[:16].hex()


def pack(tag, data):
    return PREFIX + tag + "|" + base64.b64encode(data).decode("ascii")


def unpack(message):
    if len(message) > 256 or not message.startswith(PREFIX):
        raise ValueError("Invalid marker message")
    tag, payload = message[len(PREFIX):].split("|", 1)
    return tag, base64.b64decode(payload, validate=True)


def signed_bytes(context, counter, mark):
    return b"ColliderTalk/preview-marker/v1\x00" + context + counter + mark


class MarkerSigner:
    """One temporary key per viewed screen. Only sign explicit point actions."""

    def __init__(self):
        self._key = Ed25519PrivateKey.generate()
        self.public = self._key.public_key().public_bytes_raw()
        self.code = fingerprint(self.public)
        self.context = None
        self.ended = False
        self.seen = set()

    def challenge(self, data, channel, owner, viewer, sid):
        if len(data) != _CONTEXT.size + 16 or data[-16:].hex() != self.code:
            return False
        context = data[:-16]
        if _CONTEXT.unpack(context)[:4] != (channel, owner, viewer, sid):
            return False
        if context in self.seen or len(self.seen) >= 256:
            return False
        self.seen.add(context)
        self.context = context
        self.ended = False
        self.counter = 0
        self.deadline = time.monotonic() + 60
        return True

    def end(self, context):
        # A notification can only narrow access, never restore a grant.
        if not self.context or context != self.context or self.ended:
            return False
        self.ended = True
        return True

    def proof(self, sid, seq, x, y):
        if self.ended or not self.context or time.monotonic() >= self.deadline or self.counter >= 240:
            return None
        if sid != _CONTEXT.unpack(self.context)[3]:
            return None
        self.counter += 1
        counter = bytes([self.counter])
        mark = _MARK.pack(sid, seq, x, y, 0xffffffff, 0)
        signature = self._key.sign(signed_bytes(self.context, counter, mark))
        return pack("proof", self.public + counter + bytes([seq]) + signature)


class MarkerGrant:
    """Match a signed TeamTalk custom message and UDP marker, in either order."""

    def __init__(self, code, channel, owner, viewer, sid):
        self.code = code
        self.context = _CONTEXT.pack(channel, owner, viewer, sid, secrets.token_bytes(16))
        self.challenge = pack("challenge", self.context + bytes.fromhex(code))
        self.end_notice = pack("end", self.context)
        self.last = 0
        self.deadline = time.monotonic() + 60
        self.marks = {}
        self.proofs = {}

    def match(self, data, proof=False):
        now = time.monotonic()
        if now >= self.deadline:
            return
        for pending in (self.marks, self.proofs):
            for seq, (deadline, _) in list(pending.items()):
                if now >= deadline:
                    del pending[seq]
        if proof:
            if len(data) != 98 or fingerprint(data[:32]) != self.code or not self.last < data[32] <= 240:
                return
            seq = data[33]
            self.proofs[seq] = (now + 2, data)
        else:
            if len(data) != _MARK.size:
                return
            sid, seq, _, _, key, state = _MARK.unpack(data)
            if sid != _CONTEXT.unpack(self.context)[3] or key != 0xffffffff or state:
                return
            self.marks[seq] = (now + 2, data)
        if seq not in self.marks or seq not in self.proofs:
            return
        _, mark = self.marks.pop(seq)
        _, record = self.proofs.pop(seq)
        if record[32] <= self.last:
            return
        try:
            public = Ed25519PublicKey.from_public_bytes(record[:32])
            public.verify(record[34:], signed_bytes(self.context, record[32:33], mark))
        except (InvalidSignature, ValueError):
            return
        self.last = record[32]
        return mark
