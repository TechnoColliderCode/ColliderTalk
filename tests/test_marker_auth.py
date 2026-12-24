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
        self.assertTrue(self.signer.verify_owner(self.grant.identity.code))
        self.proof = unpack(self.signer.proof(7, 4, 15, 32))[1]
        self.mark = struct.pack("<BBHHII", 7, 4, 15, 32, 0xffffffff, 0)

    def test_marker_requires_both_parts_and_cannot_repeat(self):
        self.assertIsNone(self.grant.match(self.mark))
        self.assertEqual(self.grant.match(self.proof, proof=True), self.mark)
        self.assertIsNone(self.grant.match(self.proof, proof=True))
        self.assertIsNone(self.grant.match(self.mark))
        self.assertFalse(self.signer.challenge(self.invitation, *self.ids))

    def test_untrusted_sharer_cannot_get_signed_markers(self):
        signer = MarkerSigner()
        grant = MarkerGrant(signer.code, *self.ids)
        invitation = unpack(grant.challenge)[1]
        for offset in (10, len(invitation) - 1):
            changed = bytearray(invitation)
            changed[offset] ^= 1
            self.assertFalse(signer.challenge(bytes(changed), *self.ids))
        self.assertTrue(signer.challenge(invitation, *self.ids))
        self.assertFalse(signer.verify_owner(self.grant.identity.code))
        self.assertIsNone(signer.proof(7, 4, 15, 32))
        self.assertTrue(signer.verify_owner(grant.identity.code))
        self.assertIsNotNone(signer.proof(7, 4, 15, 32))

    def test_signed_receipts_and_revocation(self):
        self.grant.match(self.mark)
        self.assertEqual(self.grant.match(self.proof, proof=True), self.mark)
        receipt = unpack(self.grant.receipt(4))[1]
        self.assertTrue(self.signer.receipt(receipt, 4))
        self.assertFalse(self.signer.receipt(receipt, 5))
        self.assertFalse(self.signer.receipt(receipt[:-1] + bytes([receipt[-1] ^ 1]), 4))
        self.assertFalse(self.signer.end(receipt[2:]))
        self.assertFalse(self.signer.end(self.grant.context))
        self.assertFalse(self.signer.end())
        self.assertIsNotNone(self.signer.proof(7, 5, 15, 32))
        self.assertFalse(self.signer.receipt(receipt, 4))
        self.assertTrue(self.signer.end(unpack(self.grant.end_notice)[1]))
        self.assertIsNone(self.signer.proof(7, 6, 15, 32))

    def test_end_is_idempotent_and_scoped_to_one_grant(self):
        tag, context = unpack(self.grant.end_notice)
        self.assertEqual(tag, "end")
        self.assertTrue(self.signer.end(context))
        self.assertFalse(self.signer.end(context))
        self.assertIsNone(self.signer.proof(7, 5, 10, 5))
        self.assertFalse(self.signer.challenge(self.invitation, *self.ids))
        new = MarkerGrant(self.signer.code, *self.ids)
        self.assertTrue(self.signer.challenge(unpack(new.challenge)[1], *self.ids))
        self.assertFalse(self.signer.end(context))
        self.assertFalse(self.signer.verified)
        self.assertTrue(self.signer.verify_owner(new.identity.code))
        self.assertIsNotNone(self.signer.proof(7, 6, 10, 5))

    def test_revocation_discards_pending_marker_before_flush(self):
        import sys
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "backend"), *sys.path]):
            from independent_media import Media

        client = Mock(my_channel_id=5)
        client.my_account_info.return_value = {"user_type": 2}
        media = Media(client)
        view = SimpleNamespace(session=7, signer=self.signer, updated=0, presentation=lambda: {"data": b"test"},
                               surface=SimpleNamespace(width=100, height=100))
        media.desktop.views[10] = view
        session = Mock(channel_id=5)
        with patch("independent_desktop.time.monotonic", return_value=self.signer.deadline - 59):
            view.updated = self.signer.deadline - 59
            self.assertTrue(media.desktop.point(10, view, 15, 32))
            media.desktop.end_viewer_grant(10, view, unpack(self.grant.end_notice)[1])
            self.assertIsNone(media.desktop.awaiting)
            media.flush(session)
            session.desktop_input_packet.assert_not_called()

    def test_changed_coordinates_key_or_signature(self):
        def changed(data, index):
            return data[:index] + bytes([data[index] ^ 1]) + data[index+1:]

        for proof, mark in [(changed(self.proof, i), self.mark) for i in (0, 32, 34, 97)] + [
                (self.proof, changed(self.mark, i)) for i in (2, 4, 6, 10)]:
            # Each case starts with empty queues for the same grant.
            grant = copy.copy(self.grant)
            grant.marks, grant.proofs = {}, {}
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
