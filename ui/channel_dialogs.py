"""Dialogs for channel options and user actions on the server page."""

from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGridLayout, QLabel, QLineEdit,
    QPushButton, QMessageBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QCheckBox, QComboBox, QSpinBox, QGroupBox, QTabWidget, QWidget,
)
from PySide6.QtWidgets import QApplication

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER, RED
from .accessibility import announce
from .i18n import tr


_STYLE = (
    f"QDialog {{ background: {BG_SECONDARY}; color: {TEXT}; }}"
    f"QLabel {{ color: {TEXT}; }}"
    f"QLineEdit, QComboBox, QSpinBox {{ background: {BG_TERTIARY}; color: {TEXT}; "
    f"border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 10px; }}"
    f"QPushButton {{ background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid {BORDER}; "
    f"border-radius: 6px; padding: 7px 14px; }}"
    f"QPushButton:hover {{ background: {ACCENT}; color: #000; }}"
    f"QPushButton:focus {{ border: 2px solid #ffffff; }}"
    f"QPushButton:disabled {{ color: {TEXT_DIM}; }}"
    f"QTableWidget {{ background: {BG_SECONDARY}; color: {TEXT}; "
    f"border: 1px solid {BORDER}; gridline-color: {BORDER}; }}"
)


def _button(text, name, parent=None, danger=False):
    btn = QPushButton(text, parent)
    btn.setAccessibleName(name)
    btn.setAccessibleDescription(name)
    btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    if danger:
        btn.setStyleSheet(
            f"QPushButton {{ background: {RED}; color: white; border: none; "
            "border-radius: 6px; padding: 7px 14px; }"
            "QPushButton:focus { border: 2px solid #ffffff; }")
    return btn


