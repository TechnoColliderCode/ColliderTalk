"""Offline wheel comparison fixtures. No native binaries run."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from installer import verify_media


class MediaProvenance(unittest.TestCase):
    def test_wheel_and_payload_must_match(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "build/media-wheels/fixture.whl"
        path.parent.mkdir(parents=True)
        app = root / "app"
        dll = app / "av.libs/avutil-test.dll"
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b"synthetic data")
        with zipfile.ZipFile(path, "w") as archive:
            archive.write(dll, "av.libs/avutil-test.dll")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.enterContext(patch.object(verify_media, "ROOT", root))
        self.enterContext(patch.object(verify_media, "WHEELS", {path.name: digest}))
        self.assertEqual(len(verify_media.verify(app)), 1)
        dll.write_bytes(b"changed file")
        with self.assertRaisesRegex(ValueError, "different packaged"):
            verify_media.verify(app)
        dll.write_bytes(b"synthetic data")
        (dll.parent / "extra.dll").write_bytes(b"extra file")
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            verify_media.verify(app)
        path.write_bytes(b"changed wheel")
        with self.assertRaisesRegex(ValueError, "incorrect wheel"):
            verify_media.verify(app)
