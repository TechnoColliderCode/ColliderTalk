"""Speak text through the user's screen reader.

Order of preference:

1. NVDA, through NV Access's Controller Client (backend/nvdaControllerClient.dll,
   LGPL 2.1). This works even while ColliderTalk is in the background, which
   is what TeamTalk's text-to-speech events do. Text is also flashed on a
   braille display.
2. A UI Automation notification (Qt's QAccessibleAnnouncementEvent, Qt 6.8+).
   Narrator, JAWS and NVDA read these while ColliderTalk is the active window.

Qt has no "live region" support on Windows, so updating a hidden label (what
ColliderTalk did before) is never passed to a screen reader.
"""

import ctypes
import os
import sys

_DLL_NAME = "nvdaControllerClient.dll"
_nvda = None
_nvda_loaded = False


def _candidate_dirs():
    here = os.path.dirname(os.path.abspath(__file__))
    dirs = [os.path.join(here, "..", "backend")]
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", "")
        if base:
            dirs += [os.path.join(base, "backend"), base]
        dirs.append(os.path.dirname(sys.executable))
    return dirs


def _load_nvda():
    global _nvda, _nvda_loaded
    if _nvda_loaded:
        return _nvda
    _nvda_loaded = True
    if os.name != "nt":
        return None
    for d in _candidate_dirs():
        path = os.path.normpath(os.path.join(d, _DLL_NAME))
        if not os.path.exists(path):
            continue
        try:
            lib = ctypes.WinDLL(path)
            lib.nvdaController_testIfRunning.restype = ctypes.c_ulong
            lib.nvdaController_speakText.argtypes = [ctypes.c_wchar_p]
            lib.nvdaController_speakText.restype = ctypes.c_ulong
            lib.nvdaController_cancelSpeech.restype = ctypes.c_ulong
            lib.nvdaController_brailleMessage.argtypes = [ctypes.c_wchar_p]
            lib.nvdaController_brailleMessage.restype = ctypes.c_ulong
            _nvda = lib
            break
        except Exception:
            continue
    return _nvda


def nvda_running():
    lib = _load_nvda()
    if lib is None:
        return False
    try:
        return lib.nvdaController_testIfRunning() == 0
    except Exception:
        return False


def _speak_nvda(text, interrupt):
    lib = _load_nvda()
    if lib is None:
        return False
    try:
        if lib.nvdaController_testIfRunning() != 0:
            return False
        if interrupt:
            lib.nvdaController_cancelSpeech()
        ok = lib.nvdaController_speakText(text) == 0
        try:
            lib.nvdaController_brailleMessage(text)
        except Exception:
            pass
        return ok
    except Exception:
        return False


def _speak_uia(text, interrupt):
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
    """Speak `text` now. Returns True if a screen reader was reached."""
    text = str(text or "").strip()
    if not text:
        return False
    return _speak_nvda(text, interrupt) or _speak_uia(text, interrupt)
