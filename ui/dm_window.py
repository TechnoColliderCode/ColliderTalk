"""Direct Message window — opens as a separate window per user."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit,
    QLineEdit, QPushButton, QFrame
)
from PySide6.QtCore import Qt

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, ACCENT_DIM, TEXT, TEXT_DIM, BORDER
from .i18n import tr
from .accessibility import make_text_view_navigable, append_line_keep_caret, speak_event


class DMWindow(QWidget):
    """A standalone DM window for one user."""

    def __init__(self, server_page, target_user_id, target_name):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.server_page = server_page
        self.target_user_id = target_user_id
        self.target_name = target_name
        self.messages = []

        self.setWindowTitle(f"DM — {target_name}")
        self.setAccessibleName(tr(self.server_page.main_window.settings_store,
                                  "Direct message with {name}", name=target_name))
        self.setAccessibleDescription(tr(self.server_page.main_window.settings_store,
                                         "Chat window with {name}. Type a message and press Enter to send.", name=target_name))
        self.setMinimumSize(400, 450)
        self.resize(400, 450)
        self.setStyleSheet(f"background: {BG_SECONDARY}; color: {TEXT};")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        header = QFrame()
        header.setFixedHeight(40)
        header.setStyleSheet(f"background: {BG_TERTIARY}; border-bottom: 1px solid {BORDER};")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 0, 12, 0)
        name_lbl = QLabel(tr(self.server_page.main_window.settings_store, "Messages with {target_name}", target_name=target_name))
        name_lbl.setStyleSheet(f"font-weight: bold; font-size: 13px; color: {TEXT};")
        header_layout.addWidget(name_lbl)
        header_layout.addStretch()
        layout.addWidget(header)

        # History
        self.history = QTextEdit()
        make_text_view_navigable(
            self.history, tr(self.server_page.main_window.settings_store, "Message history"))
        self.history.setStyleSheet(f"""
            QTextEdit {{
                background: {BG_SECONDARY}; color: {TEXT}; border: none;
                padding: 12px; font-size: 13px;
            }}
        """)
        layout.addWidget(self.history, 1)

        # Load saved history
        self._load_history()

        # Input row
        input_row = QHBoxLayout()
        input_row.setContentsMargins(12, 8, 12, 12)
        input_row.setSpacing(8)

        self.msg_input = QLineEdit()
        self.msg_input.setAccessibleName(tr(self.server_page.main_window.settings_store,
                                            "Message to {name}", name=target_name))
        self.msg_input.setAccessibleDescription(tr(self.server_page.main_window.settings_store,
                                                   "Type a direct message and press Enter to send"))
        self.msg_input.setPlaceholderText(tr(self.server_page.main_window.settings_store, "Type a message..."))
        self.msg_input.setStyleSheet(f"""
            QLineEdit {{
                background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333;
                border-radius: 8px; padding: 8px 12px; font-size: 13px;
            }}
            QLineEdit:focus {{ border-color: {ACCENT}; }}
        """)
        self.msg_input.returnPressed.connect(self._send)
        input_row.addWidget(self.msg_input, 1)

        send_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Send"))
        send_btn.setFixedHeight(32)
        send_btn.setStyleSheet(f"""
            QPushButton {{
                background: {ACCENT}; color: #000; font-weight: bold;
                font-size: 12px; padding: 0 16px; border-radius: 6px;
            }}
            QPushButton:hover {{ background: {ACCENT_DIM}; }}
        """)
        send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        send_btn.clicked.connect(self._send)
        input_row.addWidget(send_btn)

        layout.addLayout(input_row)

    def _send(self):
        text = self.msg_input.text().strip()
        if not text:
            return
        client = self.server_page.main_window.client
        client.send_user_message(text, self.target_user_id)
        self.server_page.chat_panel.append_log(
            tr(self.server_page.main_window.settings_store, "Private message to {name}: {message}", name=self.target_name, message=text),
            "msg",
        )
        self._append_message(tr(self.server_page.main_window.settings_store, "(Me)"), text, is_me=True)
        from backend.dm_store import append_dm
        append_dm(self.target_user_id, tr(self.server_page.main_window.settings_store, "(Me)"), text, is_me=True)
        self.msg_input.clear()

    def _append_message(self, sender, message, is_me=False):
        from datetime import datetime
        import html as _html
        name_color = ACCENT if is_me else "#ffffff"
        # One line per message, escaped so incoming text can't inject markup.
        text = _html.escape(str(message or "")).replace("\n", "<br>")
        html = f'<span style="color:{name_color};font-weight:bold;">{_html.escape(str(sender or ""))}:</span> '
        html += f'<span style="color:#dddddd;">{text}</span>'
        append_line_keep_caret(self.history, html)
        self.messages.append({"sender": sender, "message": message})

    def _load_history(self):
        from backend.dm_store import load_dm
        saved = load_dm(self.target_user_id)
        for msg in saved:
            sender = msg.get("sender", "")
            message = msg.get("message", "")
            is_me = msg.get("is_me", False)
            self._append_message(sender, message, is_me=is_me)

    def receive_message(self, from_user_id, from_name, message):
        is_me = (from_user_id == self.server_page.my_user_id)
        display = tr(self.server_page.main_window.settings_store, "(Me)") if is_me else from_name
        self._append_message(display, message, is_me=is_me)
        from backend.dm_store import append_dm
        append_dm(self.target_user_id, display, message, is_me=is_me)