class ChannelPropertiesDialog(QDialog):
    """Edit channel name, topic, password, max users, and permanent flag."""

    def __init__(self, parent, server_page, channel_id):
        super().__init__(parent)
        self.server_page = server_page
        self.channel_id = int(channel_id)
        self.store = server_page.main_window.settings_store
        self.client = server_page.main_window.client
        self.setWindowTitle(tr(self.store, "Channel Properties"))
        self.setMinimumWidth(430)
        self.setStyleSheet(_STYLE)
        self.setAccessibleName(tr(self.store, "Channel Properties"))

        details = None
        try:
            details = self.client.channel_details(self.channel_id)
        except Exception:
            details = None
        if details is None:
            details = {}
            try:
                for ch in self.client.channels():
                    if int(ch.get("channel_id", 0)) == self.channel_id:
                        details = ch
                        break
            except Exception:
                pass
        self._has_password = bool(details.get("has_password", False))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        title = QLabel(tr(self.store, "Channel Properties"))
        title.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit(str(details.get("name", "") or ""), self)
        self.name_edit.setAccessibleName(tr(self.store, "Channel name"))
        self.name_edit.setAccessibleDescription(tr(self.store, "Name of the channel"))
        form.addRow(tr(self.store, "Name:"), self.name_edit)

        self.topic_edit = QLineEdit(str(details.get("topic", "") or ""), self)
        self.topic_edit.setAccessibleName(tr(self.store, "Topic"))
        self.topic_edit.setAccessibleDescription(tr(self.store, "Topic of the channel"))
        form.addRow(tr(self.store, "Topic:"), self.topic_edit)

        self.password_edit = QLineEdit(self)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText(tr(self.store, "Leave blank to keep the current password"))
        self.password_edit.setAccessibleName(tr(self.store, "Password"))
        self.password_edit.setAccessibleDescription(
            tr(self.store, "New channel password. Leave blank to keep the current password."))
        form.addRow(tr(self.store, "Password:"), self.password_edit)

        self.show_password_cb = QCheckBox(tr(self.store, "Show password"), self)
        self.show_password_cb.setAccessibleName(tr(self.store, "Show password"))
        self.show_password_cb.setAccessibleDescription(tr(self.store, "Show the channel password as text"))
        self.show_password_cb.toggled.connect(self._toggle_password_visibility)
        form.addRow("", self.show_password_cb)

        self.remove_password_cb = QCheckBox(tr(self.store, "Remove password"), self)
        self.remove_password_cb.setAccessibleName(tr(self.store, "Remove password"))
        self.remove_password_cb.setAccessibleDescription(
            tr(self.store, "Remove the password so anyone can join this channel"))
        self.remove_password_cb.setVisible(self._has_password)
        form.addRow("", self.remove_password_cb)

        self.max_users_spin = QSpinBox(self)
        self.max_users_spin.setRange(0, 10000)
        self.max_users_spin.setValue(int(details.get("max_users", 0) or 0))
        self.max_users_spin.setSpecialValueText(tr(self.store, "No limit"))
        self.max_users_spin.setAccessibleName(tr(self.store, "Maximum Users"))
        self.max_users_spin.setAccessibleDescription(
            tr(self.store, "Maximum number of users in the channel. Zero means no limit."))
        form.addRow(tr(self.store, "Maximum Users:"), self.max_users_spin)

        self.permanent_cb = QCheckBox(tr(self.store, "Permanent Channel"), self)
        self.permanent_cb.setChecked(bool(details.get("permanent", False)))
        self.permanent_cb.setAccessibleName(tr(self.store, "Permanent Channel"))
        self.permanent_cb.setAccessibleDescription(
            tr(self.store, "Keep the channel after everyone leaves it"))
        form.addRow("", self.permanent_cb)
        self.independent = getattr(server_page.main_window, "independent", False)
        if self.independent:
            from .admin_fields import scrollable
            self.initial = details
            self.root = not details.get("parent_id")
            self.name_edit.setReadOnly(self.root)
            self.permanent_cb.setEnabled(not self.root)
            tabs = QTabWidget()
            general = QWidget()
            general.setLayout(form)
            tabs.addTab(general, "General")
            tabs.addTab(scrollable(self._advanced(details)), "Channel modes and limits")
            layout.addWidget(tabs)
            self.resize(570, 545)
        else:
            layout.addLayout(form)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel_btn = _button(tr(self.store, "Cancel"), tr(self.store, "Cancel"), self)
        cancel_btn.clicked.connect(self.reject)
        row.addWidget(cancel_btn)
        self.save_btn = _button(tr(self.store, "Save Changes"), tr(self.store, "Save Changes"), self)
        self.save_btn.setStyleSheet(
            f"QPushButton {{ background: {ACCENT}; color: #000; font-weight: bold; "
            "border: none; border-radius: 6px; padding: 7px 14px; }"
            "QPushButton:focus { border: 2px solid #ffffff; }")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        layout.addLayout(row)

    def _advanced(self, details):
        from .admin_fields import FlagList
        panel = QWidget()
        form = QFormLayout(panel)
        self.modes = FlagList("Channel modes", (
            "Single transmitter", "Classroom", "Operator receive only", "Disable voice activation",
            "Disable recording", "Hidden channel"), details.get("channel_type", 0) >> 1)
        form.addRow("Channel modes", self.modes)
        self.op_password = QLineEdit()
        self.op_password.setAccessibleName("New operator password, leave blank to keep")
        self.op_password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("New operator password", self.op_password)
        self.clear_op = QCheckBox("Remove operator password")
        self.clear_op.toggled.connect(self.op_password.setDisabled)
        form.addRow(self.clear_op)
        from .channel_codec import CodecPicker
        picker = CodecPicker(details.get("audiocodec") or "")
        self.codec = picker.combo
        form.addRow("Audio codec", picker)
        enabled, target = details.get("audiocfg", (0, 0))
        self.channel_agc = QCheckBox("Request automatic microphone gain for this channel")
        self.channel_agc.setChecked(bool(enabled))
        form.addRow(self.channel_agc)
        self.gain_target = QSpinBox()
        self.gain_target.setAccessibleName("Channel automatic gain target")
        self.gain_target.setRange(1, 32000)
        self.gain_target.setSingleStep(1000)
        self.gain_target.setValue(target or 9600)
        self.gain_target.setEnabled(bool(enabled))
        self.channel_agc.toggled.connect(self.gain_target.setEnabled)
        form.addRow("Gain target", self.gain_target)
        self.original_agc = (int(enabled), self.gain_target.value())
        self.extra = {}
        for key, name, default in (("voicetot", "Voice time limit (ms)", 0),
                                   ("mediafiletot", "Media time limit (ms)", 0),
                                   ("switchdelay", "Transmitter switch delay (ms)", 500),
                                   ("userdata", "Channel user data", 0)):
            field = QSpinBox()
            field.setAccessibleName(name)
            field.setRange(-2147483648 if key == "userdata" else 0, 2147483647)
            field.setValue(details.get(key, default))
            self.extra[key] = (field, field.value())
            form.addRow(name, field)
        self.quota = QLineEdit(str(details.get("disk_quota", 0)))
        self.quota.setAccessibleName("Disk quota in bytes")
        form.addRow("Disk quota (bytes)", self.quota)
        return panel

    def _advanced_values(self):
        if self.client is not self.server_page.main_window.client:
            raise ValueError("Session changed. Reopen channel properties.")
        changes = {k: field.value() for k, (field, old) in self.extra.items() if field.value() != old}
        modes = self.modes.value() << 1
        mask = (self.initial.get("channel_type", 0) ^ modes) & 0x7e
        if mask:
            changes.update(modes=modes, mode_mask=mask)
        if "switchdelay" in changes and not modes & 2:
            raise ValueError("Switch delay requires single transmitter mode.")
        if self.codec.currentIndex():
            changes["audiocodec"] = self.codec.currentData()
        enabled = int(self.channel_agc.isChecked())
        if enabled != self.original_agc[0] or (enabled and self.gain_target.value() != self.original_agc[1]):
            changes["audiocfg"] = [enabled, self.gain_target.value() if enabled else 0]
        if self.clear_op.isChecked() or self.op_password.text():
            changes["oppassword"] = "" if self.clear_op.isChecked() else self.op_password.text()
        quota = int(self.quota.text())
        if not 0 <= quota < 2 ** 63:
            raise ValueError("Invalid disk quota.")
        if quota != self.initial.get("disk_quota", 0):
            changes["diskquota"] = quota
        return changes

    def _toggle_password_visibility(self, checked):
        mode = QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        self.password_edit.setEchoMode(mode)

    def _save(self):
        name = self.name_edit.text().strip()
        if not name and not (self.independent and self.root):
            QMessageBox.warning(self, tr(self.store, "Channel Properties"),
                                tr(self.store, "Channel name is required."))
            return
        fields = {
            "name": name,
            "topic": self.topic_edit.text(),
            "max_users": int(self.max_users_spin.value()),
            "permanent": bool(self.permanent_cb.isChecked()),
        }
        if self.remove_password_cb.isChecked():
            fields["password"] = ""
        elif self.password_edit.text():
            fields["password"] = self.password_edit.text()
        try:
            if self.independent:
                fields = {k: v for k, v in fields.items() if v != self.initial.get(k)}
                if self.root:
                    fields.pop("name", None)
                    fields.pop("permanent", None)
                fields.update(self._advanced_values())
                if not fields:
                    self.reject()
                    return
            result = self.client.update_channel(self.channel_id, fields)
        except Exception as e:
            QMessageBox.warning(self, tr(self.store, "Error"), str(e))
            return
        if not result:
            QMessageBox.warning(self, tr(self.store, "Channel Properties"),
                                tr(self.store, "Could not update channel properties."))
            return
        msg = tr(self.store, "Channel changes requested.")
        announce(msg)
        self.accept()


