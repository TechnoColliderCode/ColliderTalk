"""Settings > Media Bot — built-in music bot, laid out like PareKoy Music Bot.

Layout, top to bottom:
  - title and description
  - "Saved Servers:" list (double-click connects / disconnects, right-click menu)
  - idle status field and volume slider
  - activity log
  - Add Server / Edit / Delete / Import TT File / Export TT File / Import cookies.txt

Add Server and Edit open a dialog with the PareKoy fields: Name, Host, Port,
Nick, User, Pass, MOTD, Join, Chan Pass, Bot Admins, Default Volume,
Fade Out (sec, 0=off), Gender and Enc.
"""

import os
import shutil
import sys

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QCheckBox, QFormLayout, QSlider, QTextEdit, QListWidget, QListWidgetItem,
    QDialog, QMessageBox, QFileDialog, QComboBox, QPlainTextEdit, QMenu,
)
from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtGui import QAction

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from media_bot.manager import MediaBotManager
from media_bot.store import (
    DEFAULT_STATUS, DEFAULT_NICKNAME, DEFAULT_PORT, DEFAULT_VOLUME, DEFAULT_CROSSFADE,
    cookies_path,
)

from .style import BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER, RED, GREEN, YELLOW
from .i18n import tr

_INPUT_STYLE = f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 7px 10px;"
_BTN_ACCENT = f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;"
_BTN_DANGER = f"background: {RED}; color: white; font-weight: bold; padding: 8px 16px; border-radius: 6px;"
_BTN_PLAIN = f"background: {BG_TERTIARY}; color: {TEXT}; padding: 8px 16px; border-radius: 6px; border: 1px solid {BORDER};"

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

SERVER_FIELDS = (
    ("Name:", "server_name", "Server name"),
    ("Host:", "host", "Server host address"),
    ("Port:", "port", "Server port"),
    ("Nick:", "nickname", "Nickname"),
    ("User:", "username", "Username"),
    ("Pass:", "password", "Password"),
    ("MOTD:", "motd", "Message of the day"),
    ("Join:", "autojoin", "Channel to join"),
    ("Chan Pass:", "chan_password", "Channel password"),
    ("Bot Admins:", "admins", "Bot admins"),
    ("Default Volume:", "volume", "Default volume"),
    ("Fade Out (sec, 0=off):", "crossfade_seconds", "Fade out in seconds, zero turns it off"),
)

_PASSWORD_KEYS = {"password", "chan_password"}


