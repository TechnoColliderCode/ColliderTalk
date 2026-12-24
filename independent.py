"""Separate entry point for the independent client. Never fall back to the vendor SDK."""

import os
import sys
import tempfile
from pathlib import Path

VOICE_CHECK = sys.argv[1:] == ["--loopback-voice-check"]
STARTUP_CHECK = sys.argv[1:] == ["--desktop-startup-check"]
DIAGNOSTIC_CHECK = VOICE_CHECK or STARTUP_CHECK
if DIAGNOSTIC_CHECK:
    # Never read saved accounts, start monitors, or open hardware during this check.
    _profile = tempfile.TemporaryDirectory()
    os.environ["APPDATA"] = _profile.name
    os.environ["COLLIDERTALK_PROFILE_ROOT"] = _profile.name
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
os.environ["COLLIDERTALK_INDEPENDENT"] = "1"
if os.name == "nt":
    os.environ["QT_MEDIA_BACKEND"] = "windows"
sys.path.insert(0, str(ROOT / "backend"))
# Fail before loading native code if an optional feature imports the legacy backend.
for module in ("TeamTalk5", "backend.TeamTalk5", "teamtalk_client", "backend.teamtalk_client"):
    sys.modules[module] = None

def main():
    from PySide6.QtWidgets import QApplication, QMessageBox
    import config
    from ui.style import MAIN_STYLESHEET
    from ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setStyleSheet(MAIN_STYLESHEET)
    app.setApplicationName("ColliderTalk Independent")
    app.setApplicationVersion(config.APP_VERSION)
    config.SDK_STATUS = "Independent transport. No TeamTalk client SDK loaded."
    import sounds
    sounds.initialize_player(app)
    from independent_client import library_path
    if not library_path().is_file():
        message = f"Build the native transport before starting this preview. Missing {library_path().name}."
        if DIAGNOSTIC_CHECK:
            raise RuntimeError(message)
        QMessageBox.critical(None, "Missing transport", message)
        return 1
    if VOICE_CHECK:
        from voice_check import run
        return run(app, MainWindow)
    if STARTUP_CHECK:
        from startup_check import run
        return run(app, MainWindow)
    window = MainWindow(independent=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    if DIAGNOSTIC_CHECK:
        try:
            result = main()
        except Exception:
            import traceback
            diagnostic_log = os.environ.get("COLLIDER_CHECK_LOG")
            if diagnostic_log:
                with open(diagnostic_log, "w", encoding="utf-8") as report:
                    traceback.print_exc(file=report)
            elif sys.stderr is not None:
                traceback.print_exc()
            result = 99
        sys.exit(result)
    sys.exit(main())
