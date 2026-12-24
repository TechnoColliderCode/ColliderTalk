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

    def __init__(self, server_page, target_user_id, target_name, unavailable=False):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.server_page = server_page
        self.target_user_id = target_user_id
        self.target_name = target_name
        self.messages = []
        self.independent = getattr(server_page.main_window, "independent", False)
        self._session = server_page.main_window.client
        self.connection_id = None
        self.history_scope = None
        self.history_key = target_user_id
        if unavailable:
            self.history_key = None
        elif self.independent:
            from backend.participant import display_name
            user = self._session.get_user(target_user_id) if self._session else None
            self.connection_id = (user or {}).get("connection_id")
            if user:
                target_name = display_name(user)
                self.target_name = target_name
            self.history_scope = self._conversation_scope()
            self.history_key = self._conversation_key()

        self.setWindowTitle(f"DM — {target_name}")
        self.setAccessibleName(tr(self.server_page.main_window.settings_store,
                                  "Direct message with {name}", name=target_name))
        self.setAccessibleDescription("Received private message. Recipient identity is unavailable; replying is disabled." if unavailable else tr(
            self.server_page.main_window.settings_store,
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
        if self.history_scope:
            archive_btn = QPushButton("Previous conversations", header)
            archive_btn.clicked.connect(self._show_history)
            header_layout.addWidget(archive_btn)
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
        if unavailable:
            self.msg_input.setEnabled(False)
            self.msg_input.setPlaceholderText("Recipient identity unavailable")
            send_btn.setEnabled(False)

        layout.addLayout(input_row)

    def _conversation_scope(self):
        # Numeric TeamTalk IDs are reused. Never guess who owns an old ID-only file.
        import hashlib
        import json
        client = self.server_page.main_window.client
        entry = self.server_page.current_server
        local = client.my_account_info().get("username")
        peer = (client.get_user(self.target_user_id) or {}).get("username")
        if not entry or not local or not peer or local == peer:
            return None
        scope = [entry.host.casefold(), int(entry.tcp_port), bool(entry.encrypted), local, peer]
        return "account-" + hashlib.sha256(json.dumps(scope).encode()).hexdigest()

    def _conversation_key(self):
        scope = self._conversation_scope()
        return scope + "-" + self.connection_id if scope and self.connection_id else None

    def _show_history(self):
        from backend.dm_store import conversations, load_dm
        from .dm_history_dialog import show_history
        show_history(self, conversations(self.history_scope), load_dm)

    def _remember(self, sender, message, is_me):
        from backend.dm_store import append_dm
        if self.history_key is not None:
            metadata = dict(name=(self._session.get_user(self.target_user_id) or {}).get("nickname") or self.target_name,
                            user_id=self.target_user_id) if self.independent else None
            append_dm(self.history_key, sender, message, is_me, metadata=metadata)
        elif self.independent and self.connection_id:
            self.server_page._dm_session_history.setdefault(self.connection_id, []).append(
                dict(sender=sender, message=message, is_me=is_me))

    def _send(self):
        text = self.msg_input.text().strip()
        if not text:
            return
        client = self.server_page.main_window.client
        if self.independent:
            current = client.get_user(self.target_user_id) if client is self._session and client else None
            if (not client or not client.logged_in or not current or not self.connection_id
                    or current.get("connection_id") != self.connection_id
                    or self.server_page._dm_windows.get(self.target_user_id) is not self
                    or self._conversation_key() != self.history_key):
                self.server_page.main_window._announce("Recipient unavailable. Message not sent.")
                return
            if not client.send_user_message(text, self.target_user_id):
                return
        else:
            client.send_user_message(text, self.target_user_id)
            self.server_page.chat_panel.append_log(
                tr(self.server_page.main_window.settings_store, "Private message to {name}: {message}", name=self.target_name, message=text),
                "msg",
            )
        self._append_message(tr(self.server_page.main_window.settings_store, "(Me)"), text, is_me=True)
        self._remember(tr(self.server_page.main_window.settings_store, "(Me)"), text, True)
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
        saved = (load_dm(self.history_key) if self.history_key is not None else
                 self.server_page._dm_session_history.get(self.connection_id, []))
        for msg in saved:
            sender = msg.get("sender", "")
            message = msg.get("message", "")
            is_me = msg.get("is_me", False)
            self._append_message(sender, message, is_me=is_me)

    def receive_message(self, from_user_id, from_name, message):
        is_me = (from_user_id == self.server_page.my_user_id)
        display = tr(self.server_page.main_window.settings_store, "(Me)") if is_me else from_name
        self._append_message(display, message, is_me=is_me)
        self._remember(display, message, is_me)