class MediaBotServerDialog(QDialog):
    """Add or edit one saved media bot server."""

    def __init__(self, parent=None, entry=None, defaults=None, tr_store=None):
        super().__init__(parent)
        self._tr_store = tr_store
        self._entry = dict(entry or {})
        self._defaults = dict(defaults or {})
        editing = entry is not None
        self.setWindowTitle(tr(self._tr_store, "Edit Server" if editing else "Add Server"))
        self.setMinimumWidth(460)
        self.setModal(True)
        self.setAccessibleName(tr(self._tr_store, "Media Bot Server Dialog"))
        self.setAccessibleDescription(tr(
            self._tr_store,
            "Enter the TeamTalk server details for the media bot."))

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 20, 20, 20)

        form = QFormLayout()
        form.setSpacing(8)
        self.edits = {}
        for label_text, key, accessible in SERVER_FIELDS:
            label = QLabel(tr(self._tr_store, label_text))
            label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
            if key == "motd":
                edit = QPlainTextEdit()
                edit.setFixedHeight(60)
                edit.setAccessibleName(tr(self._tr_store, accessible))
                edit.setAccessibleDescription(tr(self._tr_store, "{name} for the media bot server", name=accessible))
                edit.setStyleSheet(_INPUT_STYLE)
                value = self._value_for(key)
                edit.setPlainText(value)
                label.setBuddy(edit)
                form.addRow(label, edit)
                self.edits[key] = edit
                continue
            edit = QLineEdit()
            edit.setStyleSheet(_INPUT_STYLE)
            edit.setAccessibleName(tr(self._tr_store, accessible))
            edit.setAccessibleDescription(tr(self._tr_store, "{name} for the media bot server", name=accessible))
            if key in _PASSWORD_KEYS:
                edit.setEchoMode(QLineEdit.EchoMode.Password)
            if key == "host":
                edit.setPlaceholderText("e.g. example.com")
            edit.setText(self._value_for(key))
            label.setBuddy(edit)
            form.addRow(label, edit)
            self.edits[key] = edit

        gender_label = QLabel(tr(self._tr_store, "Gender:"))
        gender_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        self.gender_combo = QComboBox()
        self.gender_combo.addItems(["Neutral", "Man", "Woman"])
        gender_value = str(self._entry.get("gender") or "Neutral")
        if gender_value not in ("Neutral", "Man", "Woman"):
            gender_value = "Neutral"
        self.gender_combo.setCurrentText(gender_value)
        self.gender_combo.setStyleSheet(_INPUT_STYLE)
        self.gender_combo.setAccessibleName(tr(self._tr_store, "Gender"))
        self.gender_combo.setAccessibleDescription(tr(self._tr_store, "Bot gender status flag"))
        gender_label.setBuddy(self.gender_combo)
        form.addRow(gender_label, self.gender_combo)

        enc_label = QLabel(tr(self._tr_store, "Enc:"))
        enc_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        self.encrypted_cb = QCheckBox(tr(self._tr_store, "Enabled"))
        self.encrypted_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        self.encrypted_cb.setAccessibleName(tr(self._tr_store, "Encrypted connection enabled"))
        self.encrypted_cb.setAccessibleDescription(tr(self._tr_store, "Use an encrypted TeamTalk connection"))
        self.encrypted_cb.setChecked(str(self._entry.get("encrypted") or "no").lower() in ("yes", "true", "1"))
        form.addRow(enc_label, self.encrypted_cb)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton(tr(self._tr_store, "Cancel"))
        cancel_btn.setStyleSheet(_BTN_PLAIN)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setAccessibleName(tr(self._tr_store, "Cancel server changes"))
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton(tr(self._tr_store, "OK"))
        ok_btn.setStyleSheet(_BTN_ACCENT)
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setAccessibleName(tr(self._tr_store, "Save server"))
        ok_btn.clicked.connect(self._on_ok)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)
        layout.addLayout(btn_row)

    def _value_for(self, key):
        if key in self._entry and self._entry.get(key) not in (None, ""):
            return str(self._entry.get(key))
        if key in self._defaults:
            return str(self._defaults.get(key))
        return ""

    def _on_ok(self):
        host = self.edits["host"].text().strip()
        if not host:
            QMessageBox.warning(
                self, tr(self._tr_store, "Missing Host"),
                tr(self._tr_store, "Please enter a host address."))
            return
        self.accept()

    def get_data(self):
        data = {}
        for _label, key, _accessible in SERVER_FIELDS:
            widget = self.edits[key]
            if isinstance(widget, QPlainTextEdit):
                data[key] = widget.toPlainText().strip()
            else:
                data[key] = widget.text().strip() if key not in _PASSWORD_KEYS else widget.text()
        data["server_name"] = data.get("server_name") or data.get("host") or "Server"
        data["port"] = data.get("port") or DEFAULT_PORT
        data["nickname"] = data.get("nickname") or DEFAULT_NICKNAME
        try:
            data["volume"] = max(0, min(250, int(float(data.get("volume") or DEFAULT_VOLUME))))
        except Exception:
            data["volume"] = DEFAULT_VOLUME
        try:
            data["crossfade_seconds"] = max(0.0, min(60.0, float(data.get("crossfade_seconds") or 0)))
        except Exception:
            data["crossfade_seconds"] = DEFAULT_CROSSFADE
        data["gender"] = self.gender_combo.currentText()
        data["encrypted"] = "yes" if self.encrypted_cb.isChecked() else "no"
        return data


