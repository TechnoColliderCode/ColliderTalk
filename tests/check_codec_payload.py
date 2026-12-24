"""Fail the build on empty audio, an unusable recorder or missing bot formats."""
import os
from pathlib import Path
import sys
import tempfile
import unittest


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    with tempfile.TemporaryDirectory() as profile:
        os.environ.update(APPDATA=profile, COLLIDERTALK_PROFILE_ROOT=profile, QT_QPA_PLATFORM="offscreen",
                          COLLIDER_CHECK_EXE="packaged", COLLIDERTALK_INDEPENDENT="1")
        os.environ.pop("IMAGEIO_FFMPEG_EXE", None)
        suite = unittest.defaultTestLoader.loadTestsFromNames(
            ["test_redistribution", "test_recording_codecs"])
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        sys.exit(not result.wasSuccessful())
