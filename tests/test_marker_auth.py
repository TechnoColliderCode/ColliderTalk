"""Synthetic key and preview marker checks. No input devices or sockets."""
import copy
import struct
import unittest
from unittest.mock import patch

from backend.marker_auth import MarkerGrant, MarkerSigner, unpack


class MarkerAuthentication(unittest.TestCase):
    def setUp(self):
        self.signer = MarkerSigner()
        self.ids = (5, 10, 12, 7)
        self.grant = MarkerGrant(self.signer.code, *self.ids)
        self.invitation = unpack(self.grant.challenge)[1]
        self.assertTrue(self.signer.challenge(self.invitation, *self.ids))
        self.proof = unpack(self.signer.proof(7, 4, 15, 32))[1]
        self.mark = struct.pack("<BBHHII", 7, 4, 15, 32, 0xffffffff, 0)

    def test_marker_requires_both_parts_and_cannot_repeat(self):
        self.assertIsNone(self.grant.match(self.mark))
        self.assertEqual(self.grant.match(self.proof, proof=True), self.mark)
        self.assertIsNone(self.grant.match(self.proof, proof=True))
        self.assertIsNone(self.grant.match(self.mark))
        self.assertFalse(self.signer.challenge(self.invitation, *self.ids))

    def test_changed_coordinates_key_or_signature(self):
        def changed(data, index):
            return data[:index] + bytes([data[index] ^ 1]) + data[index+1:]

        for proof, mark in [(changed(self.proof, i), self.mark) for i in (0, 32, 34, 97)] + [
                (self.proof, changed(self.mark, i)) for i in (2, 4, 6, 10)]:
            # Each case starts with empty queues for the same grant.
            grant = copy.deepcopy(self.grant)
            self.assertIsNone(grant.match(proof, proof=True))
            self.assertIsNone(grant.match(mark))
            self.assertEqual(grant.last, 0)

    def test_wrong_peer_session_or_new_grant(self):
        new = MarkerGrant(self.signer.code, *self.ids)
        self.assertIsNone(new.match(self.proof, proof=True))
        self.assertIsNone(new.match(self.mark))
        for index in range(4):
            ids = list(self.ids)
            ids[index] += 1
            self.assertFalse(self.signer.challenge(unpack(new.challenge)[1], *ids))
        self.assertFalse(MarkerSigner().challenge(self.invitation, *self.ids))

    def test_late_marker_and_expired_grant(self):
        with patch("backend.marker_auth.time.monotonic", return_value=self.grant.deadline - 30) as clock:
            self.assertIsNone(self.grant.match(self.proof, proof=True))
            clock.return_value += 3
            self.assertIsNone(self.grant.match(self.mark))
            clock.return_value = self.grant.deadline + 5
            self.assertIsNone(self.grant.match(self.proof, proof=True))
            self.assertIsNone(self.grant.match(self.mark))
            self.assertIsNone(self.signer.proof(7, 5, 15, 32))
