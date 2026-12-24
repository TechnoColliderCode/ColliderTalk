"""Start the real desktop entry point with an isolated profile and verify UI semantics."""
import os
from pathlib import Path
import sys
import tempfile
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory() as profile:
        os.environ["COLLIDERTALK_PROFILE_ROOT"] = profile
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        import independent
        from PySide6.QtCore import QTimer
        from PySide6.QtGui import QAccessible
        from PySide6.QtWidgets import QApplication
        from backend.platforms.runtime import reader_backend
        from independent_client import library_path
        from independent_session import IndependentSession
        from ui import main_window
        from ui.speech import reader_name

        with IndependentSession(library_path()):
            pass
        import prism
        assert hasattr(prism.BackendId, reader_backend()[0]), "Missing platform reader backend"
        assert reader_name() == reader_backend()[1]

        original = main_window.MainWindow

        class CheckedWindow(original):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                QTimer.singleShot(0, self.check)

            def check(self):
                result = 0
                try:
                    assert self.isVisible()
                    assert self.independent
                    assert self.client is None
                    for widget, label in ((self.home_page.servers_btn, "Servers"),
                                          (self.home_page.dms_btn, "Direct Messages"),
                                          (self.home_page.server_list, "Saved Servers")):
                        accessible = QAccessible.queryAccessibleInterface(widget)
                        assert accessible.text(QAccessible.Text.Name) == label
                    self.stack.setCurrentWidget(self.server_page)
                    table = self.server_page.chat_panel.files_table
                    assert QAccessible.queryAccessibleInterface(table).role() == QAccessible.Role.Table
                    assert not table.tabKeyNavigation()
                    self.stack.setCurrentWidget(self.settings_page)
                    assert self.settings_page.isVisible()
                    print(f"Desktop entry point, native ABI, {reader_name()} binding and UI semantics verified.")
                except Exception:
                    traceback.print_exc()
                    result = 1
                finally:
                    self.close()
                    QApplication.instance().exit(result)

        main_window.MainWindow = CheckedWindow
        return independent.main()


if __name__ == "__main__":
    sys.exit(main())