class ChannelBannedUsersDialog(QDialog):
    """List and remove bans for one channel."""

    def __init__(self, parent, server_page, channel_id):
        super().__init__(parent)
        self.server_page = server_page
        self.channel_id = int(channel_id)
        self.store = server_page.main_window.settings_store
        self.client = server_page.main_window.client
        self._bans = []
        self.independent = getattr(server_page.main_window, "independent", False)
        self._ticks = 0
        self.setWindowTitle(tr(self.store, "Channel Banned Users"))
        self.setMinimumSize(590, 380)
        self.setStyleSheet(_STYLE)
        self.setAccessibleName(tr(self.store, "Channel Banned Users"))
        self.setAccessibleDescription(
            tr(self.store, "List of users banned from this channel"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        title = QLabel(tr(self.store, "Channel Banned Users"))
        title.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)
        self.status_label = QLabel(tr(self.store, "Loading banned users..."), self)
        self.status_label.setStyleSheet(f"color: {TEXT_DIM};")
        self.status_label.setAccessibleName(tr(self.store, "Loading banned users..."))
        layout.addWidget(self.status_label)

        self.table = QTableWidget(self)
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels([
            tr(self.store, "IP Address"), tr(self.store, "Username"),
            tr(self.store, "Nickname"), tr(self.store, "Ban Time")])
        self.table.setAccessibleName(tr(self.store, "Channel Banned Users List"))
        self.table.setAccessibleDescription(tr(self.store, "Banned users in this channel"))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)

        row = QHBoxLayout()
        if self.independent:
            add_ban = QPushButton("Add Channel Ban")
            add_ban.clicked.connect(self._add_ban)
            row.addWidget(add_ban)
        self.unban_btn = _button(tr(self.store, "Unban Selected"), tr(self.store, "Unban Selected"),
                                 self, danger=True)
        self.unban_btn.setEnabled(False)
        self.unban_btn.clicked.connect(self._unban_selected)
        row.addWidget(self.unban_btn)
        row.addStretch(1)
        close_btn = _button(tr(self.store, "Close"), tr(self.store, "Close"), self)
        close_btn.clicked.connect(self.accept)
        row.addWidget(close_btn)
        layout.addLayout(row)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(120)
        self._poll_timer.timeout.connect(self._poll)
        self.finished.connect(self._poll_timer.stop)
        self._request_bans()

    def _add_ban(self):
        from .admin_fields import request_ban
        if self.client is self.server_page.main_window.client and request_ban(self, self.server_page, self.channel_id):
            self._request_bans()

    def _request_bans(self):
        try:
            self.unban_btn.setEnabled(False)
            self.client.begin_list_bans(self.channel_id)
            if self.independent:
                self._query_id = self.client._query_id
            self._ticks = 0
            self._poll_timer.start()
        except Exception as e:
            self.status_label.setText(tr(self.store, "Could not load banned users."))
            self.status_label.setAccessibleName(self.status_label.text())
            announce(self.status_label.text())
            _ = e

    def _poll(self):
        self._ticks += 1
        done = getattr(self.client, "_cmd_complete", True)
        if not done and self._ticks < 50:
            return
        self._poll_timer.stop()
        if self.independent and (not done or self.client is not self.server_page.main_window.client
                                 or self.client._query_failed or self.client._query_id != self._query_id
                                 or self.client._ban_scope != self.channel_id):
            self._bans.clear()
            self.table.setRowCount(0)
            self.status_label.setText(tr(self.store, "Ban list unavailable. Reopen the dialog to refresh."))
            self.status_label.setAccessibleName(self.status_label.text())
            announce(self.status_label.text())
            return
        self._bans = list(getattr(self.client, "_bans", []) or [])
        self._fill()

    def _fill(self):
        self.table.setRowCount(len(self._bans))
        for i, ban in enumerate(self._bans):
            self.table.setItem(i, 0, QTableWidgetItem(str(ban.get("ip_address", "") or "")))
            self.table.setItem(i, 1, QTableWidgetItem(str(ban.get("username", "") or "")))
            self.table.setItem(i, 2, QTableWidgetItem(str(ban.get("nickname", "") or "")))
            self.table.setItem(i, 3, QTableWidgetItem(str(ban.get("ban_time", "") or "")))
        if self._bans:
            self.table.selectRow(0)
            self.unban_btn.setEnabled(True)
            msg = tr(self.store, "{count} banned user(s).", count=len(self._bans))
        else:
            self.unban_btn.setEnabled(False)
            msg = tr(self.store, "No banned users in this channel.")
        self.status_label.setText(msg)
        self.status_label.setAccessibleName(msg)
        announce(msg)

    def _unban_selected(self):
        row = self.table.currentRow()
        if row < 0 or row >= len(self._bans):
            msg = tr(self.store, "Select a ban first.")
            announce(msg)
            QMessageBox.information(self, tr(self.store, "Unban Selected"), msg)
            return
        ban = self._bans[row]
        if self.independent:
            if self.client is not self.server_page.main_window.client:
                self.reject()
                return
            if self.client._ban_scope != self.channel_id or ban not in self.client._bans:
                announce(tr(self.store, "Ban list changed. Select the entry again."))
                self._request_bans()
                return
        try:
            self.client.unban_banned_entry(ban)
        except Exception as e:
            QMessageBox.warning(self, tr(self.store, "Error"), str(e))
            return
        name = ban.get("username") or ban.get("nickname") or ban.get("ip_address") or "?"
        if self.independent:
            # Queue a fresh listing behind the unban. Keep the row until the server responds.
            self._request_bans()
            return
        self._bans.pop(row)
        self.table.removeRow(row)
        if self._bans:
            self.table.selectRow(min(row, len(self._bans) - 1))
        self.unban_btn.setEnabled(bool(self._bans))
        msg = tr(self.store, "Unban request sent for {name}.", name=name)
        announce(msg)
        self.status_label.setText(msg)
        self.status_label.setAccessibleName(msg)


