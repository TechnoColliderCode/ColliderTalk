"""Accessibility helpers for screen reader support (NVDA, JAWS, VoiceOver)."""

from PySide6.QtCore import QTimer, QCoreApplication, Qt, QEvent
from PySide6.QtGui import QKeyEvent, QPainter, QColor
from PySide6.QtWidgets import QApplication, QLabel, QMenu

from .i18n import tr
from .style import BG_TERTIARY, BORDER, FOCUS_BLUE, TEXT, TEXT_DIM


_settings_store = None


_MENU_STYLE = f"""
QMenu {{
    background: {BG_TERTIARY};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 28px 6px 12px;
    border-radius: 6px;
    background: transparent;
}}
QMenu::item:selected {{
    background: {FOCUS_BLUE};
    color: #000;
    font-weight: bold;
}}
QMenu::item:disabled {{
    color: {TEXT_DIM};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 8px;
}}
"""


class AccessibleMenu(QMenu):
    """QMenu with fully announced keyboard navigation.

    Tab/Shift+Tab act like Down/Up (wrapping around), arrows move between
    items, Home/End jump to the ends. Every movement is spoken through the
    live region ("2 of 6: Message"), so the menu stays usable even when a
    screen reader fails to track Qt's own menu highlight.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._nav_idx = -1
        self.setStyleSheet(_MENU_STYLE)

    def _navigable_actions(self):
        return [a for a in self.actions() if a.isVisible() and not a.isSeparator()]

    def _describe(self, action, index, total):
        state = "" if action.isEnabled() else tr(None, " (unavailable)")
        return f"{tr(None, '{index} of {total}', index=index + 1, total=total)}: {action.text()}{state}"

    def _focus_index(self, step):
        acts = self._navigable_actions()
        if not acts:
            return
        # Our own index is the source of truth: Qt's activeAction goes stale
        # for submenu entries (we deliberately skip setActiveAction there)
        # and for disabled entries (Qt refuses to highlight them).
        idx = self._nav_idx if 0 <= self._nav_idx < len(acts) else -1
        if idx < 0:
            cur = self.activeAction()
            if cur is not None:
                try:
                    idx = acts.index(cur)
                except ValueError:
                    idx = -1
        if not (0 <= idx < len(acts)):
            idx = 0 if step > 0 else len(acts) - 1
        idx = (idx + step) % len(acts)
        self._apply_focus(acts, idx)

    def _apply_focus(self, acts, idx):
        prev = self.activeAction()
        if prev is not None and prev.menu() is not None and prev.menu().isVisible():
            prev.menu().hide()
        target = acts[idx]
        self._nav_idx = idx
        # Leaf rows use Qt's native selected style (blue via stylesheet).
        # Submenu and disabled rows can't be highlighted that way (Qt
        # auto-opens submenus / refuses greyed ones), so paintEvent draws
        # the blue bar for them instead.
        if target.menu() is None:
            self.setActiveAction(target)
        self.update()
        # Ordinary rows get focus natively and the screen reader reads them.
        # Submenu and disabled rows can't be highlighted by Qt, so they
        # would be silent: speak those ourselves.
        if target.menu() is not None or not target.isEnabled():
            announce(self._describe(target, idx, len(acts)), delay_ms=0)

    def paintEvent(self, event):
        super().paintEvent(event)
        target = self._current_action()
        if target is None:
            return
        if target.menu() is None and target.isEnabled():
            return  # native :selected style already covers this row
        painter = QPainter(self)
        rect = self.actionGeometry(target).adjusted(2, 1, -2, -1)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(FOCUS_BLUE))
        painter.drawRoundedRect(rect, 6, 6)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#000000"))
        label = target.text() + ("  ▸" if target.menu() is not None else "")
        painter.drawText(rect.adjusted(12, 0, -10, 0),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         label)
        painter.end()

    def _open_submenu_of(self, action):
        sub = action.menu()
        if sub is None:
            return False
        pt = self.actionGeometry(action).topRight()
        sub.popup(self.mapToGlobal(pt))
        return True

    def _move(self, step):
        self._focus_index(step)

    def _jump(self, idx):
        acts = self._navigable_actions()
        if not acts:
            return
        self._apply_focus(acts, max(0, min(idx, len(acts) - 1)))

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._initial_focus_and_announce)

    def _initial_focus_and_announce(self):
        acts = self._navigable_actions()
        if not acts:
            return
        cur = self.activeAction()
        if cur is not None and cur in acts:
            idx = acts.index(cur)
            self._nav_idx = idx
        else:
            first_enabled = next((a for a in acts if a.isEnabled()), acts[0])
            idx = acts.index(first_enabled)
        self._apply_focus(acts, idx)

    def _current_action(self):
        acts = self._navigable_actions()
        if not acts or not (0 <= self._nav_idx < len(acts)):
            return None
        return acts[self._nav_idx]

    def keyPressEvent(self, event):
        key = event.key()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Tab or key == Qt.Key.Key_Backtab:
            self._move(-1 if (key == Qt.Key.Key_Backtab or shift) else 1)
            event.accept()
            return
        if key == Qt.Key.Key_Down:
            self._move(1)
            event.accept()
            return
        if key == Qt.Key.Key_Up:
            self._move(-1)
            event.accept()
            return
        if key == Qt.Key.Key_Home:
            self._jump(0)
            event.accept()
            return
        if key == Qt.Key.Key_End:
            self._jump(-1)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
                   Qt.Key.Key_Right):
            target = self._current_action()
            if target is not None and target.menu() is not None and target.isEnabled():
                event.accept()
                self._open_submenu_of(target)
                return
        super().keyPressEvent(event)


def set_settings_store(store):
    """Give the helpers access to settings (for the text-to-speech switch)."""
    global _settings_store
    _settings_store = store


def tts_events_enabled():
    try:
        return bool(_settings_store is not None and _settings_store.get("tts", False))
    except Exception:
        return False


def announce(text, interrupt=False, delay_ms=150):
    """Speak feedback for something the user just did (always on).

    A short delay lets the screen reader finish reading any focus change
    first, so this is not cut off by it.
    """
    from . import speech
    text = str(text or "").strip()
    if not text:
        return
    if delay_ms and QCoreApplication.instance() is not None:
        QTimer.singleShot(int(delay_ms), lambda: speech.speak(text, interrupt))
    else:
        speech.speak(text, interrupt)


def speak_event(text):
    """Speak an incoming event (message, join, leave...) when the user has
    turned on Settings > Enable Text-To-Speech Events. Works in the
    background with NVDA, like TeamTalk."""
    if tts_events_enabled():
        announce(text, delay_ms=0)


def make_text_view_navigable(view, name=None, description=None):
    """Let screen reader users read a read-only QTextEdit with the keyboard.

    A read-only QTextEdit has no keyboard caret by default, so the arrow
    keys only scroll and NVDA cannot move by character, word or line. This
    gives it a caret (like TeamTalk's history), keeps Tab moving to the next
    control, and names the view.
    """
    view.setReadOnly(True)
    view.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByKeyboard
        | Qt.TextInteractionFlag.TextSelectableByMouse
        | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
        | Qt.TextInteractionFlag.LinksAccessibleByMouse)
    view.setTabChangesFocus(True)
    view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    if name:
        view.setAccessibleName(name)
    if description:
        view.setAccessibleDescription(description)


def append_line_keep_caret(view, html):
    """Append a line to a read-only view without moving the reader's caret.

    Follow new messages only while the reader is outside the view and
    has left the caret at the end. Keep selections and scroll position.
    """
    from PySide6.QtGui import QTextCursor
    cursor = view.textCursor()
    follow = not view.hasFocus() and cursor.atEnd() and not cursor.hasSelection()
    bar = view.verticalScrollBar()
    scroll = bar.value()
    at_bottom = scroll >= bar.maximum() - 4
    saved = (cursor.anchor(), cursor.position())
    end = QTextCursor(view.document())
    end.movePosition(QTextCursor.MoveOperation.End)
    if not view.document().isEmpty():
        end.insertBlock()
    end.insertHtml(html)
    if follow:
        cursor.movePosition(QTextCursor.MoveOperation.End)
        view.setTextCursor(cursor)
    else:
        restore = QTextCursor(view.document())
        restore.setPosition(saved[0])
        restore.setPosition(saved[1], QTextCursor.MoveMode.KeepAnchor)
        view.setTextCursor(restore)
    bar.setValue(bar.maximum() if follow and at_bottom else scroll)