class MediaBotPage(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self._tr_store = getattr(main_window, "settings_store", None)
        self.setAccessibleName(tr(self._tr_store, "Media Bot Page"))
        self.setAccessibleDescription(tr(
            self._tr_store,
            "Configure and run media bots. Each saved server has its own bot that plays music to a TeamTalk channel and updates its status."))
        self.independent = getattr(main_window, "independent", False)
        self.manager = MediaBotManager(independent=self.independent)
        self._loading = False
        self._server_items = {}
        self._build_ui()
        self._load_global_fields()
        self._refresh_list()
        self._timer = QTimer(self)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(10)

        self.title = QLabel(tr(self._tr_store, "Media Bot"))
        self.title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(self.title)

        self.desc = QLabel(tr(
            self._tr_store,
            'The media bot joins a TeamTalk channel as "ColliderTalk Media Box" and plays music. '
            'Type H in a private message to the bot for the command list. Audio goes straight into TeamTalk, '
            'so no VAC or VB-Cable is needed.'))
        if self.independent:
            self.desc.setText("Connect a separate bot account, then choose a local audio file. "
                              "This sends audio over the bot's voice channel independently of your microphone. "
                              "Only named Bot Admins in the same room can change playback. Send help for commands. "
                              "Leave Bot Admins empty for local control only. Encrypted voice is unavailable.")
        self.desc.setWordWrap(True)
        self.desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        layout.addWidget(self.desc)

        self.servers_label = QLabel(tr(self._tr_store, "Saved Servers:"))
        self.servers_label.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: bold;")
        layout.addWidget(self.servers_label)

        self.server_list = QListWidget()
        self.server_list.setStyleSheet(_LIST_STYLE)
        self.server_list.setAccessibleName(tr(self._tr_store, "Saved Servers"))
        self.server_list.setAccessibleDescription(tr(
            self._tr_store, "Saved media bot servers. Double-click a server to connect or disconnect."))
        self.server_list.itemDoubleClicked.connect(self._on_item_activated)
        self.server_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.server_list.customContextMenuRequested.connect(self._on_context_menu)
        layout.addWidget(self.server_list, 1)

        self.empty_hint = QLabel(tr(
            self._tr_store,
            "No servers yet. Click Add Server to save one to this list, then double-click it to connect."))
        self.empty_hint.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.empty_hint.setWordWrap(True)
        layout.addWidget(self.empty_hint)

        # Idle status and volume (kept as before).
        options_row = QHBoxLayout()
        options_row.setSpacing(8)
        status_label = QLabel(tr(self._tr_store, "Status When Nothing Plays"))
        status_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        self.default_status_edit = QLineEdit()
        self.default_status_edit.setStyleSheet(_INPUT_STYLE)
        self.default_status_edit.setPlaceholderText(DEFAULT_STATUS)
        self.default_status_edit.setAccessibleName(tr(self._tr_store, "Status When Nothing Plays"))
        self.default_status_edit.setAccessibleDescription(tr(
            self._tr_store, "Status text the media bot shows when nothing is playing"))
        self.default_status_edit.editingFinished.connect(self._on_status_changed)
        status_label.setBuddy(self.default_status_edit)
        options_row.addWidget(status_label)
        options_row.addWidget(self.default_status_edit, 1)

        vol_label = QLabel(tr(self._tr_store, "Volume (%)"))
        vol_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 250)
        self.volume_slider.setValue(DEFAULT_VOLUME)
        self.volume_slider.setFixedWidth(160)
        self.volume_slider.setAccessibleName(tr(self._tr_store, "Media Bot Volume"))
        self.volume_slider.setAccessibleDescription(tr(
            self._tr_store, "Playback volume for the media bot, 0 to 250 percent"))
        self.volume_value = QLabel("50%")
        self.volume_value.setStyleSheet(f"color: {TEXT}; font-size: 12px;")
        self.volume_value.setMinimumWidth(40)
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        vol_label.setBuddy(self.volume_slider)
        options_row.addWidget(vol_label)
        options_row.addWidget(self.volume_slider)
        options_row.addWidget(self.volume_value)
        layout.addLayout(options_row)

        if self.independent:
            controls = QHBoxLayout()
            for action, label in (("play", "Play local audio..."), ("pause", "Pause"),
                                  ("resume", "Resume"), ("stop", "Stop playback")):
                button = QPushButton(label)
                button.setAccessibleName("Media bot " + label)
                button.setStyleSheet(_BTN_PLAIN)
                button.clicked.connect(lambda checked=False, cmd=action: self._playback_control(cmd))
                controls.addWidget(button)
            layout.addLayout(controls)

        # EAS alert sounds: short MP3/WAV files played for EAS alerts.
        self.eas_label = QLabel(tr(self._tr_store, "EAS Alert Sounds (short MP3/WAV files):"))
        self.eas_label.setStyleSheet(f"color: {TEXT}; font-size: 13px; font-weight: bold;")
        layout.addWidget(self.eas_label)
        self.eas_label.setVisible(not self.independent)
        self.eas_edits = {}
        self.eas_browse_btns = {}
        self.eas_clear_btns = {}
        for level, label_text, accessible, key in (
            ("warning", "Warning:", "EAS Warning alert sound", "eas_warning"),
            ("watch", "Watch:", "EAS Watch alert sound", "eas_watch"),
            ("advisory", "Advisory/Statement:", "EAS Advisory or Statement alert sound", "eas_advisory"),
        ):
            row = QHBoxLayout()
            row.setSpacing(8)
            lab = QLabel(tr(self._tr_store, label_text))
            lab.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
            lab.setMinimumWidth(140)
            edit = QLineEdit()
            edit.setStyleSheet(_INPUT_STYLE)
            edit.setReadOnly(True)
            edit.setPlaceholderText(tr(self._tr_store, "No file selected (uses a default alert tone)"))
            edit.setAccessibleName(tr(self._tr_store, accessible))
            edit.setAccessibleDescription(tr(
                self._tr_store, "{name}: selected MP3 or WAV file for EAS alerts", name=accessible))
            browse = QPushButton(tr(self._tr_store, "Browse..."))
            browse.setStyleSheet(_BTN_PLAIN)
            browse.setCursor(Qt.CursorShape.PointingHandCursor)
            browse.setAccessibleName(tr(self._tr_store, "Browse for {name}", name=accessible))
            browse.setAccessibleDescription(tr(self._tr_store, "Select a short MP3 or WAV alert sound"))
            browse.clicked.connect(lambda _checked=False, lv=level: self._on_pick_eas_sound(lv))
            clear = QPushButton(tr(self._tr_store, "Clear"))
            clear.setStyleSheet(_BTN_PLAIN)
            clear.setCursor(Qt.CursorShape.PointingHandCursor)
            clear.setAccessibleName(tr(self._tr_store, "Clear {name}", name=accessible))
            clear.setAccessibleDescription(tr(self._tr_store, "Remove the selected alert sound"))
            clear.clicked.connect(lambda _checked=False, lv=level: self._on_clear_eas_sound(lv))
            if self.independent:
                for control in (lab, edit, browse, clear):
                    control.hide()
            lab.setBuddy(browse)
            row.addWidget(lab)
            row.addWidget(edit, 1)
            row.addWidget(browse)
            row.addWidget(clear)
            layout.addLayout(row)
            self.eas_edits[level] = edit
            self.eas_browse_btns[level] = browse
            self.eas_clear_btns[level] = clear

        self.log_view = QTextEdit()
        from .accessibility import make_text_view_navigable
        make_text_view_navigable(self.log_view)
        self.log_view.setMinimumHeight(120)
        self.log_view.setStyleSheet(
            f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid {BORDER};"
            f" border-radius: 8px; padding: 6px; font-family: Consolas, monospace; font-size: 12px;")
        self.log_view.setAccessibleName(tr(self._tr_store, "Media Bot Activity Log"))
        self.log_view.setAccessibleDescription(tr(self._tr_store, "Recent media bot messages"))
        layout.addWidget(self.log_view, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.add_btn = QPushButton(tr(self._tr_store, "Add Server"))
        self.add_btn.setStyleSheet(_BTN_ACCENT)
        self.add_btn.setAccessibleName(tr(self._tr_store, "Add Server"))
        self.add_btn.setAccessibleDescription(tr(self._tr_store, "Add a TeamTalk server for the media bot"))
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self._on_add)

        self.edit_btn = QPushButton(tr(self._tr_store, "Edit"))
        self.edit_btn.setStyleSheet(_BTN_PLAIN)
        self.edit_btn.setAccessibleName(tr(self._tr_store, "Edit Server"))
        self.edit_btn.setAccessibleDescription(tr(self._tr_store, "Edit the selected media bot server"))
        self.edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_btn.clicked.connect(self._on_edit)

        self.delete_btn = QPushButton(tr(self._tr_store, "Delete"))
        self.delete_btn.setStyleSheet(_BTN_DANGER)
        self.delete_btn.setAccessibleName(tr(self._tr_store, "Delete Server"))
        self.delete_btn.setAccessibleDescription(tr(self._tr_store, "Delete the selected media bot server"))
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_btn.clicked.connect(self._on_delete)

        self.import_tt_btn = QPushButton(tr(self._tr_store, "Import TT File"))
        self.import_tt_btn.setStyleSheet(_BTN_PLAIN)
        self.import_tt_btn.setAccessibleName(tr(self._tr_store, "Import TT File"))
        self.import_tt_btn.setAccessibleDescription(tr(self._tr_store, "Import servers from a TeamTalk .tt file"))
        self.import_tt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_tt_btn.clicked.connect(self._on_import_tt)

        self.export_tt_btn = QPushButton(tr(self._tr_store, "Export TT File"))
        self.export_tt_btn.setStyleSheet(_BTN_PLAIN)
        self.export_tt_btn.setAccessibleName(tr(self._tr_store, "Export TT File"))
        self.export_tt_btn.setAccessibleDescription(tr(self._tr_store, "Export all saved servers to a TeamTalk .tt file"))
        self.export_tt_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_tt_btn.clicked.connect(self._on_export_tt)

        self.import_cookies_btn = QPushButton(tr(self._tr_store, "Import cookies.txt"))
        self.import_cookies_btn.setStyleSheet(_BTN_PLAIN)
        self.import_cookies_btn.setAccessibleName(tr(self._tr_store, "Import cookies.txt"))
        self.import_cookies_btn.setAccessibleDescription(tr(self._tr_store, "Import a cookies.txt file for YouTube"))
        self.import_cookies_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_cookies_btn.clicked.connect(self._on_import_cookies)
        if self.independent:
            self.import_cookies_btn.hide()

        for btn in (self.add_btn, self.edit_btn, self.delete_btn,
                    self.import_tt_btn, self.export_tt_btn, self.import_cookies_btn):
            btn_row.addWidget(btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

    # ------------------------------------------------------------------ data
    def _load_global_fields(self):
        self._loading = True
        try:
            status = str(self.manager.store.get("default_status") or DEFAULT_STATUS)
            self.default_status_edit.setText(status)
            try:
                vol = max(0, min(250, int(self.manager.store.get("volume", DEFAULT_VOLUME))))
            except Exception:
                vol = DEFAULT_VOLUME
            self.volume_slider.setValue(vol)
            self.volume_value.setText(f"{vol}%")
            for level, key in (("warning", "eas_warning"), ("watch", "eas_watch"), ("advisory", "eas_advisory")):
                edit = self.eas_edits.get(level)
                if edit is not None:
                    edit.setText(str(self.manager.store.get(key) or ""))
        finally:
            self._loading = False

    def _on_pick_eas_sound(self, level):
        key = {"warning": "eas_warning", "watch": "eas_watch", "advisory": "eas_advisory"}.get(level)
        if not key:
            return
        path, _filter = QFileDialog.getOpenFileName(
            self, tr(self._tr_store, "Select EAS alert sound"), "",
            "Audio files (*.mp3 *.wav *.ogg *.m4a);;All files (*.*)")
        if not path:
            return
        try:
            folder = os.path.dirname(cookies_path())
            os.makedirs(folder, exist_ok=True)
            ext = os.path.splitext(path)[1].lower() or ".mp3"
            dest = os.path.join(folder, f"eas_alert_{level}{ext}")
            shutil.copy2(path, dest)
        except Exception as exc:
            QMessageBox.critical(
                self, tr(self._tr_store, "Import Error"),
                tr(self._tr_store, "Failed to import the alert sound:") + f"\n{exc}")
            return
        self.manager.store.set(key, dest)
        edit = self.eas_edits.get(level)
        if edit is not None:
            edit.setText(dest)
        self.manager._log(f"EAS {level} alert sound set: {dest}")

    def _on_clear_eas_sound(self, level):
        key = {"warning": "eas_warning", "watch": "eas_watch", "advisory": "eas_advisory"}.get(level)
        if not key:
            return
        self.manager.store.set(key, "")
        edit = self.eas_edits.get(level)
        if edit is not None:
            edit.clear()
        self.manager._log(f"EAS {level} alert sound cleared (default tone will be used).")

    def _on_status_changed(self):
        text = self.default_status_edit.text().strip() or DEFAULT_STATUS
        self.manager.store.set("default_status", text)
        self._push_idle_status()

    def _push_idle_status(self):
        for rt in list(self.manager.runtimes.values()):
            try:
                self.manager._enqueue(rt._push_status)
            except Exception:
                pass

    def _on_volume_changed(self, value):
        value = max(0, min(250, int(value)))
        self.volume_value.setText(f"{value}%")
        if self._loading:
            return
        self.manager.store.set("volume", value)
        for rt in list(self.manager.runtimes.values()):
            try:
                self.manager._enqueue(rt.set_live_volume, value)
            except Exception:
                pass

    def _playback_control(self, action):
        bot = self.manager.runtime(self._selected_server_id())
        if bot is None or bot.state != "connected":
            QMessageBox.information(self, "Media Bot", "Connect the selected bot first.")
            return
        path = None
        if action == "play":
            path, _ = QFileDialog.getOpenFileName(self, "Play audio through this bot", "",
                "Audio (*.wav *.mp3 *.flac *.m4a *.ogg *.opus *.aac)")
            if not path:
                return
        if not bot.control(action, path):
            QMessageBox.warning(self, "Media Bot", "This bot is no longer connected.")

    def _selected_server_id(self):
        item = self.server_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _select_server(self, server_id):
        for i in range(self.server_list.count()):
            item = self.server_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == server_id:
                self.server_list.setCurrentItem(item)
                self.server_list.scrollToItem(item)
                return item
        return None

    def _refresh_list(self):
        selected = self.server_list.currentItem()
        selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.server_list.blockSignals(True)
        self.server_list.clear()
        self._server_items = {}
        servers = self.manager.servers()
        for s in servers:
            sid = str(s.get("id") or "")
            name = str(s.get("server_name") or s.get("host") or "Server")
            host = str(s.get("host") or "")
            running = self.manager.is_running(sid)
            text = f"{name} - {host}" + (" (Running)" if running else "")
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, sid)
            self.server_list.addItem(item)
            self._server_items[sid] = item
            if sid == selected_id:
                item.setSelected(True)
        self.server_list.blockSignals(False)
        self.empty_hint.setVisible(not servers)
        self._update_buttons()

    def _update_buttons(self):
        has = self._selected_server_id() is not None
        self.edit_btn.setEnabled(has)
        self.delete_btn.setEnabled(has)

    def _update_running_marks(self):
        changed = False
        for sid, item in list(self._server_items.items()):
            entry = self.manager.store.get_server(sid)
            if entry is None:
                changed = True
                continue
            name = str(entry.get("server_name") or entry.get("host") or "Server")
            host = str(entry.get("host") or "")
            running = self.manager.is_running(sid)
            text = f"{name} - {host}" + (" (Running)" if running else "")
            if item.text() != text:
                item.setText(text)
        if changed:
            self._refresh_list()

    # ------------------------------------------------------------------ actions
    def _on_add(self):
        defaults = self.manager.store.next_defaults()
        dialog = MediaBotServerDialog(self, entry=None, defaults=defaults, tr_store=self._tr_store)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = dialog.get_data()
        entry = self.manager.add_server(data)
        self._refresh_list()
        self._select_server(str(entry.get("id")))
        self._update_buttons()
        self.manager._log(f"Server saved: {entry.get('server_name')} ({entry.get('host')}). Double-click it to connect.")

    def _on_edit(self):
        sid = self._selected_server_id()
        entry = self.manager.store.get_server(sid) if sid else None
        if entry is None:
            return
        dialog = MediaBotServerDialog(self, entry=entry, tr_store=self._tr_store)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = dialog.get_data()
        self.manager.update_server(sid, data)
        self._refresh_list()
        self._select_server(sid)
        self._update_buttons()

    def _on_delete(self):
        sid = self._selected_server_id()
        entry = self.manager.store.get_server(sid) if sid else None
        if entry is None:
            return
        name = entry.get("server_name") or entry.get("host") or "Server"
        answer = QMessageBox.question(
            self, tr(self._tr_store, "Delete Server"),
            tr(self._tr_store, "Delete selected server?") + f"\n\n{name}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.manager.remove_server(sid)
        self._refresh_list()
        self._update_buttons()

    def _on_item_activated(self, item):
        sid = item.data(Qt.ItemDataRole.UserRole)
        if not sid:
            return
        self._toggle_server(sid)

    def _toggle_server(self, sid):
        self.manager.toggle_server(sid)
        self._refresh_list()
        self._select_server(sid)

    def _on_context_menu(self, pos: QPoint):
        item = self.server_list.itemAt(pos)
        if item is not None:
            self.server_list.setCurrentItem(item)
            self._update_buttons()
        sid = item.data(Qt.ItemDataRole.UserRole) if item else self._selected_server_id()
        if not sid:
            return
        running = self.manager.is_running(sid) or self.manager.runtime(sid) is not None
        menu = QMenu(self)
        connect_action = QAction(tr(self._tr_store, "Disconnect" if running else "Connect"), menu)
        connect_action.triggered.connect(lambda: self._toggle_server(sid))
        edit_action = QAction(tr(self._tr_store, "Edit"), menu)
        edit_action.triggered.connect(self._on_edit)
        delete_action = QAction(tr(self._tr_store, "Delete"), menu)
        delete_action.triggered.connect(self._on_delete)
        menu.addAction(connect_action)
        menu.addAction(edit_action)
        menu.addAction(delete_action)
        menu.exec(self.server_list.viewport().mapToGlobal(pos))

    def _on_import_tt(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, tr(self._tr_store, "Select .tt file (TeamTalk connection/bookmark file)"),
            "", "TeamTalk files (*.tt);;All files (*.*)")
        if not path:
            return
        added, notes = self.manager.store.import_tt_file(path)
        self._refresh_list()
        if added:
            msg = f"{added} server(s) imported from the .tt file."
            if notes:
                msg += "\n\n" + "\n".join(notes)
            QMessageBox.information(self, tr(self._tr_store, "Import Successful"), msg)
            self.manager._log(msg)
        else:
            msg = "\n".join(notes) if notes else "Nothing was imported."
            QMessageBox.warning(self, tr(self._tr_store, "Nothing Imported"), msg)
            self.manager._log(msg)

    def _on_export_tt(self):
        if not self.manager.servers():
            QMessageBox.warning(
                self, tr(self._tr_store, "Export TT File"),
                tr(self._tr_store, "There are no saved servers to export yet."))
            return
        path, _filter = QFileDialog.getSaveFileName(
            self, tr(self._tr_store, "Save all servers as a .tt file"),
            "servers.tt", "TeamTalk files (*.tt);;All files (*.*)")
        if not path:
            return
        try:
            count = self.manager.store.export_tt_file(path)
        except Exception as exc:
            QMessageBox.critical(
                self, tr(self._tr_store, "Export Error"),
                tr(self._tr_store, "Failed to export .tt file:") + f"\n{exc}")
            return
        msg = f"{count} server(s) exported.\n\nSaved to:\n{path}"
        QMessageBox.information(self, tr(self._tr_store, "Export Successful"), msg)
        self.manager._log(msg)

    def _on_import_cookies(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, tr(self._tr_store, "Select cookies.txt file"),
            "", "Text files (*.txt);;All files (*.*)")
        if not path:
            return
        dest = cookies_path()
        try:
            shutil.copy2(path, dest)
        except Exception as exc:
            QMessageBox.critical(
                self, tr(self._tr_store, "Import Error"),
                tr(self._tr_store, "Failed to import cookies.txt:") + f"\n{exc}")
            return
        msg = "cookies.txt imported successfully!\n\nSaved to:\n" + dest
        QMessageBox.information(self, tr(self._tr_store, "Import Successful"), msg)
        self.manager._log(msg)

    # ------------------------------------------------------------------ refresh
    def _tick(self):
        logs = self.manager.drain_logs()
        if logs:
            if self.independent:
                from .accessibility import announce
                announce(logs[-1])
            self.log_view.append("\n".join(logs))
            bar = self.log_view.verticalScrollBar()
            bar.setValue(bar.maximum())
        self._update_running_marks()
        self._update_buttons()
