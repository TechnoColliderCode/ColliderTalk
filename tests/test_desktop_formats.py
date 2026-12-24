"""Synthetic TeamTalk desktop fields, without any desktop capture."""
from pathlib import Path
import struct
import sys
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from independent_desktop import Viewer
from independent_video import field


def start(width, fmt, count=1):
    return field(1, struct.pack("<BHHBHH", 1, width, 1, fmt, 0, count))


def block(number, data):
    payload = zlib.compress(data)
    return field(3, (number | len(payload) << 12).to_bytes(3, "little")) + field(4, payload)


class DesktopFormats(unittest.TestCase):
    def test_bitmap_conversions(self):
        for fmt, raw, expected in (
                (1, bytes([0, 51, 216]), bytes.fromhex("000000ff 336699ff ffffffff")),
                (2, struct.pack("<HH", 0x7c00, 0x3e0), bytes.fromhex("0000f8ff 00f800ff")),
                (3, b"abc", b"abc\xff"), (4, b"abcd", b"abcd")):
            with self.subTest(fmt=fmt):
                viewer = Viewer()
                viewer.receive(2, 11, start(len(raw)//fmt, fmt) + block(0, raw))
                self.assertEqual(viewer.presentation()["data"], expected)

    def test_reference_before_source_and_incremental_edge(self):
        viewer = Viewer()
        # Copy block 0 to 1 and to range 2 through 3, with the source arriving last.
        refs = field(7, bytes.fromhex("001000ff0f")) + field(8, bytes.fromhex("0020000300"))
        viewer.receive(2, 10, start(341, 3, 2) + refs + block(4, b"xyz"))
        self.assertEqual(viewer.seq, 1)
        last = field(2, struct.pack("<BHH", 1, 1, 2)) + block(0, b"abc" * 85)
        viewer.receive(2, 10, last)
        viewer.receive(2, 10, last)
        self.assertEqual(viewer.seq, 5)
        self.assertEqual(viewer.presentation()["data"], b"abc\xff"*340 + b"xyz\xff")
        viewer.receive(2, 11, field(2, struct.pack("<BHH", 1, 0, 1)) + block(4, b"def"))
        self.assertEqual(viewer.presentation()["data"], b"abc\xff"*340 + b"def\xff")

    def test_bad_references_and_oversize_data(self):
        for payload in (field(7, b"\0"), field(7, bytes.fromhex("001000")),
                        field(8, bytes.fromhex("001000ff0f")), block(0, bytes(52*4))):
            viewer = Viewer()
            with self.assertRaises(ValueError):
                viewer.receive(2, 1, start(102, 4) + payload)
            self.assertFalse(viewer.seen)
