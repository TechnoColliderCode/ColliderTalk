"""Account, moderation and server settings, scoped to the active session."""

from PySide6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QStackedWidget, QListWidget, QListWidgetItem, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QLineEdit,
    QComboBox, QMessageBox, QFormLayout, QGroupBox, QInputDialog, QCheckBox, QSpinBox, QPlainTextEdit, QTabWidget
)
from PySide6.QtCore import Qt, QTimer

from .admin_fields import AccountOptions, FlagList, LIMITS, LOG_EVENTS, scrollable
from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER, RED
from .i18n import tr
from .accessibility import announce

import config
from volume_log import volume_debug_log


def _dbg(msg):
    volume_debug_log(f"[srv-dialog v{config.APP_VERSION}] {msg}")


class ServerSettingsDialog(QDialog):
    def __init__(self, server_page):
        super().__init__(server_page)
        _dbg("dialog opened")
        self.server_page = server_page
        self.independent = getattr(server_page.main_window, 'independent', False)
        s = self.server_page.main_window.settings_store
        self.setWindowTitle(tr(s, "Server Settings"))
        self.setAccessibleDescription(tr(s, "Server Settings Description"))
        self.setMinimumSize(700, 500)
        self.setModal(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Left nav
        nav = QFrame()
        nav.setFixedWidth(220)
        nav.setStyleSheet(f"background: {BG_SECONDARY}; border-right: 1px solid {BORDER};")
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(0, 0, 0, 0)

        nav_header = QLabel(f"  {tr(s, 'Server Settings')}")
        nav_header.setFixedHeight(48)
        nav_header.setStyleSheet(f"font-weight: bold; font-size: 13px; border-bottom: 1px solid {BORDER}; color: {TEXT};")
        nav_layout.addWidget(nav_header)

        self.nav_list = QListWidget()
        self.nav_list.setAccessibleName(tr(s, "Server Settings Navigation"))
        self.nav_list.setAccessibleDescription(tr(s, "Navigate between server settings sections"))
        self.nav_list.setStyleSheet(f"""
            QListWidget {{
                background: transparent; border: none; outline: none; padding: 8px;
            }}
            QListWidget::item {{
                padding: 10px 12px; border-radius: 6px; margin: 2px 0; color: {TEXT_DIM};
            }}
            QListWidget::item:hover {{ background: {BG_TERTIARY}; color: {TEXT}; }}
            QListWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        nav_layout.addWidget(self.nav_list, 1)

        close_btn = QPushButton(tr(s, "Close"))
        close_btn.setAccessibleName(tr(s, "Close Server Settings"))
        close_btn.setAccessibleDescription(tr(s, "Close the server settings window"))
        close_btn.setStyleSheet(f"color: {TEXT_DIM}; padding: 10px 12px; text-align: left; border: none;")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.close)
        nav_layout.addWidget(close_btn)

        layout.addWidget(nav)

        # Content — one page per section, registered in display order
        self.content = QStackedWidget()
        self.content.setStyleSheet(f"background: {BG_SECONDARY};")

        self.user_accounts_page = self._build_user_accounts()
        self._add_page(tr(s, "User Accounts"), self.user_accounts_page)
        self.banned_users_page = self._build_banned_users()
        self._add_page(tr(s, "Banned Users"), self.banned_users_page)
        self.online_users_page = self._build_online_users()
        self._add_page(tr(s, "Online Users"), self.online_users_page)
        self.server_props_page = self._build_server_properties()
        self._add_page(tr(s, "Server Properties"), self.server_props_page)
        self.save_config_page = self._build_save_config()
        self._add_page(tr(s, "Save Configuration"), self.save_config_page)
        self.server_stats_page = self._build_server_stats()
        self._add_page(tr(s, "Server Statistics"), self.server_stats_page)

        # Non-blocking completion polling: server listings arrive via
        # events, so we never wait synchronously (that froze the UI).
        self._pending_fill = None
        self._poll_ticks = 0
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(120)
        self._poll_timer.timeout.connect(self._poll_pending)

        self.nav_list.currentRowChanged.connect(self._on_nav)
        self.nav_list.blockSignals(True)
        self.first_section = 0
        rights = getattr(server_page, "_server_rights", 0)
        if self.independent and not server_page.is_admin and rights:
            allowed = {i for i, mask in ((1, 64), (3, 2048)) if rights & mask}
            for i in range(self.nav_list.count()):
                self.nav_list.item(i).setHidden(i not in allowed)
            self.first_section = min(allowed)
        self.nav_list.setCurrentRow(self.first_section)
        self.content.setCurrentIndex(self.first_section)
        self.nav_list.blockSignals(False)

        layout.addWidget(self.content, 1)

    def _request_and_fill(self, begin_fn, fill_fn):
        client = self.server_page.main_window.client
        try:
            result = begin_fn()
            if self.independent:
                self._query_id = client._query_id
            _dbg(f"request issued, cmd result={result}")
            self._pending_fill = fill_fn
            self._poll_ticks = 0
            self._poll_timer.start()
        except Exception as exc:
            _dbg(f"request FAILED: {exc!r}")
            self._poll_timer.stop()
            self._pending_fill = None

    def _poll_pending(self):
        client = self.server_page.main_window.client
        self._poll_ticks += 1
        # Fill when the server finishes responding, or give up after ~6s
        done = getattr(client, "_cmd_complete", True)
        if not done and self._poll_ticks < 50:
            return
        fn, self._pending_fill = self._pending_fill, None
        accounts = len(getattr(client, "_user_accounts", []))
        bans = len(getattr(client, "_bans", []))
        _dbg(f"poll finished ticks={self._poll_ticks} complete={done} "
             f"accounts={accounts} bans={bans}")
        self._poll_timer.stop()
        if self.independent and (not done or not client or client._query_failed or client._query_id != self._query_id):
            announce(tr(self.server_page.main_window.settings_store, "Server listing unavailable. Refresh to retry."))
            return
        if fn:
            fn()

    def _add_page(self, name, widget):
        self.nav_list.addItem(QListWidgetItem(name))
        self.content.addWidget(widget)

    def _build_server_properties(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title = QLabel(tr(self.server_page.main_window.settings_store, "Server Properties"))
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        self.info_name = QLineEdit()
        self.info_name.setAccessibleName(tr(self.server_page.main_window.settings_store, "Server Name"))
        self.info_name.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "The display name of the server"))
        self.info_motd = QPlainTextEdit() if self.independent else QLineEdit()
        if self.independent:
            self.info_motd.setFixedHeight(90)
        self.info_motd.setAccessibleName(tr(self.server_page.main_window.settings_store, "Message of the Day"))
        self.info_motd.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "The message shown to users when they connect"))
        self.info_max_users = QLineEdit()
        self.info_max_users.setAccessibleName(tr(self.server_page.main_window.settings_store, "Maximum Users"))
        self.info_max_users.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "The maximum number of users allowed on the server"))

        for label_text, inp in [(tr(self.server_page.main_window.settings_store, "Server Name:"), self.info_name), (tr(self.server_page.main_window.settings_store, "MOTD:"), self.info_motd), (tr(self.server_page.main_window.settings_store, "Max Users:"), self.info_max_users)]:
            row = QHBoxLayout()
            lbl = QLabel(label_text)
            lbl.setFixedWidth(100)
            lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
            inp.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
            row.addWidget(lbl)
            row.addWidget(inp, 1)
            layout.addLayout(row)

        if self.independent:
            self.original = {}
            self.limits = {}
            form = QFormLayout()
            for key, label in LIMITS.items():
                field = QSpinBox()
                field.setRange(1 if key == "nUserTimeout" else 0, 2147483647)
                field.setAccessibleName(label)
                form.addRow(label, field)
                self.limits[key] = field
            self.auto_save = QCheckBox("Automatically save server configuration")
            form.addRow(self.auto_save)
            self.log_events = FlagList("Server log events", LOG_EVENTS)
            form.addRow("Server log events", self.log_events)
            self.version = QLabel()
            form.addRow("Server version and ports", self.version)
            layout.addLayout(form)

        save_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Save Changes"))
        save_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Save Server Properties"))
        save_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Save the updated server name, MOTD, and max users"))
        save_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        save_btn.setFixedWidth(140)
        save_btn.clicked.connect(self._save_server_info)
        layout.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
        return scrollable(w) if self.independent else w

    def _build_online_users(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        title = QLabel(tr(self.server_page.main_window.settings_store, "Online Users"))
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        self.online_table = QTableWidget()
        self.online_table.setColumnCount(5)
        self.online_table.setHorizontalHeaderLabels([
            tr(self.server_page.main_window.settings_store, "Nickname"),
            tr(self.server_page.main_window.settings_store, "Username"),
            tr(self.server_page.main_window.settings_store, "Channel"),
            tr(self.server_page.main_window.settings_store, "IP Address"),
            tr(self.server_page.main_window.settings_store, "User Type"),
        ])
        self.online_table.setAccessibleName(tr(self.server_page.main_window.settings_store, "Online Users List"))
        self.online_table.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "List of users currently connected to the server"))
        self.online_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.online_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.online_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.online_table.setStyleSheet(f"""
            QTableWidget {{ background: {BG_SECONDARY}; border: none; gridline-color: {BORDER}; color: {TEXT}; }}
            QTableWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        layout.addWidget(self.online_table, 1)
        if self.independent:
            actions = QPushButton("Participant Actions")
            actions.clicked.connect(self._online_actions)
            self.online_table.itemActivated.connect(self._online_actions)
            layout.addWidget(actions)
            refresh = QPushButton("Refresh Online Users")
            refresh.clicked.connect(self._refresh_online_users)
            layout.addWidget(refresh)
        return w

    def _build_save_config(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title = QLabel(tr(self.server_page.main_window.settings_store, "Save Configuration"))
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        desc = QLabel(tr(self.server_page.main_window.settings_store,
                         "Writes the server's current settings to its configuration file so they survive a server restart."))
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        layout.addWidget(desc)

        save_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Save Configuration Now"))
        save_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Save Configuration Now"))
        save_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Write the server settings to its configuration file"))
        save_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        save_btn.setFixedWidth(220)
        save_btn.clicked.connect(self._save_config)
        layout.addWidget(save_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        layout.addStretch()
        return w

    def _save_config(self):
        s = self.server_page.main_window.settings_store
        try:
            self.server_page.main_window.client.doSaveConfig()
            QMessageBox.information(self, tr(s, "Request sent"), tr(s, "Requested a configuration save."))
        except Exception as e:
            QMessageBox.warning(self, tr(s, "Error"), str(e))

    def _build_user_accounts(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        title = QLabel(tr(self.server_page.main_window.settings_store, "User Accounts"))
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        self.accounts_table = QTableWidget()
        self.accounts_table.setColumnCount(4)
        self.accounts_table.setHorizontalHeaderLabels([tr(self.server_page.main_window.settings_store, "Username"), tr(self.server_page.main_window.settings_store, "User Type"), tr(self.server_page.main_window.settings_store, "Rights"), tr(self.server_page.main_window.settings_store, "Note")])
        self.accounts_table.setAccessibleName(tr(self.server_page.main_window.settings_store, "User Accounts List"))
        self.accounts_table.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "List of user accounts on the server"))
        self.accounts_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.accounts_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.accounts_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.accounts_table.setStyleSheet(f"""
            QTableWidget {{ background: {BG_SECONDARY}; border: none; gridline-color: {BORDER}; color: {TEXT}; }}
            QTableWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        layout.addWidget(self.accounts_table, 1)

        btn_row = QHBoxLayout()
        add_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Add Account"))
        add_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Add User Account"))
        add_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Add a new user account to the server"))
        add_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 6px 14px; border-radius: 6px;")
        add_btn.clicked.connect(self._add_account)
        btn_row.addWidget(add_btn)
        if self.independent:
            self.add_account_btn = add_btn
            add_btn.setEnabled(False)
            edit = QPushButton("Edit Account")
            edit.clicked.connect(self._edit_account)
            btn_row.addWidget(edit)
            reload_accounts = QPushButton("Refresh Accounts")
            reload_accounts.clicked.connect(self._refresh_accounts)
            btn_row.addWidget(reload_accounts)
        delete_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Delete Account"))
        delete_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Delete User Account"))
        delete_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Delete the selected user account"))
        delete_btn.setStyleSheet(f"background: {RED}; color: white; padding: 6px 14px; border-radius: 6px;")
        delete_btn.clicked.connect(self._delete_account)
        btn_row.addWidget(delete_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        return w

    def _build_banned_users(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        title = QLabel(tr(self.server_page.main_window.settings_store, "Banned Users"))
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        self.bans_table = QTableWidget()
        self.bans_table.setColumnCount(4)
        self.bans_table.setHorizontalHeaderLabels([tr(self.server_page.main_window.settings_store, "IP Address"), tr(self.server_page.main_window.settings_store, "Username"), tr(self.server_page.main_window.settings_store, "Change Nickname"), tr(self.server_page.main_window.settings_store, "Ban Time")])
        self.bans_table.setAccessibleName(tr(self.server_page.main_window.settings_store, "Banned Users List"))
        self.bans_table.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "List of banned users on the server"))
        self.bans_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.bans_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.bans_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.bans_table.setStyleSheet(f"""
            QTableWidget {{ background: {BG_SECONDARY}; border: none; gridline-color: {BORDER}; color: {TEXT}; }}
            QTableWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        layout.addWidget(self.bans_table, 1)

        if self.independent:
            from .admin_fields import request_ban
            add_ban = QPushButton("Add Server Ban")
            add_ban.clicked.connect(lambda: request_ban(self, self.server_page))
            layout.addWidget(add_ban, alignment=Qt.AlignmentFlag.AlignLeft)
        unban_btn = QPushButton(tr(self.server_page.main_window.settings_store, "Unban Selected"))
        unban_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Unban Selected User"))
        unban_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Remove the selected user from the ban list"))
        unban_btn.setStyleSheet(f"background: {RED}; color: white; padding: 6px 14px; border-radius: 6px;")
        unban_btn.clicked.connect(self._unban_selected)
        layout.addWidget(unban_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        return w

    def _build_server_stats(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)

        title = QLabel(tr(self.server_page.main_window.settings_store, "Server Statistics"))
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        self.stats_labels = {}
        stats = [
            (tr(self.server_page.main_window.settings_store, "Total Bytes TX"), "bytes_tx"),
            (tr(self.server_page.main_window.settings_store, "Total Bytes RX"), "bytes_rx"),
            (tr(self.server_page.main_window.settings_store, "Voice Bytes TX"), "voice_bytes_tx"),
            (tr(self.server_page.main_window.settings_store, "Voice Bytes RX"), "voice_bytes_rx"),
            (tr(self.server_page.main_window.settings_store, "Users Served"), "users_served"),
            (tr(self.server_page.main_window.settings_store, "Users Peak"), "users_peak"),
        ]
        if self.independent:
            stats.append(("Uptime (ms)", "uptime_ms"))
            for name, key in (("Video", "video"), ("Desktop", "desktop"), ("Media", "media"), ("Files", "files")):
                stats.extend([(name + " bytes sent", key + "_tx"), (name + " bytes received", key + "_rx")])
        for label_text, key in stats:
            row = QHBoxLayout()
            lbl = QLabel(label_text)
            lbl.setFixedWidth(160)
            lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
            val = QLabel("—")
            val.setStyleSheet(f"color: {TEXT}; font-size: 14px; font-weight: bold;")
            self.stats_labels[key] = val
            row.addWidget(lbl)
            row.addWidget(val)
            layout.addLayout(row)

        layout.addStretch()
        return scrollable(w) if self.independent else w

    def _on_nav(self, idx):
        self.content.setCurrentIndex(idx)
        # Refresh the section being viewed so data is always current
        if idx == 0:
            self._refresh_accounts()
        elif idx == 1:
            self._refresh_bans()
        elif idx == 2:
            self._refresh_online_users()
        elif idx == 5:
            self._refresh_stats()

    def refresh(self):
        try:
            props = self.server_page.main_window.client.get_server_properties()
            if props:
                self.info_name.setText(props.get("szServerName", ""))
                if self.independent:
                    self.info_motd.setPlainText(props.get("szMOTDRaw", props.get("szMOTD", "")))
                    for key, field in self.limits.items():
                        field.setEnabled(key in props)
                        field.setValue(props.get(key, 0))
                    self.auto_save.setEnabled("bAutoSave" in props)
                    self.auto_save.setChecked(bool(props.get("bAutoSave")))
                    self.log_events.setEnabled("uServerLogEvents" in props)
                    self.log_events.load(props.get("uServerLogEvents", 0))
                    self.version.setText("{}  TCP {}  UDP {}".format(
                        props.get("szServerVersion", "-"), props.get("nTcpPort", "-"), props.get("nUdpPort", "-")))
                else:
                    self.info_motd.setText(props.get("szMOTD", ""))
                self.info_max_users.setText(str(props.get("nMaxUsers", 0)))
                if self.independent:
                    self.original = self._server_values()
        except Exception:
            announce("Server properties unavailable.")
        self._on_nav(self.nav_list.currentRow())

    def refresh_confirmed(self, section):
        # Avoid overwriting unsaved server properties or disturbing another tab.
        if section == "properties":
            current = self.server_page.main_window.client.get_server_properties()
            for key, value in getattr(self, "submitted", {}).items():
                if current.get(key) == value:
                    self.original[key] = value
        elif section == "accounts" and self.content.currentWidget() == self.user_accounts_page:
            self._refresh_accounts()
        elif section == "bans" and self.content.currentWidget() == self.banned_users_page:
            self._refresh_bans()

    def _refresh_accounts(self):
        client = self.server_page.main_window.client
        if self.independent:
            self.add_account_btn.setEnabled(False)
        self._request_and_fill(client.begin_list_user_accounts,
                               lambda: self._fill_accounts(list(getattr(client, "_user_accounts", []))))

    def _fill_accounts(self, accounts):
        s = self.server_page.main_window.settings_store
        if self.independent:
            self.add_account_btn.setEnabled(True)
        try:
            self.accounts_table.setUpdatesEnabled(False)
            self.accounts_table.blockSignals(True)
            self.accounts_table.setRowCount(len(accounts))
            type_names = {0: tr(s, "Disable"), 1: tr(s, "Default"),
                          2: tr(s, "Admin")}
            for i, acc in enumerate(accounts):
                utype_str = type_names.get(acc.get("user_type", 1), tr(s, "Unknown"))
                self.accounts_table.setItem(i, 0, QTableWidgetItem(acc.get("username", "")))
                self.accounts_table.item(i, 0).setData(Qt.ItemDataRole.UserRole, acc)
                self.accounts_table.setItem(i, 1, QTableWidgetItem(utype_str))
                self.accounts_table.setItem(i, 2, QTableWidgetItem(str(acc.get("user_rights", 0))))
                self.accounts_table.setItem(i, 3, QTableWidgetItem(acc.get("note", "")))
        except Exception:
            pass
        finally:
            self.accounts_table.blockSignals(False)
            self.accounts_table.setUpdatesEnabled(True)

    def _refresh_bans(self):
        client = self.server_page.main_window.client
        self._request_and_fill(client.begin_list_bans,
                               lambda: self._fill_bans(list(getattr(client, "_bans", []))))

    def _fill_bans(self, bans):
        try:
            self.bans_table.setUpdatesEnabled(False)
            self.bans_table.blockSignals(True)
            self.bans_table.setRowCount(len(bans))
            for i, ban in enumerate(bans):
                address = QTableWidgetItem(ban.get("ip_address", ""))
                address.setData(Qt.ItemDataRole.UserRole, dict(ban))
                self.bans_table.setItem(i, 0, address)
                self.bans_table.setItem(i, 1, QTableWidgetItem(ban.get("username", "")))
                self.bans_table.setItem(i, 2, QTableWidgetItem(ban.get("nickname", "")))
                self.bans_table.setItem(i, 3, QTableWidgetItem(ban.get("ban_time", "")))
        except Exception:
            pass
        finally:
            self.bans_table.blockSignals(False)
            self.bans_table.setUpdatesEnabled(True)

    def _online_actions(self, *_):
        from .user_actions import UserActions
        item = self.online_table.item(self.online_table.currentRow(), 0)
        if not item:
            announce("Select a participant first.")
            return
        uid, username, connection_id = item.data(Qt.ItemDataRole.UserRole)
        user = self.server_page.main_window.client.get_user(uid)
        if not user or user.get("username") != username or user.get("connection_id") != connection_id:
            announce("Participant left. Refreshing the list.")
            self._refresh_online_users()
            return
        position = self.online_table.visualItemRect(item).center()
        UserActions(self.server_page, user, self).exec_menu(self.online_table.viewport().mapToGlobal(position))

    def _refresh_online_users(self):
        try:
            users = self.server_page.main_window.client.server_users()
        except Exception:
            users = []
        try:
            channels = {c.get("channel_id"): c.get("name", "") for c in
                        self.server_page.main_window.client.channels()}
        except Exception:
            channels = {}
        type_names = {0: tr(self.server_page.main_window.settings_store, "Disable"),
                      1: tr(self.server_page.main_window.settings_store, "Default"),
                      2: tr(self.server_page.main_window.settings_store, "Admin")}
        self.online_table.setRowCount(len(users))
        for i, u in enumerate(users):
            self.online_table.setItem(i, 0, QTableWidgetItem(u.get("nickname", "")))
            self.online_table.item(i, 0).setData(Qt.ItemDataRole.UserRole, (u.get("user_id"), u.get("username"), u.get("connection_id")))
            if u.get("connection_id"):
                self.online_table.item(i, 0).setData(Qt.ItemDataRole.AccessibleTextRole,
                    f"{u.get('nickname', '')}, client {u.get('user_id')}")
            self.online_table.setItem(i, 1, QTableWidgetItem(u.get("username", "")))
            self.online_table.setItem(i, 2, QTableWidgetItem(channels.get(u.get("channel_id", 0), str(u.get("channel_id", "")))))
            self.online_table.setItem(i, 3, QTableWidgetItem(u.get("ip_address", "")))
            self.online_table.setItem(i, 4, QTableWidgetItem(type_names.get(u.get("user_type", 1), "")))

    def _refresh_stats(self):
        client = self.server_page.main_window.client
        self._request_and_fill(client.begin_query_server_stats,
                               lambda: self.update_stats(dict(getattr(client, "_server_stats", {}))))

    def _edit_account(self):
        item = self.accounts_table.item(self.accounts_table.currentRow(), 0)
        if not item:
            announce("Select an account first.")
            return
        self._add_account(account=item.data(Qt.ItemDataRole.UserRole))

    def _add_account(self, checked=False, *, account=None):
        client = self.server_page.main_window.client
        s = self.server_page.main_window.settings_store
        dlg = QDialog(self)
        dlg.finished.connect(dlg.deleteLater)
        dlg.setWindowTitle(tr(s, "Edit Account" if account else "Create Account"))
        dlg.setMinimumWidth(380)
        if self.independent:
            dlg.resize(550, 490)
            outer = QVBoxLayout(dlg)
            tabs = QTabWidget()
            outer.addWidget(tabs)
            general = QWidget()
            tabs.addTab(general, "Account")
            form = QFormLayout(general)
        else:
            form = QFormLayout(dlg)
        form.setContentsMargins(24, 24, 24, 24)
        form.setSpacing(12)

        username_edit = QLineEdit()
        username_edit.setObjectName("accountUsername")
        username_edit.setAccessibleName(tr(s, "Username"))
        username_edit.setAccessibleDescription(tr(s, "The username for the new account"))
        username_edit.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        form.addRow(tr(s, "Username:"), username_edit)

        password_edit = QLineEdit()
        password_edit.setObjectName("accountPassword")
        password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        password_edit.setAccessibleName(tr(s, "Password"))
        password_edit.setAccessibleDescription(tr(s, "The password for the new account"))
        password_edit.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        form.addRow(tr(s, "Password:"), password_edit)

        type_combo = QComboBox()
        type_combo.setAccessibleName(tr(s, "User Type"))
        type_combo.setAccessibleDescription(tr(s, "The permission level for the new account"))
        type_combo.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        type_combo.addItems([tr(s, "Default"), tr(s, "Admin"), tr(s, "Disable")])
        form.addRow(tr(s, "User Type:"), type_combo)
        if self.independent:
            options = AccountOptions(account or {}, client)
            tabs.addTab(scrollable(options), "Permissions and limits")
            if account:
                username_edit.setText(account["username"])
                username_edit.setReadOnly(True)
                type_combo.setCurrentIndex([1, 2, 0].index(account["user_type"]))
                password_edit.setAccessibleName("Re-enter or replace password")
                note = QLabel("Enter the existing password to keep it, or enter a new password. "
                              "Passwords are never filled from the account list.")
                note.setWordWrap(True)
                form.addRow(note)

        btn_row = QHBoxLayout()
        cancel_btn = QPushButton(tr(s, "Cancel"))
        cancel_btn.setAccessibleName(tr(s, "Cancel"))
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(cancel_btn)
        create_btn = QPushButton(tr(s, "Save Changes" if account else "Create"))
        create_btn.setAccessibleName(dlg.windowTitle())
        create_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        create_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(create_btn)
        if self.independent:
            outer.addLayout(btn_row)
        else:
            form.addRow(btn_row)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        username = account["username"] if account else username_edit.text().strip()
        password = password_edit.text()
        password_edit.clear()
        type_idx = type_combo.currentIndex()
        if not username and not account:
            QMessageBox.information(self, tr(s, "Create Account"), tr(s, "Username is required."))
            return

        user_type = [1, 2, 0][type_idx]  # Default=1, Admin=2, Disable=0
        try:
            extra = {}
            if self.independent:
                if client is not self.server_page.main_window.client:
                    return
                # Confirming an edit runs a nested event loop that disposes the closed form.
                extra = options.values()
                existing = getattr(client, "_user_accounts", [])
                if not account and not self.add_account_btn.isEnabled():
                    raise ValueError("Refresh the account list before adding an account.")
                if account:
                    if account not in existing:
                        raise ValueError("The account list changed. Refresh and select the account again.")
                    if not password:
                        raise ValueError("Re-enter or replace the password to edit this account.")
                    if QMessageBox.question(self, "Edit Account", f"Replace the settings and password for {username}?",
                                            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                            QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                        return
                elif any(row["username"].casefold() == username.casefold() for row in existing):
                    raise ValueError("That account already exists. Use Edit Account.")
                if client is not self.server_page.main_window.client:
                    return
            client.create_user_account(username, password, user_type, **extra)
        except Exception as e:
            QMessageBox.warning(self, tr(s, "Error"), str(e))
            return
        if self.independent:
            return
        announce(tr(s, "Account added."))
        self._refresh_accounts()

    def _delete_account(self):
        s = self.server_page.main_window.settings_store
        row = self.accounts_table.currentRow()
        item = self.accounts_table.item(row, 0) if row >= 0 else None
        if item is None:
            QMessageBox.information(self, tr(s, "Delete Account"), tr(s, "Select an account first."))
            return
        client = self.server_page.main_window.client
        username = item.text()
        account = item.data(Qt.ItemDataRole.UserRole)
        if self.independent and account not in client._user_accounts:
            announce("Account list changed. Refresh and select the account again.")
            return
        reply = QMessageBox.question(
            self, tr(s, "Delete Account"),
            tr(s, "Delete account \"{name}\"?", name=username),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            if self.independent and (client is not self.server_page.main_window.client or account not in client._user_accounts):
                announce("The session or account changed. Reopen the account list.")
                return
            client.delete_user_account(username)
            if self.independent:
                return
        except Exception as e:
            QMessageBox.warning(self, tr(s, "Error"), str(e))
            return
        self._refresh_accounts()

    def _unban_selected(self):
        s = self.server_page.main_window.settings_store
        row = self.bans_table.currentRow()
        item = self.bans_table.item(row, 0) if row >= 0 else None
        if item is None:
            QMessageBox.information(self, tr(s, "Unban Selected"), tr(s, "Select a ban first."))
            return
        ip = item.text()
        try:
            client = self.server_page.main_window.client
            if self.independent:
                ban = item.data(Qt.ItemDataRole.UserRole)
                if not ban or client._ban_scope != 0 or ban not in client._bans:
                    announce(tr(s, "Ban list changed. Refresh and select the entry again."))
                    self._refresh_bans()
                    return
                client.unban_banned_entry(ban)
                return
            client.doUnBanUser(ip, 0)
        except Exception as e:
            QMessageBox.warning(self, tr(s, "Error"), str(e))
            return
        self._refresh_bans()

    def update_stats(self, stats):
        for key, label in self.stats_labels.items():
            value = stats.get(key)
            label.setText("—" if value is None else str(value))

    def _server_values(self):
        values = dict(szServerName=self.info_name.text(), nMaxUsers=int(self.info_max_users.text()))
        if not 1 <= values["nMaxUsers"] <= 2147483647:
            raise ValueError("Maximum users must be a positive integer.")
        if self.independent:
            values.update(szMOTDRaw=self.info_motd.toPlainText(), bAutoSave=int(self.auto_save.isChecked()),
                          uServerLogEvents=self.log_events.value())
            values.update({key: field.value() for key, field in self.limits.items()})
        else:
            values["szMOTD"] = self.info_motd.text()
        return values

    def _save_server_info(self):
        client = self.server_page.main_window.client
        try:
            props = self._server_values()
            if self.independent:
                if not self.original:
                    raise ValueError("Reopen Server Settings to reload these properties.")
                changes = {k: v for k, v in props.items() if self.original[k] != v}
                if not changes:
                    announce("No server settings changed.")
                    return
                current = client.get_server_properties()
                if any(current.get(k) not in (self.original[k], v) for k, v in changes.items()):
                    raise ValueError("Settings changed on the server. Reopen Server Settings to review them.")
                self.submitted = changes
                client.update_server(changes)
                return
            client.update_server(props)
            QMessageBox.information(self, tr(self.server_page.main_window.settings_store, "Request sent"), tr(self.server_page.main_window.settings_store, "Server update requested."))
        except Exception as e:
            QMessageBox.warning(self, tr(self.server_page.main_window.settings_store, "Error"), str(e))
