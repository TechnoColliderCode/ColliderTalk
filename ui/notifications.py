"""In-app notifications for ColliderTalk.

Shows a small banner inside the app window (for example when a monitor
receives a direct message). No external service or tray icon is used.
"""

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QPushButton, QLabel, QHBoxLayout, QVBoxLayout, QDialog


class InAppNotification(QPushButton):
    """Clickable banner that opens a conversation and can be dismissed."""

    dismissed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("inAppNotification")
        self.setFixedSize(360, 68)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(
            "QPushButton#inAppNotification { background: #1f2c34; border: 1px solid #0a84ff; "
            "border-radius: 12px; padding: 0; text-align: left; }"
            "QPushButton#inAppNotification:hover { background: #263640; }"
            "QPushButton#inAppNotification:focus { border: 2px solid #ffffff; }"
            "QPushButton#notifClose { background: transparent; border: none; color: #8696a0; "
            "font-size: 18px; font-weight: bold; padding: 0; }"
            "QPushButton#notifClose:hover { color: #ffffff; }")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 8, 10)
        layout.setSpacing(10)

        self.badge = QLabel(self)
        self.badge.setFixedSize(40, 40)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setStyleSheet(
            "background: #0a84ff; color: #ffffff; border-radius: 20px; "
            "font-weight: bold; font-size: 16px;")
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)

        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.setContentsMargins(0, 0, 0, 0)
        self.title_label = QLabel(self)
        self.title_label.setFixedWidth(250)
        self.title_label.setStyleSheet(
            "background: transparent; color: #ffffff; font-weight: bold; font-size: 13px;")
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.body_label = QLabel(self)
        self.body_label.setFixedWidth(250)
        self.body_label.setStyleSheet(
            "background: transparent; color: #cfd8dc; font-size: 12px;")
        self.body_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        texts.addWidget(self.title_label)
        texts.addWidget(self.body_label)
        layout.addLayout(texts, 1)

        self.close_btn = QPushButton("\u00d7", self)
        self.close_btn.setObjectName("notifClose")
        self.close_btn.setFixedSize(24, 24)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.close_btn.clicked.connect(self.dismiss)
        layout.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self.hide()

    def show_message(self, title, body, badge_text="", accessible_name="",
                     dismiss_label="Dismiss notification", duration_ms=10000):
        text = str(body or "").strip()
        title_text = str(title or "")
        title_metrics = QFontMetrics(self.title_label.font())
        body_metrics = QFontMetrics(self.body_label.font())
        self.title_label.setText(title_metrics.elidedText(
            title_text, Qt.TextElideMode.ElideRight, 248))
        self.body_label.setText(body_metrics.elidedText(
            text, Qt.TextElideMode.ElideRight, 248))
        self.badge.setText((str(badge_text or "?").strip() or "?")[:1].upper())
        self.close_btn.setAccessibleName(dismiss_label)
        self.close_btn.setToolTip(dismiss_label)
        self.setAccessibleName(accessible_name or title_text)
        self.setAccessibleDescription(
            "Activate to open the chat. Use the close button to dismiss this notification.")
        self._timer.start(int(duration_ms))
        self.show()
        self.raise_()

    def dismiss(self):
        self._timer.stop()
        if self.isVisible():
            self.hide()
        self.dismissed.emit()


class ReconnectDialog(QDialog):
    """Small window shown while ColliderTalk tries to reconnect."""

    cancelled = Signal()

    def __init__(self, parent=None, title="", message="", cancel_text="Cancel",
                 accessible_description=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setModal(False)
        self.setStyleSheet(
            "QDialog { background: #1f2c34; }"
            "QLabel#reconnectMessage { color: #ffffff; font-size: 14px; }"
            "QPushButton#reconnectCancel { background: #ff4d4d; color: #ffffff; "
            "border: none; border-radius: 8px; padding: 8px 18px; font-weight: bold; }"
            "QPushButton#reconnectCancel:hover { background: #ff6666; }"
            "QPushButton#reconnectCancel:focus { border: 2px solid #ffffff; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(16)

        self.message_label = QLabel(message, self)
        self.message_label.setObjectName("reconnectMessage")
        self.message_label.setWordWrap(True)
        self.message_label.setMaximumWidth(440)
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.message_label)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addStretch(1)
        self.cancel_btn = QPushButton(cancel_text, self)
        self.cancel_btn.setObjectName("reconnectCancel")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.cancel_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self._on_cancel)
        buttons.addWidget(self.cancel_btn)
        layout.addLayout(buttons)

        self.setAccessibleName(title or message)
        self.setAccessibleDescription(accessible_description or message)
        self.message_label.setAccessibleName(message)
        self.cancel_btn.setAccessibleName(cancel_text)
        self.cancel_btn.setAccessibleDescription(cancel_text)

    def _on_cancel(self):
        self.hide()
        self.cancelled.emit()

    def reject(self):
        self._on_cancel()