class ShareChannelDialog(QDialog):
    """Create and copy a tt:// link that opens the server and channel."""

    def __init__(self, parent, server_page, channel_id):
        super().__init__(parent)
        self.server_page = server_page
        self.channel_id = int(channel_id)
        self.store = server_page.main_window.settings_store
        self.client = server_page.main_window.client
        self.entry = getattr(server_page, "current_server", None)
        self.setWindowTitle(tr(self.store, "Share Channel"))
        self.setMinimumWidth(500)
        self.setStyleSheet(_STYLE)
        self.setAccessibleName(tr(self.store, "Share Channel"))
        self.setAccessibleDescription(tr(self.store, "Create a TeamTalk link for this channel"))

        try:
            self.channel_path = self.client.channel_path(self.channel_id)
        except Exception:
            self.channel_path = ""
        if not self.channel_path:
            try:
                chans = {int(c.get("channel_id", 0)): c for c in self.client.channels()}
                parts = []
                cur = self.channel_id
                seen = set()
                while cur and cur in chans and cur not in seen:
                    seen.add(cur)
                    parts.append(str(chans[cur].get("name", "") or ""))
                    cur = int(chans[cur].get("parent_id", 0) or 0)
                if parts:
                    self.channel_path = "/" + "/".join(reversed(parts))
            except Exception:
                pass

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        title = QLabel(tr(self.store, "Share Channel"))
        title.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)
        desc = QLabel(tr(self.store, "Send this link to another ColliderTalk or TeamTalk user."))
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color: {TEXT_DIM};")
        layout.addWidget(desc)

        form = QFormLayout()
        form.setSpacing(10)
        self.username_edit = QLineEdit(getattr(self.entry, "username", "") or "", self)
        self.username_edit.setAccessibleName(tr(self.store, "Username"))
        self.username_edit.setAccessibleDescription(tr(self.store, "Username to include in the link"))
        form.addRow(tr(self.store, "Username:"), self.username_edit)

        self.password_edit = QLineEdit(getattr(self.entry, "password", "") or "", self)
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setAccessibleName(tr(self.store, "Password"))
        self.password_edit.setAccessibleDescription(tr(self.store, "Password to include in the link"))
        form.addRow(tr(self.store, "Password:"), self.password_edit)

        self.show_password_cb = QCheckBox(tr(self.store, "Show password"), self)
        self.show_password_cb.toggled.connect(
            lambda checked: self.password_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password))
        form.addRow("", self.show_password_cb)
        layout.addLayout(form)

        link_row = QHBoxLayout()
        self.link_edit = QLineEdit(self)
        self.link_edit.setReadOnly(True)
        self.link_edit.setAccessibleName(tr(self.store, "Channel link"))
        self.link_edit.setAccessibleDescription(tr(self.store, "Link to this channel"))
        link_row.addWidget(self.link_edit, 1)
        self.copy_btn = _button(tr(self.store, "Copy"), tr(self.store, "Copy link"), self)
        self.copy_btn.clicked.connect(self._copy_link)
        link_row.addWidget(self.copy_btn)
        layout.addLayout(link_row)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close_btn = _button(tr(self.store, "Close"), tr(self.store, "Close"), self)
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

        self.username_edit.textChanged.connect(self._update_link)
        self.password_edit.textChanged.connect(self._update_link)
        self._update_link()

    def _update_link(self, *_args):
        entry = self.entry
        host = getattr(entry, "host", "") if entry else ""
        tcp = getattr(entry, "tcp_port", 10333) if entry else 10333
        udp = getattr(entry, "udp_port", 10333) if entry else 10333
        encrypted = 1 if (entry and getattr(entry, "encrypted", False)) else 0
        link = f"tt://{host}?tcpport={tcp}&udpport={udp}&encrypted={encrypted}"
        username = self.username_edit.text()
        password = self.password_edit.text()
        if username:
            link += "&username=" + quote(username, safe="")
        if password:
            link += "&password=" + quote(password, safe="")
        if self.channel_path:
            link += "&channel=" + quote(self.channel_path, safe="")
        self.link_edit.setText(link)

    def _copy_link(self):
        QApplication.clipboard().setText(self.link_edit.text())
        msg = tr(self.store, "Link copied to clipboard.")
        announce(msg)
        self.copy_btn.setAccessibleDescription(msg)


