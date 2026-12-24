"""Signed preview markers between ColliderTalk peers. No OS input is accepted."""
import base64
import hashlib
import secrets
import struct
import time
from typing import NamedTuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


PREFIX = "CTPOINT2|"
_CONTEXT = struct.Struct(">IHHB16s")  # channel, owner, viewer, desktop, grant nonce
_MARK = struct.Struct("<BBHHII")
_SCREEN = struct.Struct(">IIHH32s")  # grant sequence, UDP timestamp, width, height, digest


class ScreenProof(NamedTuple):
    counter: int
    stamp: int
    width: int
    height: int
    digest: bytes
    received: float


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
    return b"ColliderTalk/preview-marker/v2\x00" + context + counter + mark


def owner_bytes(tag, context, payload=b""):
    return b"ColliderTalk/preview-owner/v2/" + tag + b"\x00" + context + payload


class MarkerOwner:
    """Ephemeral sharer identity displayed before a single grant."""
    def __init__(self):
        self.key = Ed25519PrivateKey.generate()
        self.public = self.key.public_key().public_bytes_raw()
        self.code = fingerprint(self.public)


class MarkerSigner:
    """One temporary key per viewed screen. Only sign explicit point actions."""

    def __init__(self):
        self._key = Ed25519PrivateKey.generate()
        self.public = self._key.public_key().public_bytes_raw()
        self.code = fingerprint(self.public)
        self.context = None
        self.verified = False
        self.ended = False
        self.seen = set()
        self.screen = None

    def challenge(self, data, channel, owner, viewer, sid):
        if len(data) != _CONTEXT.size + 16 + 32 + 64:
            return False
        context, signature = data[:-64], data[-64:]
        if context[-48:-32].hex() != self.code or _CONTEXT.unpack_from(context)[:4] != (channel, owner, viewer, sid):
            return False
        if context in self.seen or len(self.seen) >= 256:
            return False
        try:
            public = Ed25519PublicKey.from_public_bytes(context[-32:])
            public.verify(signature, owner_bytes(b"grant", context))
        except (InvalidSignature, ValueError):
            return False
        if self.context and not self.ended and time.monotonic() < self.deadline:
            return False
        self.verified = False
        self.owner = public
        self.screen = None
        self.seen.add(context)
        self.context = context
        self.ended = False
        self.counter = 0
        self.deadline = time.monotonic() + 60
        return True

    def matches_owner(self, code):
        if not self.context or self.ended or time.monotonic() >= self.deadline:
            return False
        return fingerprint(self.context[-32:]) == code

    def verify_owner(self, code):
        self.verified = self.matches_owner(code)
        return self.verified

    def receipt(self, data, seq):
        if (not self.verified or self.ended or time.monotonic() >= self.deadline
                or len(data) != 66 or data[:2] != bytes([self.counter, seq])):
            return False
        try:
            self.owner.verify(data[2:], owner_bytes(b"receipt", self.context, data[:2]))
            return True
        except InvalidSignature:
            return False

    def accept_screen(self, data):
        """Track only the newest signed update. Pinning is checked again at display."""
        if (not self.context or self.ended or time.monotonic() >= self.deadline
                or len(data) != _SCREEN.size + 64):
            return False
        payload = data[:-64]
        try:
            self.owner.verify(data[-64:], owner_bytes(b"screen-rgb32", self.context, payload))
        except InvalidSignature:
            return False
        counter, stamp, width, height, digest = _SCREEN.unpack(payload)
        if not counter or (self.screen and counter <= self.screen.counter):
            return False
        self.screen = ScreenProof(counter, stamp, width, height, digest, time.monotonic())
        return True

    def end(self, signature=None):
        if not self.context or self.ended:
            return False
        if signature is None:
            if time.monotonic() < self.deadline:
                return False
            self.ended = True
            return True
        try:
            self.owner.verify(signature, owner_bytes(b"end", self.context))
        except InvalidSignature:
            return False
        self.ended = True
        return True

    def proof(self, sid, seq, x, y):
        if self.ended or not self.verified or time.monotonic() >= self.deadline or self.counter >= 240:
            return None
        if sid != _CONTEXT.unpack_from(self.context)[3]:
            return None
        self.counter += 1
        counter = bytes([self.counter])
        mark = _MARK.pack(sid, seq, x, y, 0xffffffff, 0)
        signature = self._key.sign(signed_bytes(self.context, counter, mark))
        return pack("proof", self.public + counter + bytes([seq]) + signature)


class MarkerGrant:
    """Match a signed TeamTalk custom message and UDP marker, in either order."""

    def __init__(self, code, channel, owner, viewer, sid, identity=None):
        self.code = code
        self.identity = identity or MarkerOwner()
        self.context = (_CONTEXT.pack(channel, owner, viewer, sid, secrets.token_bytes(16))
                        + bytes.fromhex(code) + self.identity.public)
        key = self.identity.key
        self.challenge = pack("challenge", self.context + key.sign(owner_bytes(b"grant", self.context)))
        self.end_notice = pack("end", key.sign(owner_bytes(b"end", self.context)))
        self.last = 0
        self.screen_counter = 0
        self.deadline = time.monotonic() + 60
        self.marks = {}
        self.proofs = {}

    def receipt(self, seq):
        payload = bytes([self.last, seq])
        signature = self.identity.key.sign(owner_bytes(b"receipt", self.context, payload))
        return pack("receipt", payload + signature)

    def screen(self, stamp, width, height, pixels):
        if len(pixels) != width * height * 4 or not width or not height:
            raise ValueError("Expected tightly packed RGB32 pixels")
        self.screen_counter += 1
        payload = _SCREEN.pack(self.screen_counter, stamp, width, height, hashlib.sha256(pixels).digest())
        signature = self.identity.key.sign(owner_bytes(b"screen-rgb32", self.context, payload))
        return pack("screen", payload + signature)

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
            if sid != _CONTEXT.unpack_from(self.context)[3] or key != 0xffffffff or state:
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
