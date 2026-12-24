"""Send private notifications to the active platform screen reader or Qt accessibility."""

import os
from threading import local

from backend.platforms.runtime import reader_backend, target

_state = local()


def _reader():
    # Each thread needs its own backend. Never select a generic TTS engine
    # automatically, since notifications can contain private messages.
    try:
        if getattr(_state, "reader", None) is None:
            import prism
            backend_id = getattr(prism.BackendId, reader_backend()[0])
            _state.reader = prism.Context().create(backend_id)
        if _state.reader.features.is_supported_at_runtime:
            return _state.reader
    except Exception:
        pass
    # The reader may have exited. Retry on the next announcement.
    _state.reader = None
    return None


def reader_running():
    return os.environ.get("QT_QPA_PLATFORM") != "offscreen" and _reader() is not None


def nvda_running():
    return target() == "windows" and reader_running()


def reader_name():
    return reader_backend()[1]


def _speak_reader(text, interrupt):
    reader = _reader()
    if reader is None:
        return False
    try:
        reader.output(text, interrupt=interrupt)
        return True
    except Exception:
        _state.reader = None
        return False


def _speak_qt(text, interrupt):
    try:
        from PySide6 import QtGui
        from PySide6.QtGui import QAccessible
        from PySide6.QtWidgets import QApplication
        event_cls = getattr(QtGui, "QAccessibleAnnouncementEvent", None)
        if event_cls is None:
            return False
        app = QApplication.instance()
        if app is None:
            return False
        target = app.focusWidget() or app.activeWindow()
        if target is None:
            return False
        event = event_cls(target, text)
        try:
            politeness = QAccessible.AnnouncementPoliteness
            event.setPoliteness(politeness.Assertive if interrupt else politeness.Polite)
        except Exception:
            pass
        QAccessible.updateAccessibility(event)
        return True
    except Exception:
        return False


def speak(text, interrupt=False):
    """Speak `text` now. Returns True if the notification was submitted."""
    text = str(text or "").strip()
    if not text or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return False
    return _speak_reader(text, interrupt) or _speak_qt(text, interrupt)
