"""Run the independent transport and Qt suite without loading TeamTalk5.dll."""
import os
import sys
import tempfile
import unittest
from pathlib import Path


def guard(event, args):
    if event == "ctypes.dlopen" and args[0]:
        if Path(os.fsdecode(args[0])).name.casefold() in ("teamtalk5", "teamtalk5.dll"):
            raise RuntimeError("The native BearWare client is disabled for this test run")


if __name__ == "__main__":
    sys.addaudithook(guard)
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    with tempfile.TemporaryDirectory() as profile:
        os.environ["APPDATA"] = profile
        os.environ["COLLIDERTALK_PROFILE_ROOT"] = profile
        suite = unittest.defaultTestLoader.discover(str(root / "tests"))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        sys.exit(not result.wasSuccessful())
