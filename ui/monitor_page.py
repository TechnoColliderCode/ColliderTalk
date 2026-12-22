"""Settings > Monitor — add servers to be notified about (built-in TTCom).

Layout, top to bottom:
  - title
  - MG Notify: push monitor notifications to the user's phone
  - the saved servers (monitors) list
  - Add Server / Edit Server / Delete Server
  - Save Monitor Name + a blank box for the monitor (TTCom) name

Double-clicking a saved server connects the monitor to that server
("logs the com in") and opens it, where it can be stopped, tuned
(which events notify) and watched live. New monitors are saved to
the list first - they do not connect until double-clicked.
"""

import os
import sys

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget,
    QListWidgetItem, QStackedWidget, QMessageBox, QDialog, QFormLayout,
    QLineEdit, QComboBox, QCheckBox, QTabWidget, QTextEdit, QGridLayout
)
from PySide6.QtCore import Qt, QTimer, QObject, Signal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from monitor_store import MonitorEntry
import mg_notify

from .style import BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER, RED, GREEN, YELLOW
from .i18n import tr


EVENT_LABELS = {
    "user_login": "Someone logs in",
    "user_logout": "Someone logs out",
    "user_join_channel": "Someone joins a channel",
    "user_leave_channel": "Someone leaves a channel",
    "private_message": "Private message",
    "channel_message": "Channel message",
    "mention": "Someone mentions the monitor",
    "broadcast": "Broadcast message",
    "connection_lost": "Connection lost",
    "connection_restored": "Connection restored",
    "kicked": "Someone was kicked",
}

STATE_COLORS = {
    "online": GREEN,
    "connecting": YELLOW,
    "retrying": YELLOW,
    "login_failed": RED,
    "paused": YELLOW,
    "stopped": TEXT_DIM,
}

_LIST_STYLE = f"""
    QListWidget {{
        background: {BG_TERTIARY}; border: 1px solid {BORDER};
        border-radius: 8px; padding: 4px;
    }}
    QListWidget::item {{
        padding: 10px 12px; border-radius: 6px; margin: 2px 0; color: {TEXT};
    }}
    QListWidget::item:hover {{ background: #2f2f2f; }}
    QListWidget::item:selected {{ background: #2f2f2f; color: {ACCENT}; }}
"""

_INPUT_STYLE = f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 8px 12px;"

_BTN_ACCENT = f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;"
_BTN_DANGER = f"background: {RED}; color: white; font-weight: bold; padding: 8px 16px; border-radius: 6px;"
_BTN_PLAIN = f"background: {BG_TERTIARY}; color: {TEXT}; padding: 8px 16px; border-radius: 6px; border: 1px solid {BORDER};"