class TransmissionControlDialog(QDialog):
    """Allow or block a user's streams in one channel (TeamTalk transmitUsers)."""

    def __init__(self, parent, server_page, user):
        super().__init__(parent)
        from teamtalk_values import StreamType
        self.server_page = server_page
        self.user = dict(user or {})
        self.store = server_page.main_window.settings_store
        self.client = server_page.main_window.client
        self.user_id = int(self.user.get("user_id", 0) or 0)
        self.channel_id = int(self.user.get("channel_id", 0) or 0) or int(
            getattr(server_page, "current_channel_id", 0) or 0)
        self.name = self.user.get("nickname") or self.user.get("username") or "User"
        self.setWindowTitle(tr(self.store, "Transmission Control"))
        self.setMinimumWidth(430)
        self.setStyleSheet(_STYLE)
        self.setAccessibleName(tr(self.store, "Transmission Control"))
        self.setAccessibleDescription(
            tr(self.store, "Choose which streams {name} may send in this channel.", name=self.name))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        title = QLabel(tr(self.store, "Transmission Control"))
        title.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)
        channel_name = ""
        try:
            details = self.client.channel_details(self.channel_id) or {}
            channel_name = details.get("name", "") or ""
        except Exception:
            channel_name = ""
        info_text = tr(self.store, "Allow {name} to transmit in {channel}.",
                       name=self.name, channel=channel_name or tr(self.store, "this channel"))
        info = QLabel(info_text, self)
        info.setWordWrap(True)
        info.setStyleSheet(f"color: {TEXT_DIM};")
        layout.addWidget(info)

        self.streams = [
            ("Voice", int(StreamType.STREAMTYPE_VOICE)),
            ("Video", int(StreamType.STREAMTYPE_VIDEOCAPTURE)),
            ("Desktop", int(StreamType.STREAMTYPE_DESKTOP)),
            ("Media Files", int(StreamType.STREAMTYPE_MEDIAFILE)),
            ("Channel Text Messages", int(StreamType.STREAMTYPE_CHANNELMSG)),
        ]
        self._original = {}
        self._boxes = {}
        for label, bit in self.streams:
            try:
                allowed = bool(self.client.is_user_transmit_allowed(self.channel_id, self.user_id, bit))
            except Exception:
                allowed = True
            self._original[bit] = allowed
            cb = QCheckBox(tr(self.store, "Allow {label}", label=tr(self.store, label)), self)
            cb.setChecked(allowed)
            cb.setAccessibleName(tr(self.store, "Allow {label}", label=tr(self.store, label)))
            cb.setAccessibleDescription(
                tr(self.store, "Allow or block {label} transmission for {name} in this channel.",
                   label=tr(self.store, label), name=self.name))
            self._boxes[bit] = cb
            layout.addWidget(cb)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel_btn = _button(tr(self.store, "Cancel"), tr(self.store, "Cancel"), self)
        cancel_btn.clicked.connect(self.reject)
        row.addWidget(cancel_btn)
        self.save_btn = _button(tr(self.store, "Save Changes"), tr(self.store, "Save Changes"), self)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        layout.addLayout(row)

    def _save(self):
        if getattr(self.server_page.main_window, "independent", False):
            from backend.participant import same_participant
            current = self.client.get_user(self.user_id) or {}
            if (self.client is not self.server_page.main_window.client
                    or current.get("channel_id") != self.channel_id
                    or not same_participant(self.user, current)
                    or "modify" not in self.server_page.moderation_actions(self.channel_id)):
                announce(tr(self.store, "Participant or permissions changed. Reopen transmission control."))
                self.reject()
                return
        changed = 0
        try:
            for _label, bit in self.streams:
                wanted = bool(self._boxes[bit].isChecked())
                if wanted != bool(self._original.get(bit)):
                    self.client.set_user_transmit_allowed(
                        self.channel_id, self.user_id, bit, wanted)
                    changed += 1
        except Exception as e:
            QMessageBox.warning(self, tr(self.store, "Error"), str(e))
            return
        if changed:
            msg = tr(self.store, "Transmission changes requested for {name}.", name=self.name)
        else:
            msg = tr(self.store, "No transmission changes.")
        announce(msg)
        self.accept()
