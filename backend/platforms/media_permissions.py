"""Request macOS media access in response to an explicit local action."""
import sys

from PySide6.QtCore import QCameraPermission, QCoreApplication, QMicrophonePermission, Qt

from .runtime import target


_pending = set()


def allowed(kind, notice):
    if target() != "macos":
        return True
    if not getattr(sys, "frozen", False):
        notice(f"Open the ColliderTalk macOS app bundle to authorize the {kind}.")
        return False
    app = QCoreApplication.instance()
    if app is None:
        return False
    permission = QMicrophonePermission() if kind == "microphone" else QCameraPermission()
    status = app.checkPermission(permission)
    if status == Qt.PermissionStatus.Granted:
        return True
    if status == Qt.PermissionStatus.Denied:
        notice(f"{kind.capitalize()} access is denied. Allow ColliderTalk in macOS System Settings, Privacy & Security.")
        return False
    if kind in _pending:
        notice(f"Waiting for macOS {kind} permission.")
        return False

    def completed(result):
        _pending.discard(kind)
        if result.status() == Qt.PermissionStatus.Granted:
            notice(f"{kind.capitalize()} permission granted. Enable the {kind} again when you are ready.")
        else:
            notice(f"{kind.capitalize()} permission denied. Allow ColliderTalk in macOS System Settings, Privacy & Security.")

    _pending.add(kind)
    notice(f"Requesting macOS {kind} permission. The {kind} remains off.")
    try:
        app.requestPermission(permission, app, completed)
    except (RuntimeError, TypeError):
        _pending.discard(kind)
        notice(f"Could not request {kind} permission. Check macOS System Settings, Privacy & Security.")
    return False
