"""ColliderTalk — TeamTalk5 voice, video and text client."""

import sys
import os
import ctypes

if getattr(sys, 'frozen', False):
    APP_DIR = sys._MEIPASS
    EXE_DIR = os.path.dirname(sys.executable)
    for d in [EXE_DIR, APP_DIR, os.path.join(APP_DIR, "backend")]:
        try:
            os.add_dll_directory(d)
        except Exception:
            pass
    os.environ["PATH"] = ";".join([d for d in [EXE_DIR, APP_DIR, os.path.join(APP_DIR, "backend"), os.environ.get("PATH", "")] if d])
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

os.chdir(APP_DIR if not getattr(sys, 'frozen', False) else os.path.dirname(sys.executable))
sys.path.insert(0, os.path.join(APP_DIR, "backend"))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from ui.style import MAIN_STYLESHEET
from ui.main_window import MainWindow

from backend.config import TEAMTALK_REG_NAME, TEAMTALK_REG_KEY


def main():
    # Apply the BearWare SDK license *before* any TeamTalk instance is created.
    # Without this the bundled DLL runs in 30-day trial mode.
    if TEAMTALK_REG_NAME and TEAMTALK_REG_KEY:
        try:
            from TeamTalk5 import setLicense
            setLicense(TEAMTALK_REG_NAME, TEAMTALK_REG_KEY)
        except Exception as exc:
            print(f"[License] Failed to set TeamTalk SDK license: {exc}")

    app = QApplication(sys.argv)
    app.setStyleSheet(MAIN_STYLESHEET)
    app.setApplicationName("ColliderTalk")
    app.setApplicationVersion("1.0.0")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
