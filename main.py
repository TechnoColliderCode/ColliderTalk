"""ColliderTalk — TeamTalk5 voice, video and text client."""

import sys
import os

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

from PySide6.QtWidgets import QApplication, QMessageBox
from ui.style import MAIN_STYLESHEET
import config
import TeamTalk5


def main():
    registration = config.register_sdk(TeamTalk5)
    from ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setStyleSheet(MAIN_STYLESHEET)
    app.setApplicationName("ColliderTalk")
    app.setApplicationVersion(config.APP_VERSION)
    if registration is False:
        QMessageBox.warning(None, "TeamTalk SDK registration", config.SDK_STATUS)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
