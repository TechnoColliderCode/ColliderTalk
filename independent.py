"""Separate entry point for the independent client. Never fall back to the vendor SDK."""

import os
import sys
import tempfile
from pathlib import Path

VOICE_CHECK = sys.argv[1:] == ["--loopback-voice-check"]
if VOICE_CHECK:
    # Never read saved accounts, start monitors, or open hardware during this check.
    _profile = tempfile.TemporaryDirectory()
    os.environ["APPDATA"] = _profile.name
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
os.environ["COLLIDERTALK_INDEPENDENT"] = "1"
if os.name == "nt":
    os.environ["QT_MEDIA_BACKEND"] = "windows"
sys.path.insert(0, str(ROOT / "backend"))
# Fail before loading native code if an optional feature imports the legacy backend.
for module in ("TeamTalk5", "backend.TeamTalk5", "teamtalk_client", "backend.teamtalk_client"):
    sys.modules[module] = None

from PySide6.QtWidgets import QApplication, QMessageBox
import config
from ui.style import MAIN_STYLESHEET
from ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(MAIN_STYLESHEET)
    app.setApplicationName("ColliderTalk Independent")
    app.setApplicationVersion(config.APP_VERSION)
    config.SDK_STATUS = "Independent transport. No TeamTalk client SDK loaded."
    from independent_client import library_path
    if not library_path().is_file():
        QMessageBox.critical(None, "Missing transport", "Build collider_transport.dll before starting this preview.")
        return 1
    if VOICE_CHECK:
        from voice_check import run
        return run(app, MainWindow)
    window = MainWindow(independent=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
