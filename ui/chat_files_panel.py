"""Right panel — tabbed: Chat | Logs | Global Messages | Files."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QTextEdit, QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QFileDialog, QMenu, QMessageBox, QProgressBar
)
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import (
    QColor, QImage, QPainter, QPainterPath, QFont, QTextDocument
)

import hashlib
import html as _html
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import sounds

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, ACCENT_DIM, TEXT, TEXT_DIM, BORDER, RED
from .i18n import tr
from .accessibility import (AccessibleMenu, make_text_view_navigable,
                            append_line_keep_caret, speak_event)


_TAB_STYLE_ACTIVE = f"""
    QPushButton {{
        background: transparent; color: {ACCENT}; font-weight: bold;
        font-size: 12px; border: none; border-bottom: 2px solid {ACCENT};
        padding: 8px 12px; border-radius: 0;
    }}
"""
_TAB_STYLE_INACTIVE = f"""
    QPushButton {{
        background: transparent; color: {TEXT_DIM}; font-weight: bold;
        font-size: 12px; border: none; border-bottom: 2px solid transparent;
        padding: 8px 12px; border-radius: 0;
    }}
"""


class ChatFilesPanel(QWidget):
    SERVER_HISTORY_KEY = -1

    def __init__(self, server_page):
        super().__init__()
        self.server_page = server_page
        self.setMinimumWidth(280)
        self._files = []
        self._file_count = 0
        self._unread_chat = 0
        self._current_tab = "Chat"
        self._stream_media = None
        self._chat_history = {}
        self._current_chat_channel_id = 0
        self._pending_messages = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Tab bar
        tab_frame = QFrame()
        tab_frame.setFixedHeight(40)
        tab_frame.setStyleSheet(f"background: {BG_SECONDARY}; border-bottom: 1px solid {BORDER};")
        tab_layout = QHBoxLayout(tab_frame)
        tab_layout.setContentsMargins(4, 0, 4, 0)
        tab_layout.setSpacing(0)

        self.tab_buttons = {}
        for label in ["Chat", "Logs", "Global Messages", "Files"]:
            btn = QPushButton(label)
            btn.setStyleSheet(_TAB_STYLE_INACTIVE)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked, l=label: self._switch_tab(l))
            tab_layout.addWidget(btn)
            self.tab_buttons[label] = btn

        tab_layout.addStretch()

        close_btn = QPushButton("\u2715")
        close_btn.setFixedSize(28, 28)
        close_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Close Chat Panel"))
        close_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Hide the chat and files panel"))
        close_btn.setStyleSheet(f"color: {TEXT_DIM}; font-size: 14px; border: none; border-radius: 4px;")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self._close)
        tab_layout.addWidget(close_btn)

        layout.addWidget(tab_frame)

        # --- Chat page ---
        self.chat_page = QWidget()
        chat_layout = QVBoxLayout(self.chat_page)
        chat_layout.setContentsMargins(0, 0, 0, 0)
        chat_layout.setSpacing(0)

        self.chat_display = QTextEdit()
        make_text_view_navigable(
            self.chat_display, tr(self.server_page.main_window.settings_store, "Chat history"),
            tr(self.server_page.main_window.settings_store, "Channel and server messages. Use the arrow keys to read, one message per line."))
        self.chat_display.setStyleSheet(f"""
            QTextEdit {{
                background: {BG_SECONDARY}; color: {TEXT}; border: none;
                padding: 12px; font-size: 13px;
            }}
        """)
        chat_layout.addWidget(self.chat_display, 1)

        chat_input_row = QHBoxLayout()
        chat_input_row.setContentsMargins(12, 8, 12, 12)
        chat_input_row.setSpacing(8)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText(tr(self.server_page.main_window.settings_store, "Type a message..."))
        self.chat_input.setStyleSheet(f"""
            QLineEdit {{
                background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333;
                border-radius: 8px; padding: 8px 12px; font-size: 13px;
            }}
            QLineEdit:focus {{ border-color: {ACCENT}; }}
        """)
        self.chat_input.returnPressed.connect(self._send_message)
        chat_input_row.addWidget(self.chat_input, 1)

        send_btn = QPushButton("\u27A4")
        send_btn.setFixedSize(36, 36)
        send_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Send Channel Message"))
        send_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Send the typed message to the current channel"))
        send_btn.setStyleSheet(f"""
            QPushButton {{
                background: {ACCENT}; color: #000; font-size: 16px; font-weight: bold;
                border-radius: 18px;
            }}
            QPushButton:hover {{ background: {ACCENT_DIM}; }}
        """)
        send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        send_btn.clicked.connect(self._send_message)
        chat_input_row.addWidget(send_btn)
        chat_layout.addLayout(chat_input_row)

        # --- Logs page ---
        self.logs_page = QWidget()
        logs_layout = QVBoxLayout(self.logs_page)
        logs_layout.setContentsMargins(0, 0, 0, 0)
        logs_layout.setSpacing(0)

        self.log_display = QTextEdit()
        make_text_view_navigable(self.log_display, tr(self.server_page.main_window.settings_store, "Event log"))
        self.log_display.setStyleSheet(f"""
            QTextEdit {{
                background: {BG_SECONDARY}; color: {TEXT}; border: none;
                padding: 12px; font-size: 12px; font-family: Consolas, "Courier New", monospace;
            }}
        """)
        logs_layout.addWidget(self.log_display, 1)

        log_controls = QHBoxLayout()
        log_controls.setContentsMargins(12, 8, 12, 12)
        log_controls.setSpacing(8)

        self.log_clear_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Clear"))
        self.log_clear_btn.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; font-size: 12px; padding: 6px 14px; border-radius: 6px;")
        self.log_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.log_clear_btn.clicked.connect(self.clear_log)
        log_controls.addWidget(self.log_clear_btn)

        self.log_save_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Save Log"))
        self.log_save_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; font-size: 12px; padding: 6px 14px; border-radius: 6px;")
        self.log_save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.log_save_btn.clicked.connect(self._save_log)
        log_controls.addWidget(self.log_save_btn)

        log_controls.addStretch()
        logs_layout.addLayout(log_controls)

        self._log_entries = []
        self._log_max = 2000

        # --- Global Messages page (TeamTalk broadcast messages) ---
        self.global_page = QWidget()
        global_layout = QVBoxLayout(self.global_page)
        global_layout.setContentsMargins(0, 0, 0, 0)
        global_layout.setSpacing(0)

        self.global_display = QTextEdit()
        make_text_view_navigable(self.global_display)
        self.global_display.setAccessibleName(tr(self.server_page.main_window.settings_store, "Global Messages"))
        self.global_display.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Broadcast messages sent to everyone on the server"))
        self.global_display.setPlaceholderText(tr(self.server_page.main_window.settings_store, "No global messages yet."))
        self.global_display.setStyleSheet(f"""
            QTextEdit {{
                background: {BG_SECONDARY}; color: {TEXT}; border: none;
                padding: 12px; font-size: 13px;
            }}
        """)
        global_layout.addWidget(self.global_display, 1)
        self._global_entries = []

        self.global_notice = QLabel()
        self.global_notice.setWordWrap(True)
        self.global_notice.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px; padding: 6px 12px 0 12px;")
        global_layout.addWidget(self.global_notice)

        global_input_row = QHBoxLayout()
        global_input_row.setContentsMargins(12, 8, 12, 12)
        global_input_row.setSpacing(8)
        self.global_input = QLineEdit()
        self.global_input.setPlaceholderText(tr(self.server_page.main_window.settings_store, "Type a global message..."))
        self.global_input.setAccessibleName(tr(self.server_page.main_window.settings_store, "Global Message Input"))
        self.global_input.setStyleSheet(f"""
            QLineEdit {{
                background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333;
                border-radius: 8px; padding: 8px 12px; font-size: 13px;
            }}
            QLineEdit:focus {{ border-color: {ACCENT}; }}
            QLineEdit:disabled {{ color: {TEXT_DIM}; }}
        """)
        self.global_input.returnPressed.connect(self._send_global_message)
        global_input_row.addWidget(self.global_input, 1)

        self.global_send_btn = QPushButton("\u27A4")
        self.global_send_btn.setFixedSize(36, 36)
        self.global_send_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Send Global Message"))
        self.global_send_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Send a broadcast message to everyone on the server"))
        self.global_send_btn.setStyleSheet(f"""
            QPushButton {{
                background: {ACCENT}; color: #000; font-size: 16px; font-weight: bold;
                border-radius: 18px;
            }}
            QPushButton:hover {{ background: {ACCENT_DIM}; }}
            QPushButton:disabled {{ background: {BG_TERTIARY}; color: {TEXT_DIM}; }}
        """)
        self.global_send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.global_send_btn.clicked.connect(self._send_global_message)
        global_input_row.addWidget(self.global_send_btn)
        global_layout.addLayout(global_input_row)
        self._global_send_enabled = False
        self.set_global_send_enabled(False)

        # --- Files page ---
        self.files_page = QWidget()
        files_layout = QVBoxLayout(self.files_page)
        files_layout.setContentsMargins(0, 0, 0, 0)
        files_layout.setSpacing(0)

        self.files_label = QLabel(tr(self.server_page.main_window.settings_store, "Files in channel: /"))
        self.files_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 8px 12px; border-bottom: 1px solid {BORDER};")
        files_layout.addWidget(self.files_label)

        self.files_table = QTableWidget()
        self.files_table.setColumnCount(3)
        self.files_table.setHorizontalHeaderLabels([
            tr(self.server_page.main_window.settings_store, "Name"),
            tr(self.server_page.main_window.settings_store, "Size"),
            tr(self.server_page.main_window.settings_store, "Owner"),
        ])
        self.files_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.files_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.files_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.files_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.files_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.files_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.files_table.setTabKeyNavigation(False)
        self.files_table.setAccessibleName(tr(self.server_page.main_window.settings_store, "Channel Files"))
        self.files_table.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Use arrow keys to navigate files and Tab or Shift+Tab to leave the table."))
        self.files_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.files_table.customContextMenuRequested.connect(self._file_context_menu)
        self.files_table.setStyleSheet(f"""
            QTableWidget {{
                background: {BG_SECONDARY}; border: none; gridline-color: {BORDER};
                color: {TEXT};
            }}
            QTableWidget::item {{ padding: 6px 10px; }}
            QTableWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        files_layout.addWidget(self.files_table, 1)

        file_btn_row = QHBoxLayout()
        file_btn_row.setContentsMargins(12, 8, 12, 12)
        file_btn_row.setSpacing(8)

        upload_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Upload"))
        upload_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; font-size: 12px; padding: 6px 14px; border-radius: 6px;")
        upload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        upload_btn.clicked.connect(self._upload_file)
        file_btn_row.addWidget(upload_btn)
        self.upload_btn = upload_btn

        download_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Download"))
        download_btn.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; font-size: 12px; padding: 6px 14px; border-radius: 6px;")
        download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        download_btn.clicked.connect(self._download_file)
        file_btn_row.addWidget(download_btn)

        delete_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Delete"))
        delete_btn.setStyleSheet(f"background: {RED}; color: white; font-size: 12px; padding: 6px 14px; border-radius: 6px;")
        delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_btn.clicked.connect(self._delete_file)
        file_btn_row.addWidget(delete_btn)

        files_layout.addLayout(file_btn_row)
        if getattr(self.server_page.main_window, "independent", False):
            row = QHBoxLayout()
            self.transfer_progress = QProgressBar()
            self.cancel_transfer = QPushButton("Cancel transfer")
            self.cancel_transfer.clicked.connect(self._cancel_transfer)
            row.addWidget(self.transfer_progress, 1)
            row.addWidget(self.cancel_transfer)
            files_layout.addLayout(row)
            self.update_transfer("reset", {})

        stream_row = QHBoxLayout()
        stream_row.setContentsMargins(12, 0, 12, 12)
        stream_row.setSpacing(8)

        self.stream_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Stream Media"))
        self.stream_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; font-size: 12px; padding: 6px 14px; border-radius: 6px;")
        self.stream_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stream_btn.clicked.connect(self._start_media_stream)
        stream_row.addWidget(self.stream_btn)

        self.stop_stream_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Stop Stream"))
        self.stop_stream_btn.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; font-size: 12px; padding: 6px 14px; border-radius: 6px;")
        self.stop_stream_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_stream_btn.clicked.connect(self._stop_media_stream)
        stream_row.addWidget(self.stop_stream_btn)

        files_layout.addLayout(stream_row)

        self.stream_status = QLabel(tr(self.server_page.main_window.settings_store, "No media file is streaming."))
        self.stream_status.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px; padding: 0 12px 12px 12px;")
        self.stream_status.setWordWrap(True)
        files_layout.addWidget(self.stream_status)

        # Stacked pages
        self.pages = {
            "Chat": self.chat_page,
            "Logs": self.logs_page,
            "Global Messages": self.global_page,
            "Files": self.files_page,
        }
        self._stack_container = QFrame()
        stack_layout = QVBoxLayout(self._stack_container)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        stack_layout.setSpacing(0)
        for page in self.pages.values():
            stack_layout.addWidget(page)
            page.hide()
        self.chat_page.show()
        self._current_tab = "Chat"

        layout.addWidget(self._stack_container, 1)

    # ---- Tab switching ----

    def _switch_tab(self, tab):
        self._current_tab = tab
        if tab == "Chat":
            self._unread_chat = 0
        self._update_chat_badge()
        for label, btn in self.tab_buttons.items():
            btn.setStyleSheet(_TAB_STYLE_ACTIVE if label == tab else _TAB_STYLE_INACTIVE)
        for name, page in self.pages.items():
            page.setVisible(name == tab)
        if tab == "Files":
            self._load_files()

    def _update_file_count(self, count):
        self._file_count = count
        self.tab_buttons["Files"].setText(f"Files ({count})" if count else "Files")

    def _update_chat_badge(self):
        if self._unread_chat > 0 and self._current_tab != "Chat":
            self.tab_buttons["Chat"].setText(f"Chat ({self._unread_chat})")
        else:
            self.tab_buttons["Chat"].setText("Chat")

    def _increment_unread(self):
        if self._current_tab != "Chat":
            self._unread_chat += 1
            self._update_chat_badge()

    # ---- Visibility (called by ServerPage header toggle) ----

    def _close(self):
        self.server_page._toggle_chat_panel()

    def toggle_visible(self):
        self.setVisible(not self.isVisible())

    # ---- Chat ----

    def on_system_message(self, text, bold=False):
        self.append_log(text, "sys")
        history_key = self._history_key()
        entry = {
            "kind": "system",
            "text": text,
            "bold": bool(bold),
        }
        self._chat_history.setdefault(history_key, []).append(entry)
        self._append_entry_to_display(self.chat_display, entry)
        speak_event(text)

    def on_message(self, msg):
        from datetime import datetime
        username = msg.get("from_username", "Unknown")
        message = msg.get("message", "")
        # Never render internal avatar-sync chunks as chat messages.
        try:
            pfp_prefix = getattr(self.server_page.main_window.client, "PFP_PREFIX", "CTPFP|")
        except Exception:
            pfp_prefix = "CTPFP|"
        if str(message or "").lstrip().startswith(pfp_prefix):
            return
        channel_id = int(msg.get("channel_id", 0) or self._effective_chat_channel_id())
        history_key = self._history_key()
        from_user_id = msg.get("from_user_id", 0)
        msg_type = msg.get("msg_type", 0)
        more = bool(msg.get("more", False))
        pending_key = (msg_type, from_user_id, history_key, msg.get("from_connection_id"))
        if more:
            self._pending_messages[pending_key] = self._pending_messages.get(pending_key, "") + message
            return
        if pending_key in self._pending_messages:
            message = self._pending_messages.pop(pending_key) + message
        ts = msg.get("timestamp", 0)
        time_str = ""
        if ts:
            try:
                time_str = datetime.fromtimestamp(ts).strftime("%H:%M")
            except Exception:
                pass

        is_me = from_user_id == self.server_page.my_user_id

        display_name = username
        avatar_key = None
        try:
            users = self.server_page.main_window.client.channel_users(
                channel_id
            )
            for u in users:
                if u.get("user_id") == from_user_id:
                    display_name = u.get("nickname") or username
                    if getattr(self.server_page.main_window, "independent", False):
                        from backend.profile import participant_avatar_key
                        avatar_key = participant_avatar_key(u)
                    break
        except Exception:
            pass

        if is_me:
            display_name = self.server_page.main_window.settings_store.get(
                "display_name", display_name
            )

        # TeamTalk message types: 1 = user (DM), 2 = channel, 3 = broadcast.
        if msg_type == 3:
            # Broadcast message: show it in the Global Messages tab only.
            global_text = tr(
                self.server_page.main_window.settings_store,
                "Global message from {name}: {message}",
                name=display_name, message=message,
            )
            self.append_log(global_text, "msg")
            entry = {
                "kind": "message",
                "display_name": display_name,
                "username": username,
                "avatar_key": avatar_key,
                "time_str": time_str,
                "message": message,
                "is_me": bool(is_me),
                "channel_id": channel_id,
            }
            self._global_entries.append(entry)
            self._append_entry_to_display(self.global_display, entry)
            speak_event(global_text)
            return

        if msg_type == 1 and not is_me:
            self.append_log(
                tr(self.server_page.main_window.settings_store, "Private message from {name}: {message}", name=display_name, message=message),
                "msg",
            )
        else:
            self.append_log(f"{display_name}: {message}", "msg")

        entry = {
            "kind": "message",
            "display_name": display_name,
            "username": username,
            "avatar_key": avatar_key,
            "time_str": time_str,
            "message": message,
            "is_me": bool(is_me),
            "channel_id": channel_id,
        }
        self._chat_history.setdefault(history_key, []).append(entry)
        self._append_entry_to_display(self.chat_display, entry)
        if not is_me:
            speak_event(f"{display_name}: {message}")
            self._increment_unread()

    def _send_message(self):
        text = self.chat_input.text().strip()
        if not text:
            return
        ch_id = self.server_page.current_channel_id
        client = self.server_page.main_window.client
        if getattr(self.server_page.main_window, "independent", False):
            if not client or not client.logged_in or not ch_id or ch_id != client.my_channel_id:
                self.server_page.main_window._announce("Join a channel before sending. Draft kept.")
                return
            if not client.send_channel_message(text, ch_id):
                return
        else:
            client.send_channel_message(text, ch_id)
        self.chat_input.clear()

    # ---- Global Messages (TeamTalk broadcast messages) ----

    def set_global_send_enabled(self, enabled):
        self._global_send_enabled = bool(enabled)
        s = self.server_page.main_window.settings_store
        self.global_input.setEnabled(self._global_send_enabled)
        self.global_send_btn.setEnabled(self._global_send_enabled)
        if self._global_send_enabled:
            self.global_notice.setText(tr(s, "Your global message goes to everyone on the server."))
        else:
            self.global_notice.setText(tr(s, "Your account cannot send global messages. You can still read them here."))

    def _send_global_message(self):
        if not self._global_send_enabled:
            return
        text = self.global_input.text().strip()
        if not text:
            return
        self.server_page.main_window.client.send_broadcast_message(text)
        self.global_input.clear()

    # ---- Logs ----

    _LOG_COLORS = {
        "login": ACCENT,
        "connect": ACCENT,
        "user": TEXT_DIM,
        "channel": TEXT_DIM,
        "file": TEXT_DIM,
        "msg": "#ccc",
        "sys": ACCENT_DIM,
        "error": RED,
        "info": TEXT,
    }

    def append_log(self, text, kind="info"):
        """Append one line to the session event log (Logs tab)."""
        text = str(text or "")
        if not text:
            return
        from datetime import datetime
        time_str = datetime.now().strftime("%H:%M:%S")
        self._log_entries.append(f"[{time_str}] {text}")
        if len(self._log_entries) > self._log_max:
            del self._log_entries[: len(self._log_entries) - self._log_max]
        import html as _html
        color = self._LOG_COLORS.get(kind, TEXT)
        append_line_keep_caret(
            self.log_display,
            f'<span style="color:#8a8a8a;">[{time_str}]</span> '
            f'<span style="color:{color};">{_html.escape(text)}</span>'
        )

    def clear_log(self):
        self._log_entries.clear()
        self.log_display.clear()

    def _save_log(self):
        if not self._log_entries:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr(self.server_page.main_window.settings_store, "Save Log"),
            "collidertalk_log.txt",
            tr(self.server_page.main_window.settings_store, "Text Files (*.txt);;All Files (*.*)"),
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(self._log_entries) + "\n")
        except OSError:
            QMessageBox.warning(
                self,
                tr(self.server_page.main_window.settings_store, "Save Log"),
                tr(self.server_page.main_window.settings_store, "Could not save the log file."),
            )

    # ---- Files ----

    def on_file_new(self, file_info):
        self._files.append(file_info)
        self._refresh_files()

    def on_file_remove(self, file_info):
        fid = file_info.get("file_id", 0)
        self._files = [f for f in self._files if f.get("file_id") != fid]
        self._refresh_files()

    def _load_files(self):
        ch_id = self.server_page.current_channel_id
        if not ch_id:
            return
        try:
            files = self.server_page.main_window.client.channel_files(ch_id)
            self._files = files
            self._refresh_files()
        except Exception:
            pass

    def _refresh_files(self):
        count = len(self._files)
        self._update_file_count(count)
        self.files_table.setRowCount(count)
        for i, f in enumerate(self._files):
            name_item = QTableWidgetItem(f.get("name", ""))
            size = f.get("size", 0)
            if size >= 1048576:
                size_str = f"{size / 1048576:.1f} MB"
            elif size >= 1024:
                size_str = f"{size / 1024:.1f} kB"
            else:
                size_str = f"{size} B"
            size_item = QTableWidgetItem(size_str)
            owner_item = QTableWidgetItem(f.get("username", ""))
            self.files_table.setItem(i, 0, name_item)
            self.files_table.setItem(i, 1, size_item)
            self.files_table.setItem(i, 2, owner_item)

    def update_transfer(self, event, data):
        active = event == "transfer_progress"
        retry = data.get("retry_upload", False)
        self.upload_btn.setText(tr(self.server_page.main_window.settings_store, "Retry upload" if retry else "Upload"))
        self.upload_btn.setEnabled(not active)
        bar = self.transfer_progress
        button = self.cancel_transfer
        if not active:
            if button.hasFocus():
                self.files_table.setFocus()
            self._transfer_id = None
        else:
            if self._transfer_id != data["command_id"]:
                button.setEnabled(True)
                self._transfer_id = data["command_id"]
            label = "Download" if data["inbound"] else "Upload"
            bar.setAccessibleName(label + " progress")
            size = data["size"]
            done = data["transferred"]
            bar.setRange(0, 100 if size else 0)
            if size:
                bar.setValue(min(99, done * 100 // size))
            bar.setFormat(label + " %p%")
            bar.setAccessibleDescription(f"{done:,} of {size:,} bytes" if size else "Waiting for the server")
        bar.setVisible(active)
        button.setVisible(active)

    def _cancel_transfer(self):
        client = self.server_page.main_window.client
        if client and self._transfer_id is not None:
            client.cancel_transfer(self._transfer_id)
            self.files_table.setFocus()
            self.cancel_transfer.setEnabled(False)

    def _upload_file(self):
        path, _ = QFileDialog.getOpenFileName(self, tr(self.server_page.main_window.settings_store, "Upload File"))
        if path:
            ch_id = self.server_page.current_channel_id
            self.server_page.main_window.client.send_file(path, ch_id)

    def _download_file(self):
        row = self.files_table.currentRow()
        if row < 0 or row >= len(self._files):
            return
        f = self._files[row]
        dest, _ = QFileDialog.getSaveFileName(self, tr(self.server_page.main_window.settings_store, "Save File"), f.get("name", ""))
        if dest:
            ch_id = self.server_page.current_channel_id
            self.server_page.main_window.client.recv_file(f["file_id"], dest, ch_id)

    def _delete_file(self):
        row = self.files_table.currentRow()
        if row < 0 or row >= len(self._files):
            return
        f = self._files[row]
        reply = QMessageBox.question(self, tr(self.server_page.main_window.settings_store, "Delete File"), tr(self.server_page.main_window.settings_store, "Delete '{name}'?", name=f.get('name', '')))
        if reply == QMessageBox.StandardButton.Yes:
            ch_id = self.server_page.current_channel_id
            self.server_page.main_window.client.delete_file(f["file_id"], ch_id)

    def _file_context_menu(self, pos):
        row = self.files_table.rowAt(pos.y())
        if row < 0 or row >= len(self._files):
            return
        menu = AccessibleMenu(self)
        download_action = menu.addAction(tr(self.server_page.main_window.settings_store, "Download"))
        download_action.triggered.connect(self._download_file)
        delete_action = menu.addAction(tr(self.server_page.main_window.settings_store, "Delete"))
        delete_action.triggered.connect(self._delete_file)
        menu.exec(self.files_table.mapToGlobal(pos))

    def reset_files(self):
        self._files.clear()
        self._refresh_files()

    def set_current_channel(self, channel_id):
        self._current_chat_channel_id = int(channel_id or 0)
        if not self.chat_display.toPlainText().strip():
            self._render_chat_history(self._history_key())

    def _start_media_stream(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr(self.server_page.main_window.settings_store, "Stream Media File"),
            "",
            tr(self.server_page.main_window.settings_store, "Media Files (*.wav *.mp3 *.ogg *.flac *.wma *.mp4 *.mkv *.avi);;All Files (*.*)")
        )
        if not path:
            return
        ok = self.server_page.main_window.client.start_media_stream(path)
        if ok:
            self._stream_media = path
            self.stream_status.setText(tr(self.server_page.main_window.settings_store, "Streaming: {path}", path=path))
            self.on_system_message(tr(self.server_page.main_window.settings_store, "Started streaming media file: {path}", path=path))
            if self.server_page.main_window.settings_store.sound_event("media_stream"):
                sounds.play_event("stream_start")
        else:
            QMessageBox.warning(self, tr(self.server_page.main_window.settings_store, "Stream Media"), tr(self.server_page.main_window.settings_store, "Could not start streaming that media file."))

    def _stop_media_stream(self):
        ok = self.server_page.main_window.client.stop_media_stream()
        if ok:
            self._stream_media = None
            self.stream_status.setText(tr(self.server_page.main_window.settings_store, "No media file is streaming."))
            self.on_system_message(tr(self.server_page.main_window.settings_store, "Stopped streaming media file."))
            if self.server_page.main_window.settings_store.sound_event("media_stream"):
                sounds.play_event("stream_stop")
        else:
            QMessageBox.warning(self, tr(self.server_page.main_window.settings_store, "Stop Stream"), tr(self.server_page.main_window.settings_store, "Could not stop media streaming."))

    def toggle_media_stream(self):
        if self.server_page.main_window.client and self.server_page.main_window.client.current_media_stream():
            self._stop_media_stream()
        else:
            self._start_media_stream()

    def on_stream_media_file(self, media_info):
        if not media_info:
            return
        file_name = media_info.get("file_name") or "(unknown media file)"
        elapsed = media_info.get("elapsed_msec", 0) // 1000
        duration = media_info.get("duration_msec", 0) // 1000
        if duration > 0:
            self.stream_status.setText(tr(self.server_page.main_window.settings_store, "Streaming: {file_name} ({elapsed}s / {duration}s)", file_name=file_name, elapsed=elapsed, duration=duration))
        else:
            self.stream_status.setText(tr(self.server_page.main_window.settings_store, "Streaming: {file_name}", file_name=file_name))

    def _effective_chat_channel_id(self):
        return int(self.server_page.current_channel_id or self._current_chat_channel_id or 0)

    def _render_chat_history(self, channel_id):
        self.chat_display.clear()
        for entry in self._chat_history.get(int(channel_id or 0), []):
            self._append_entry_to_display(self.chat_display, entry)
        cursor = self.chat_display.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.chat_display.setTextCursor(cursor)

    def _history_key(self):
        return self.SERVER_HISTORY_KEY

    _AVATAR_COLORS = [
        "#00b8d4", "#7c4dff", "#ff7043", "#66bb6a",
        "#ec407a", "#ffca28", "#42a5f5", "#ab47bc",
    ]
    _AVATAR_SIZE = 22

    def _avatar_image(self, username, display_name, is_me, avatar_key=None):
        """Return a small circular avatar image (QImage) for a chat entry."""
        path = None
        try:
            from backend import profile as profile_mod
            if is_me:
                path = profile_mod.get_profile_path()
            if not path and not is_me:
                key = avatar_key if getattr(self.server_page.main_window, "independent", False) else username
                if key:
                    path = profile_mod.avatar_path(key)
        except Exception:
            path = None
        size = self._AVATAR_SIZE
        cache = getattr(self, "_avatar_cache", None)
        if cache is None:
            cache = self._avatar_cache = {}
        try:
            mtime = os.path.getmtime(path) if path else 0
        except OSError:
            mtime = 0
        cache_key = (username, display_name, avatar_key, is_me, path, mtime)
        if cache_key in cache:
            return cache[cache_key]

        img = None
        if path:
            try:
                src = QImage(path)
                if not src.isNull():
                    src = src.scaled(
                        size, size,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    img = QImage(size, size, QImage.Format.Format_ARGB32)
                    img.fill(Qt.GlobalColor.transparent)
                    painter = QPainter(img)
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    clip = QPainterPath()
                    clip.addEllipse(0, 0, size, size)
                    painter.setClipPath(clip)
                    painter.drawImage(0, 0, src)
                    painter.end()
            except Exception:
                img = None
        if img is None:
            # Fallback: colored circle with the first letter of the name.
            label = str(display_name or username or "?").strip()[:1].upper() or "?"
            color = self._AVATAR_COLORS[
                sum(ord(c) for c in str(username or display_name or "?")) % len(self._AVATAR_COLORS)
            ]
            img = QImage(size, size, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            painter = QPainter(img)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(0, 0, size - 1, size - 1)
            font = QFont()
            font.setPixelSize(max(10, size - 9))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#000000"))
            painter.drawText(img.rect(), Qt.AlignmentFlag.AlignCenter, label)
            painter.end()
        cache[cache_key] = img
        return img

    def _avatar_html(self, display, entry):
        img = self._avatar_image(
            entry.get("username", ""),
            entry.get("display_name", ""),
            bool(entry.get("is_me")),
            entry.get("avatar_key"),
        )
        if img is None:
            return ""
        key = hashlib.md5(
            repr((entry.get("username"), entry.get("display_name"), entry.get("avatar_key"), entry.get("is_me"))).encode("utf-8")
        ).hexdigest()[:12]
        res_name = f"ctavatar://{key}"
        display.document().addResource(QTextDocument.ImageResource, QUrl(res_name), img)
        size = self._AVATAR_SIZE
        return f'<img src="{res_name}" width="{size}" height="{size}" style="vertical-align:middle;">&nbsp;'

    def _append_entry_to_display(self, display, entry):
        """One line per message, like TeamTalk: "12:34 Bob: hello".

        A single line per entry means Up and Down read whole messages and
        screen readers can move through them by character and word.
        """
        if entry.get("kind") == "system":
            weight = "bold" if entry.get("bold") else "normal"
            text = _html.escape(str(entry.get("text", ""))).replace("\n", "<br>")
            html = f'<span style="color:{ACCENT};font-weight:{weight};">{text}</span>'
        else:
            name_color = ACCENT if entry.get("is_me") else "#ffffff"
            name = _html.escape(str(entry.get("display_name", "Unknown")))
            message = _html.escape(str(entry.get("message", ""))).replace("\n", "<br>")
            html = ""
            if entry.get("time_str"):
                html += f'<span style="color:#8a8a8a;">{_html.escape(entry.get("time_str"))}</span> '
            html += f'<span style="color:{name_color};font-weight:bold;">{name}:</span> '
            html += f'<span style="color:#dddddd;">{message}</span>'
        append_line_keep_caret(display, html)