class MonitorServerDialog(QDialog):
    """Add or edit the server a monitor watches."""

    def __init__(self, parent=None, server_store=None, entry=None):
        super().__init__(parent)
        self._settings_store = getattr(getattr(parent, "main_window", None)
                                       if hasattr(parent, "main_window") else parent,
                                       "settings_store", None)
        if self._settings_store is None:
            self._settings_store = getattr(parent, "settings_store", None)
        editing = entry is not None
        self.setWindowTitle(tr(self._settings_store,
                               "Edit Server" if editing else "Add Server"))
        self.setMinimumWidth(440)
        self.setModal(True)
        self.result_data = None
        self._server_store = server_store
        self._entry = entry

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        tabs = QTabWidget()

        # Tab 1: pick one of the servers already saved in ColliderTalk.
        tab_saved = QWidget()
        saved_layout = QVBoxLayout(tab_saved)
        saved_layout.setSpacing(10)
        saved_label = QLabel(tr(self._settings_store, "Pick one of your saved servers:"))
        saved_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.saved_combo = QComboBox()
        self.saved_combo.setStyleSheet(_INPUT_STYLE)
        self._fill_saved_servers()
        hint = QLabel(tr(self._settings_store,
                         "The monitor uses the same address and login as the saved server."))
        hint.setStyleSheet(f"color: #555; font-size: 11px;")
        hint.setWordWrap(True)
        saved_layout.addWidget(saved_label)
        saved_layout.addWidget(self.saved_combo)
        saved_layout.addWidget(hint)
        saved_layout.addStretch()

        # Tab 2: type the details by hand.
        tab_manual = QWidget()
        manual_layout = QFormLayout(tab_manual)
        manual_layout.setSpacing(10)
        self.name_input = QLineEdit()
        self.host_input = QLineEdit()
        self.tcp_input = QLineEdit("10333")
        self.udp_input = QLineEdit("10333")
        self.user_input = QLineEdit()
        self.pass_input = QLineEdit()
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.chan_input = QLineEdit()
        self.chanpass_input = QLineEdit()
        self.chanpass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.nick_input = QLineEdit()
        self.status_input = QLineEdit()
        self.encrypted_input = QCheckBox(tr(self._settings_store, "Encrypted (TLS)"))
        for w in (self.name_input, self.host_input, self.tcp_input, self.udp_input,
                  self.user_input, self.pass_input, self.chan_input,
                  self.chanpass_input, self.nick_input, self.status_input):
            w.setStyleSheet(_INPUT_STYLE)
        manual_layout.addRow(tr(self._settings_store, "Server Name:"), self.name_input)
        manual_layout.addRow(tr(self._settings_store, "Host:"), self.host_input)
        manual_layout.addRow(tr(self._settings_store, "TCP Port:"), self.tcp_input)
        manual_layout.addRow(tr(self._settings_store, "UDP Port:"), self.udp_input)
        manual_layout.addRow(tr(self._settings_store, "Username:"), self.user_input)
        manual_layout.addRow(tr(self._settings_store, "Password:"), self.pass_input)
        manual_layout.addRow(tr(self._settings_store, "Nickname:"), self.nick_input)
        manual_layout.addRow(tr(self._settings_store, "Channel to join:"), self.chan_input)
        manual_layout.addRow(tr(self._settings_store, "Channel password:"), self.chanpass_input)
        manual_layout.addRow(tr(self._settings_store, "Status message:"), self.status_input)
        manual_layout.addRow("", self.encrypted_input)

        tabs.addTab(tab_saved, tr(self._settings_store, "Saved Servers"))
        tabs.addTab(tab_manual, tr(self._settings_store, "Enter Details"))
        layout.addWidget(tabs)

        # Options ported from ColliderCom. They apply to saved and manual
        # servers alike, so they sit below the tabs.
        self.auto_login_input = QCheckBox(
            tr(self._settings_store, "Auto-Login on Start"))
        self.hidden_input = QCheckBox(
            tr(self._settings_store, "Hidden from summaries"))
        layout.addWidget(self.auto_login_input)
        layout.addWidget(self.hidden_input)

        self.saved_combo.activated.connect(self._on_saved_changed)

        if editing and entry:
            tabs.setCurrentIndex(1)
            self.name_input.setText(entry.name)
            self.host_input.setText(entry.host)
            self.tcp_input.setText(str(entry.tcp_port))
            self.udp_input.setText(str(entry.udp_port))
            self.user_input.setText(entry.username)
            self.pass_input.setText(entry.password)
            self.chan_input.setText(entry.channel)
            self.chanpass_input.setText(getattr(entry, "chanpassword", "") or "")
            self.nick_input.setText(getattr(entry, "nickname", "") or "")
            self.status_input.setText(getattr(entry, "statusmsg", "") or "")
            self.encrypted_input.setChecked(bool(entry.encrypted))
            self.auto_login_input.setChecked(bool(getattr(entry, "auto_login", False)))
            self.hidden_input.setChecked(bool(getattr(entry, "hidden", False)))
            self._select_saved_combo(entry.server_id)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(tr(self._settings_store, "Cancel"))
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton(tr(self._settings_store, "Save"))
        save_btn.setStyleSheet(_BTN_ACCENT)
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _fill_saved_servers(self):
        self.saved_combo.clear()
        self.saved_combo.addItem(tr(self._settings_store, "-- Choose a saved server --"), "")
        if not self._server_store:
            return
        for s in self._server_store.servers:
            label = f"{s.name or s.host}  ({s.host}:{s.tcp_port})"
            self.saved_combo.addItem(label, s.id)

    def _select_saved_combo(self, server_id):
        for i in range(self.saved_combo.count()):
            if self.saved_combo.itemData(i) == server_id:
                self.saved_combo.setCurrentIndex(i)
                return

    def _on_saved_changed(self, index):
        """Fill the manual boxes when the user picks a saved server."""
        if not self._server_store:
            return
        server_id = self.saved_combo.itemData(index) or ""
        server = self._server_store.by_id(server_id) if server_id else None
        if not server:
            return
        self.name_input.setText(server.name or server.host)
        self.host_input.setText(server.host)
        self.tcp_input.setText(str(server.tcp_port))
        self.udp_input.setText(str(server.udp_port))
        self.user_input.setText(server.username)
        self.pass_input.setText(server.password)
        self.chan_input.setText(server.channel)
        self.encrypted_input.setChecked(bool(server.encrypted))
        if not self.nick_input.text().strip():
            self.nick_input.setText(server.name or server.host)

    def _extra_data(self):
        """Monitor options shared by saved and manual servers."""
        return {
            "nickname": self.nick_input.text().strip(),
            "statusmsg": self.status_input.text().strip(),
            "chanpassword": self.chanpass_input.text(),
            "auto_login": self.auto_login_input.isChecked(),
            "hidden": self.hidden_input.isChecked(),
        }

    def _on_save(self):
        extra = self._extra_data()
        server_id = self.saved_combo.currentData() or ""
        if server_id and self._server_store:
            server = self._server_store.by_id(server_id)
            if server:
                self.result_data = {
                    "server_id": server.id,
                    "host": server.host,
                    "tcp_port": int(server.tcp_port),
                    "udp_port": int(server.udp_port),
                    "username": server.username,
                    "password": server.password,
                    "channel": server.channel,
                    "encrypted": bool(server.encrypted),
                    "server_name": server.name or server.host,
                    **extra,
                }
                self.accept()
                return
        host = self.host_input.text().strip()
        if not host:
            QMessageBox.warning(self, tr(self._settings_store, "Missing Host"),
                                tr(self._settings_store, "Please enter a host address."))
            return
        self.result_data = {
            "server_id": None,
            "name": self.name_input.text().strip() or host,
            "host": host,
            "tcp_port": int(self.tcp_input.text() or "10333"),
            "udp_port": int(self.udp_input.text() or "10333"),
            "username": self.user_input.text().strip(),
            "password": self.pass_input.text(),
            "channel": self.chan_input.text().strip(),
            "encrypted": self.encrypted_input.isChecked(),
            "server_name": host,
            **extra,
        }
        self.accept()


