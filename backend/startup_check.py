"""Offscreen entry point validation with a disposable profile and no hardware capture."""
import sys
import traceback

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAccessible

from backend.platforms.runtime import reader_backend


def run(app, window_type):
    from independent_client import library_path
    from independent_session import IndependentSession
    from ui.speech import reader_name
    import av
    import prism

    with IndependentSession(library_path()):
        pass
    assert hasattr(prism.BackendId, reader_backend()[0]), "Missing platform reader backend"
    assert reader_name() == reader_backend()[1]
    assert {"vp8", "libvpx", "ffv1", "pcm_s16le"} <= av.codecs_available
    assert not {"h264", "hevc", "aac", "av1", "vp9"} & av.codecs_available, "Unexpected media decoder"
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        from PySide6.QtCore import QCameraPermission, QMicrophonePermission, Qt, qInstallMessageHandler
        diagnostics = []
        previous = qInstallMessageHandler(lambda kind, context, message: diagnostics.append(message))
        try:
            for permission in (QCameraPermission(), QMicrophonePermission()):
                assert app.checkPermission(permission) in tuple(Qt.PermissionStatus)
        finally:
            qInstallMessageHandler(previous)
        assert not any("could not find permission plugin" in item.lower() or
                       "usage description" in item.lower() for item in diagnostics), diagnostics
        print("Bundled macOS camera and microphone permission backends checked without requesting access.")
    window = window_type(independent=True)
    window.show()

    def check():
        result = 0
        try:
            assert window.isVisible() and window.independent and window.client is None
            for widget, label in ((window.home_page.servers_btn, "Servers"),
                                  (window.home_page.dms_btn, "Direct Messages"),
                                  (window.home_page.server_list, "Saved Servers")):
                accessible = QAccessible.queryAccessibleInterface(widget)
                assert accessible.text(QAccessible.Text.Name) == label
            window.stack.setCurrentWidget(window.server_page)
            table = window.server_page.chat_panel.files_table
            assert QAccessible.queryAccessibleInterface(table).role() == QAccessible.Role.Table
            assert not table.tabKeyNavigation()
            window.stack.setCurrentWidget(window.settings_page)
            assert window.settings_page.isVisible()
            if sys.stdout:
                print(f"Desktop entry point, native ABI, restricted media, {reader_name()} binding and UI semantics verified.")
        except Exception:
            traceback.print_exc()
            result = 1
        finally:
            window.close()
            app.exit(result)

    QTimer.singleShot(0, check)
    return app.exec()