class _ResultBridge(QObject):
    """Carries MG Notify results from the sender thread to the UI thread."""
    result = Signal(bool, str)


class MonitorPage(QWidget):
    """The Monitor section of the settings page."""

    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.monitor_store = main_window.monitor_store
        self.monitor_service = main_window.monitor_service
        self._current_monitor_id = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(12)

        self.title = QLabel()
        self.title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)

        self.subtitle = QLabel()
        self.subtitle.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)

        self._mg_bridge = _ResultBridge(self)
        self._mg_bridge.result.connect(self._on_mg_test_result)
        layout.addLayout(self._build_mg_notify_section())

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.stack.addWidget(self._build_list_view())
        self.stack.addWidget(self._build_detail_view())

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(1000)
        self._refresh_timer.timeout.connect(self._refresh_detail)
        self._refresh_timer.start()

        self.monitor_service.status_changed.connect(self._on_status_changed)
        self.monitor_service.log_event.connect(self._on_log_event)

        self.refresh_texts()
        self.refresh()

    # ------------------------------------------------------------------
    # Views
    # ------------------------------------------------------------------
    def _build_list_view(self):
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        self.server_list = QListWidget()
        self.server_list.setStyleSheet(_LIST_STYLE)
        self.server_list.setAccessibleName(tr(self.main_window.settings_store, "Monitored Servers"))
        self.server_list.itemDoubleClicked.connect(self._open_detail)
        self.server_list.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.server_list, 1)

        # Add / Edit / Delete sit right above the name box.
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.add_btn = QPushButton()
        self.add_btn.setStyleSheet(_BTN_ACCENT)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self._on_add_server)
        self.edit_btn = QPushButton()
        self.edit_btn.setStyleSheet(_BTN_PLAIN)
        self.edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_btn.clicked.connect(self._on_edit_server)
        self.delete_btn = QPushButton()
        self.delete_btn.setStyleSheet(_BTN_DANGER)
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_btn.clicked.connect(self._on_delete_server)
        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(self.edit_btn)
        btn_row.addWidget(self.delete_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # Bottom row: Save Monitor Name on the left, blank name box after it.
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        self.save_name_btn = QPushButton()
        self.save_name_btn.setStyleSheet(_BTN_ACCENT)
        self.save_name_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_name_btn.clicked.connect(self._on_save_monitor_name)
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("")
        self.name_input.setStyleSheet(_INPUT_STYLE)
        self.name_input.setAccessibleName(tr(self.main_window.settings_store, "Monitor Name"))
        self.name_input.returnPressed.connect(self._on_save_monitor_name)
        name_row.addWidget(self.save_name_btn)
        name_row.addWidget(self.name_input, 1)
        layout.addLayout(name_row)

        self.empty_hint = QLabel()
        self.empty_hint.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.empty_hint.setWordWrap(True)
        layout.addWidget(self.empty_hint)
        return view

    def _build_detail_view(self):
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        top_row = QHBoxLayout()
        self.back_btn = QPushButton()
        self.back_btn.setStyleSheet(_BTN_PLAIN)
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(self._back_to_list)
        self.detail_title = QLabel()
        self.detail_title.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {ACCENT};")
        self.detail_title.setWordWrap(True)
        top_row.addWidget(self.back_btn)
        top_row.addWidget(self.detail_title, 1)
        layout.addLayout(top_row)

        status_row = QHBoxLayout()
        status_label = QLabel()
        status_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.detail_status = QLabel()
        self.detail_status.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {TEXT_DIM};")
        self.start_stop_btn = QPushButton()
        self.start_stop_btn.setStyleSheet(_BTN_ACCENT)
        self.start_stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_stop_btn.clicked.connect(self._toggle_monitoring)
        status_row.addWidget(status_label)
        status_row.addWidget(self.detail_status, 1)
        status_row.addWidget(self.start_stop_btn)
        layout.addLayout(status_row)

        events_label = QLabel()
        events_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; font-weight: bold;")
        layout.addWidget(events_label)
        self._events_label_widget = events_label

        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        self.event_checks = {}
        for i, key in enumerate(EVENT_LABELS):
            cb = QCheckBox()
            cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
            cb.stateChanged.connect(lambda state, k=key: self._on_event_toggled(k, state))
            col, row = divmod(i, 2)
            grid.addWidget(cb, row, col)
            self.event_checks[key] = cb
        layout.addLayout(grid)

        log_label = QLabel()
        log_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; font-weight: bold;")
        layout.addWidget(log_label)
        self._log_label_widget = log_label

        self.log_view = QTextEdit()
        from .accessibility import make_text_view_navigable
        make_text_view_navigable(self.log_view, tr(self.main_window.settings_store, "Monitor activity"))
        self.log_view.setStyleSheet(
            f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid {BORDER};"
            f" border-radius: 8px; padding: 8px; font-family: Consolas, monospace; font-size: 12px;")
        layout.addWidget(self.log_view, 1)
        return view

    def _build_mg_notify_section(self):
        s = self.main_window.settings_store
        box = QVBoxLayout()
        box.setSpacing(8)

        self.mg_heading = QLabel()
        self.mg_heading.setStyleSheet(f"color: {TEXT}; font-size: 14px; font-weight: bold;")
        box.addWidget(self.mg_heading)

        self.mg_enable_cb = QCheckBox()
        self.mg_enable_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        self.mg_enable_cb.setChecked(bool(s.get("mg_notify_enabled", False)))
        self.mg_enable_cb.toggled.connect(self._on_mg_enabled_toggled)
        box.addWidget(self.mg_enable_cb)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.mg_key_label = QLabel()
        self.mg_key_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.mg_key_input = QLineEdit()
        self.mg_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.mg_key_input.setStyleSheet(_INPUT_STYLE)
        self.mg_key_input.setText(str(s.get("mg_notify_key", "") or ""))
        self.mg_key_input.editingFinished.connect(self._save_mg_key)
        self.mg_key_label.setBuddy(self.mg_key_input)
        self.mg_show_key_cb = QCheckBox()
        self.mg_show_key_cb.setStyleSheet(f"color: {TEXT}; font-size: 12px;")
        self.mg_show_key_cb.toggled.connect(
            lambda on: self.mg_key_input.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        self.mg_test_btn = QPushButton()
        self.mg_test_btn.setStyleSheet(_BTN_PLAIN)
        self.mg_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mg_test_btn.clicked.connect(self._send_mg_test)
        key_row.addWidget(self.mg_key_label)
        key_row.addWidget(self.mg_key_input, 1)
        key_row.addWidget(self.mg_show_key_cb)
        key_row.addWidget(self.mg_test_btn)
        box.addLayout(key_row)

        self.mg_status = QLabel()
        self.mg_status.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        self.mg_status.setWordWrap(True)
        self.mg_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.mg_status.setOpenExternalLinks(True)
        box.addWidget(self.mg_status)
        self._mg_status_is_result = False
        return box

    def _save_mg_key(self):
        key = self.mg_key_input.text().strip()
        if key != str(self.main_window.settings_store.get("mg_notify_key", "") or ""):
            self.main_window.settings_store.set("mg_notify_key", key)

    def _on_mg_enabled_toggled(self, checked):
        self._save_mg_key()
        self.main_window.settings_store.set("mg_notify_enabled", bool(checked))
        s = self.main_window.settings_store
        if checked and not self.mg_key_input.text().strip():
            self._set_mg_status(tr(s, "Paste your MG Notify API key so notifications can be sent."))
            self.mg_key_input.setFocus()
        else:
            self._set_mg_status(tr(s, "Phone notifications on.") if checked
                                else tr(s, "Phone notifications off."))

    def _send_mg_test(self):
        s = self.main_window.settings_store
        self._save_mg_key()
        key = self.mg_key_input.text().strip()
        if not key:
            self._set_mg_status(tr(s, "Paste your MG Notify API key first."))
            self.mg_key_input.setFocus()
            return
        self.mg_test_btn.setEnabled(False)
        self._set_mg_status(tr(s, "Sending test notification..."))
        server = str(s.get("mg_notify_server", "") or "").strip() or None
        bridge = self._mg_bridge
        mg_notify.send_async(
            key, "ColliderTalk",
            tr(s, "Test notification from ColliderTalk. Monitor notifications will arrive like this."),
            server=server,
            callback=lambda ok, text: bridge.result.emit(ok, text))

    def _on_mg_test_result(self, ok, text):
        s = self.main_window.settings_store
        self.mg_test_btn.setEnabled(True)
        if ok:
            self._set_mg_status(tr(s, "Test notification sent. Check your phone."))
        else:
            self._set_mg_status(tr(s, text))

    def _set_mg_status(self, text, announce=True):
        self._mg_status_is_result = bool(announce)
        self.mg_status.setText(text)
        if announce:
            self._announce(text)

    def _mg_hint_text(self):
        s = self.main_window.settings_store
        return tr(
            s, "MG Notify is free. Sign up at {link}, create an API key on the dashboard, "
               "and paste it here. Each monitor's \"Notify me when\" choices decide what is sent.",
            link=f'<a href="{mg_notify.SIGNUP_URL}" style="color: {ACCENT};">notify.mad-gamer.com</a>')

    # ------------------------------------------------------------------
    # List handling
    # ------------------------------------------------------------------
    def refresh(self):
        selected = self._current_monitor_id
        self.server_list.blockSignals(True)
        self.server_list.clear()
        monitors = self.monitor_store.monitors
        for m in monitors:
            status = self.monitor_service.status_of(m.id)
            mark = {
                "online": "[online]",
                "connecting": "[connecting]",
                "retrying": "[waiting]",
                "login_failed": "[login refused]",
                "paused": "[paused]",
                "stopped": "[stopped]",
            }.get(status, f"[{status}]")
            item = QListWidgetItem(f"{m.name}  —  {m.host}:{m.tcp_port}   {mark}")
            item.setData(Qt.ItemDataRole.UserRole, m.id)
            item.setToolTip(tr(self.main_window.settings_store,
                               "Double-click to connect and open this monitor"))
            self.server_list.addItem(item)
            if m.id == selected:
                item.setSelected(True)
        self.server_list.blockSignals(False)
        self.empty_hint.setVisible(not monitors)
        if not monitors:
            self.name_input.setText("")
        self._on_selection_changed()

    def _selected_monitor_id(self):
        item = self.server_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _select_monitor(self, monitor_id):
        """Select and scroll to the list row for a monitor id."""
        for i in range(self.server_list.count()):
            item = self.server_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == monitor_id:
                self.server_list.setCurrentItem(item)
                self.server_list.scrollToItem(item)
                return item
        return None

    def _on_selection_changed(self):
        monitor_id = self._selected_monitor_id()
        entry = self.monitor_store.by_id(monitor_id) if monitor_id else None
        has = entry is not None
        self.edit_btn.setEnabled(has)
        self.delete_btn.setEnabled(has)
        self.save_name_btn.setEnabled(has)
        self.name_input.setEnabled(has)
        if entry:
            self.name_input.setPlaceholderText(entry.name)
        else:
            self.name_input.setPlaceholderText("")

    # ------------------------------------------------------------------
    # Add / Edit / Delete
    # ------------------------------------------------------------------
    def _on_add_server(self):
        dialog = MonitorServerDialog(self, server_store=self.main_window.server_store)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_data:
            return
        data = dialog.result_data
        typed_name = self.name_input.text().strip()
        if data.get("server_id"):
            server = self.main_window.server_store.by_id(data["server_id"])
            entry = MonitorEntry.from_server(server, name=typed_name) if server else None
        else:
            entry = MonitorEntry(
                name=typed_name or data.get("name") or data["host"],
                host=data["host"], tcp_port=data["tcp_port"],
                udp_port=data["udp_port"], username=data.get("username", ""),
                password=data.get("password", ""), channel=data.get("channel", ""),
                encrypted=data.get("encrypted", False),
                nickname=data.get("nickname") or data.get("name") or "",
                statusmsg=data.get("statusmsg", ""),
                chanpassword=data.get("chanpassword", ""),
                auto_login=data.get("auto_login", False),
                hidden=data.get("hidden", False))
        if entry is None:
            return
        if typed_name:
            entry.name = typed_name
            entry.nickname = typed_name
        else:
            entry.nickname = data.get("nickname") or entry.nickname
        entry.statusmsg = data.get("statusmsg", getattr(entry, "statusmsg", ""))
        entry.chanpassword = data.get("chanpassword", getattr(entry, "chanpassword", ""))
        entry.auto_login = bool(data.get("auto_login", False))
        entry.hidden = bool(data.get("hidden", False))
        self.monitor_store.add(entry)
        # Keep the server on the Home list too, so the server is saved in
        # both lists and can be connected to directly.
        try:
            from list_sync import ensure_server_for_monitor
            server, _ = ensure_server_for_monitor(
                self.main_window.server_store, entry)
            if server is not None and not entry.server_id:
                entry.server_id = server.id
                self.monitor_store.update(entry)
            try:
                self.main_window.home_page.refresh_servers()
            except Exception:
                pass
        except Exception:
            pass
        self.monitor_service.sync()
        self.name_input.setText("")
        self.refresh()
        self._select_monitor(entry.id)
        self._announce(tr(self.main_window.settings_store,
                          "Monitor saved for {name}. Double-click it to connect.", name=entry.name))

    def _on_edit_server(self):
        monitor_id = self._selected_monitor_id()
        entry = self.monitor_store.by_id(monitor_id)
        if not entry:
            return
        dialog = MonitorServerDialog(self, server_store=self.main_window.server_store,
                                     entry=entry)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_data:
            return
        data = dialog.result_data
        entry.host = data["host"]
        entry.tcp_port = data["tcp_port"]
        entry.udp_port = data["udp_port"]
        entry.username = data.get("username", "")
        entry.password = data.get("password", "")
        entry.channel = data.get("channel", "")
        entry.encrypted = data.get("encrypted", False)
        entry.server_id = data.get("server_id")
        entry.nickname = data.get("nickname") or entry.nickname
        entry.statusmsg = data.get("statusmsg", "")
        entry.chanpassword = data.get("chanpassword", "")
        entry.auto_login = bool(data.get("auto_login", False))
        entry.hidden = bool(data.get("hidden", False))
        if data.get("name"):
            entry.name = data["name"]
        self.monitor_store.update(entry)
        self.monitor_service.update_monitor(entry)
        self.refresh()

    def _on_delete_server(self):
        monitor_id = self._selected_monitor_id()
        entry = self.monitor_store.by_id(monitor_id)
        if not entry:
            return
        answer = QMessageBox.question(
            self, tr(self.main_window.settings_store, "Delete Server"),
            tr(self.main_window.settings_store,
               "Stop monitoring {name} and remove it from the list?", name=entry.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.monitor_store.remove(monitor_id)
        self.monitor_service.remove_monitor(monitor_id)
        if self._current_monitor_id == monitor_id:
            self._back_to_list()
        self.refresh()

    def _on_save_monitor_name(self):
        monitor_id = self._selected_monitor_id()
        if not monitor_id:
            QMessageBox.information(
                self, tr(self.main_window.settings_store, "Monitor Name"),
                tr(self.main_window.settings_store,
                   "Select a server in the list first, then set its monitor name."))
            return
        name = self.name_input.text().strip()
        if not name:
            QMessageBox.information(
                self, tr(self.main_window.settings_store, "Monitor Name"),
                tr(self.main_window.settings_store, "Type a monitor name in the box first."))
            return
        entry = self.monitor_store.rename(monitor_id, name)
        if entry:
            self.monitor_service.update_monitor(entry)
            self.name_input.setText("")
            self.refresh()
            if self._current_monitor_id == monitor_id:
                self._fill_detail(entry)
            self._announce(tr(self.main_window.settings_store,
                              "Monitor name saved: {name}", name=name))

    # ------------------------------------------------------------------
    # Detail view
    # ------------------------------------------------------------------
    def _open_detail(self, item):
        monitor_id = item.data(Qt.ItemDataRole.UserRole)
        entry = self.monitor_store.by_id(monitor_id)
        if not entry:
            return
        # Double-click connects the monitor ("logs the com in") if it is
        # not already running; a running monitor just opens for viewing.
        if self.monitor_service.status_of(monitor_id) == "stopped":
            self.monitor_service.start_monitor(monitor_id)
            self._announce(tr(self.main_window.settings_store,
                              "Connecting monitor: {name}", name=entry.name))
        self._current_monitor_id = monitor_id
        self._fill_detail(entry)
        self.stack.setCurrentIndex(1)
        self._announce(tr(self.main_window.settings_store,
                          "Monitor opened: {name}", name=entry.name))

    def _back_to_list(self):
        self._current_monitor_id = None
        self.stack.setCurrentIndex(0)
        self.refresh()

    def _fill_detail(self, entry):
        self.detail_title.setText(f"{entry.name}  —  {entry.host}:{entry.tcp_port}")
        for key, cb in self.event_checks.items():
            cb.blockSignals(True)
            cb.setChecked(entry.event_enabled(key))
            cb.blockSignals(False)
        self._refresh_detail()

    def _refresh_detail(self):
        monitor_id = self._current_monitor_id
        if not monitor_id or self.stack.currentIndex() != 1:
            return
        entry = self.monitor_store.by_id(monitor_id)
        if not entry:
            self._back_to_list()
            return
        state = self.monitor_service.status_of(monitor_id)
        color = STATE_COLORS.get(state, TEXT_DIM)
        self.detail_status.setText(self.monitor_service.status_text_of(monitor_id))
        self.detail_status.setStyleSheet(f"font-size: 13px; font-weight: bold; color: {color};")
        running = state not in ("stopped",)
        self.start_stop_btn.setText(
            tr(self.main_window.settings_store, "Stop Monitoring") if running
            else tr(self.main_window.settings_store, "Start Monitoring"))

    def _toggle_monitoring(self):
        monitor_id = self._current_monitor_id
        if not monitor_id:
            return
        state = self.monitor_service.status_of(monitor_id)
        if state == "stopped":
            self.monitor_service.start_monitor(monitor_id)
        else:
            self.monitor_service.stop_monitor(monitor_id)
        self._refresh_detail()
        self.refresh()

    def _on_event_toggled(self, key, state):
        monitor_id = self._current_monitor_id
        if not monitor_id:
            return
        self.monitor_store.set_event(monitor_id, key,
                                     int(state) == Qt.CheckState.Checked.value)

    def _on_status_changed(self, monitor_id):
        if monitor_id == self._current_monitor_id:
            self._refresh_detail()
        self._refresh_list_marks()

    def _refresh_list_marks(self):
        for i in range(self.server_list.count()):
            item = self.server_list.item(i)
            monitor_id = item.data(Qt.ItemDataRole.UserRole)
            entry = self.monitor_store.by_id(monitor_id)
            if not entry:
                continue
            status = self.monitor_service.status_of(monitor_id)
            mark = {
                "online": "[online]",
                "connecting": "[connecting]",
                "retrying": "[waiting]",
                "login_failed": "[login refused]",
                "paused": "[paused]",
                "stopped": "[stopped]",
            }.get(status, f"[{status}]")
            base = item.text().split("   ")[0]
            item.setText(f"{base}   {mark}")

    def _on_log_event(self, note):
        if note.get("monitor_id") != self._current_monitor_id:
            return
        from .accessibility import append_line_keep_caret
        import html as _html
        append_line_keep_caret(self.log_view, _html.escape(f"[{note.get('time', '')}] {note.get('text', '')}"))

    # ------------------------------------------------------------------
    # Misc
    # ------------------------------------------------------------------
    def _announce(self, message):
        try:
            from .accessibility import announce
            announce(message)
        except Exception:
            pass

    def refresh_texts(self):
        s = self.main_window.settings_store
        self.title.setText(tr(s, "An Option to Add Monitors To servers To Be Notified!"))
        self.subtitle.setText(tr(
            s,
            "A monitor (TTCom) stays logged in to a server and tells you when something "
            "happens there. You can also have its notifications sent to your phone "
            "with MG Notify."))
        self.mg_heading.setText(tr(s, "Phone notifications (MG Notify)"))
        self.mg_enable_cb.setText(tr(s, "Send monitor notifications to my phone with MG Notify"))
        self.mg_key_label.setText(tr(s, "API key:"))
        self.mg_key_input.setAccessibleName(tr(s, "MG Notify API key"))
        self.mg_key_input.setPlaceholderText(tr(s, "Paste your MG Notify API key"))
        self.mg_show_key_cb.setText(tr(s, "Show key"))
        self.mg_test_btn.setText(tr(s, "Send Test Notification"))
        if not self._mg_status_is_result:
            self._set_mg_status(self._mg_hint_text(), announce=False)
        self.add_btn.setText(tr(s, "Add Server"))
        self.edit_btn.setText(tr(s, "Edit Server"))
        self.delete_btn.setText(tr(s, "Delete Server"))
        self.save_name_btn.setText(tr(s, "Save Monitor Name"))
        self.name_input.setPlaceholderText(tr(s, "Monitor (TTCom) name"))
        self.empty_hint.setText(tr(
            s, "No monitors yet. Click Add Server to save one to this list, "
               "then double-click it to connect."))
        self.back_btn.setText(tr(s, "Back"))
        self._events_label_widget.setText(tr(s, "Notify me when:"))
        self._log_label_widget.setText(tr(s, "Monitor activity:"))
        for key, cb in self.event_checks.items():
            cb.setText(tr(s, EVENT_LABELS[key]))
