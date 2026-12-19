"""Settings page — Sound, Nickname, Status, Notifications, Help, About."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QLineEdit, QComboBox, QCheckBox, QListWidget,
    QListWidgetItem, QStackedWidget, QMessageBox, QFileDialog, QGridLayout,
    QFormLayout, QSlider
)
from PySide6.QtCore import Qt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import config
import sounds
from voice_changer import VOICE_EFFECTS, normalize_effect

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, ACCENT_DIM, TEXT, TEXT_DIM, BORDER, RED
from .i18n import tr
from .monitor_page import MonitorPage


class SettingsPage(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self._back_to = "home"
        self.setAccessibleName(tr(self.main_window.settings_store, "Settings Page"))
        self.setAccessibleDescription(tr(self.main_window.settings_store, "Application settings including sound, nickname, and notifications"))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Left nav
        nav = QFrame()
        nav.setFixedWidth(200)
        nav.setStyleSheet(f"background: {BG_SECONDARY}; border-right: 1px solid {BORDER};")
        nav_layout = QVBoxLayout(nav)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(0)

        self.nav_header = QLabel()
        self.nav_header.setFixedHeight(48)
        self.nav_header.setStyleSheet(f"font-weight: bold; font-size: 14px; border-bottom: 1px solid {BORDER}; color: {TEXT};")
        nav_layout.addWidget(self.nav_header)

        self.nav_list = QListWidget()
        self.nav_list.setStyleSheet(f"""
            QListWidget {{
                background: transparent; border: none; outline: none; padding: 8px;
            }}
            QListWidget::item {{
                padding: 10px 12px; border-radius: 6px; margin: 2px 0;
                color: {TEXT_DIM};
            }}
            QListWidget::item:hover {{ background: {BG_TERTIARY}; color: {TEXT}; }}
            QListWidget::item:selected {{ background: {BG_TERTIARY}; color: {ACCENT}; }}
        """)
        nav_layout.addWidget(self.nav_list, 1)

        self.back_btn = QPushButton()
        self.back_btn.setAccessibleName(tr(self.main_window.settings_store, "Back"))
        self.back_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Return to the previous page"))
        self.back_btn.setStyleSheet(f"color: {TEXT_DIM}; padding: 10px 12px; text-align: left; border: none;")
        self.back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_btn.clicked.connect(self._go_back)
        nav_layout.addWidget(self.back_btn)

        layout.addWidget(nav)

        # Content
        self.content = QStackedWidget()
        self.content.setStyleSheet(f"background: {BG_SECONDARY};")

        self._build_pages()

        layout.addWidget(self.content, 1)

        self.nav_list.currentRowChanged.connect(self.content.setCurrentIndex)
        self.nav_list.setCurrentRow(0)
        self.refresh_translations()

    def set_back_target(self, target):
        self._back_to = target

    def _go_back(self):
        if self._back_to == "server" and self.main_window.server_page.current_server:
            self.main_window.navigate_server()
        else:
            self.main_window.navigate_home()

    def _choose_profile_picture(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr(self.main_window.settings_store, "Choose Profile Picture"), "",
            tr(self.main_window.settings_store, "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)"))
        if path:
            try:
                from PIL import Image
                img = Image.open(path).convert("RGBA")
                img = img.resize((256, 256), Image.LANCZOS)
                save_path = os.path.join(config.DATA_DIR, "profile.png")
                img.save(save_path, "PNG")
                self.main_window.settings_store.set("profile_path", save_path)
                self._update_avatar_preview(save_path)
            except Exception as e:
                QMessageBox.warning(self, tr(self.main_window.settings_store, "Error"), tr(self.main_window.settings_store, "Could not load image: {error}", error=str(e)))

    def _remove_profile_picture(self):
        save_path = os.path.join(config.DATA_DIR, "profile.png")
        try:
            os.remove(save_path)
        except OSError:
            pass
        self.main_window.settings_store.set("profile_path", None)
        self.avatar_preview.setPixmap(None)
        self.avatar_preview.setText("?")

    def _update_avatar_preview(self, path=None):
        if path and os.path.exists(path):
            from PySide6.QtGui import QPixmap
            pixmap = QPixmap(path)
            scaled = pixmap.scaled(96, 96, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
            self.avatar_preview.setPixmap(scaled)
        else:
            self.avatar_preview.setText("?")

    def _add_nav_item(self, text, widget):
        self.nav_list.addItem(QListWidgetItem(text))
        self.content.addWidget(widget)

    def _build_pages(self):
        # 1. Preferences (Profile Picture)
        prefs = QWidget()
        prefs_layout = QVBoxLayout(prefs)
        prefs_layout.setContentsMargins(32, 24, 32, 24)
        prefs_layout.setSpacing(12)

        self.prefs_title = QLabel()
        self.prefs_title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        prefs_layout.addWidget(self.prefs_title)

        self.prefs_desc = QLabel()
        self.prefs_desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.prefs_desc.setWordWrap(True)
        prefs_layout.addWidget(self.prefs_desc)

        avatar_row = QHBoxLayout()
        avatar_row.setSpacing(16)

        self.avatar_preview = QLabel("?")
        self.avatar_preview.setFixedSize(96, 96)
        self.avatar_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.avatar_preview.setAccessibleName(tr(self.main_window.settings_store, "Profile Picture Preview"))
        self.avatar_preview.setAccessibleDescription(tr(self.main_window.settings_store, "Profile Picture PreviewDesc"))
        self.avatar_preview.setStyleSheet(f"""
            QLabel {{
                background: {BG_TERTIARY}; border-radius: 48px;
                font-size: 36px; font-weight: bold; color: {ACCENT};
            }}
        """)
        avatar_row.addWidget(self.avatar_preview)

        self.choose_pfp_btn = QPushButton()
        self.choose_pfp_btn.setAccessibleName(tr(self.main_window.settings_store, "Choose Profile Picture"))
        self.choose_pfp_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Choose Profile PictureDesc"))
        self.choose_pfp_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        self.choose_pfp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.choose_pfp_btn.clicked.connect(self._choose_profile_picture)
        avatar_row.addWidget(self.choose_pfp_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        self.remove_pfp_btn = QPushButton()
        self.remove_pfp_btn.setAccessibleName(tr(self.main_window.settings_store, "Remove Profile Picture"))
        self.remove_pfp_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Remove Profile PictureDesc"))
        self.remove_pfp_btn.setStyleSheet(f"background: {RED}; color: white; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        self.remove_pfp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_pfp_btn.clicked.connect(self._remove_profile_picture)
        avatar_row.addWidget(self.remove_pfp_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        avatar_row.addStretch()
        prefs_layout.addLayout(avatar_row)
        prefs_layout.addStretch()

        saved_path = self.main_window.settings_store.get("profile_path")
        if saved_path and os.path.exists(saved_path):
            self._update_avatar_preview(saved_path)

        self._add_nav_item("Preferences", prefs)

        sound = self._build_sound_page()
        self._add_nav_item("Sound Configuration", sound)

        # 2. Change Nickname
        nick_widget = QWidget()
        nick_layout = QVBoxLayout(nick_widget)
        nick_layout.setContentsMargins(32, 24, 32, 24)
        nick_title = QLabel(tr(self.main_window.settings_store, "Change Nickname"))
        nick_title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        nick_layout.addWidget(nick_title)
        nick_desc = QLabel(tr(self.main_window.settings_store, "Current: {value}", value=self.main_window.settings_store.get('display_name', 'User')))
        nick_desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; margin-bottom: 8px;")
        nick_layout.addWidget(nick_desc)
        nick_row = QHBoxLayout()
        self.nick_input = QLineEdit()
        self.nick_input.setPlaceholderText(tr(self.main_window.settings_store, "New nickname"))
        self.nick_input.setAccessibleName(tr(self.main_window.settings_store, "New Nickname"))
        self.nick_input.setAccessibleDescription(tr(self.main_window.settings_store, "Enter a new display nickname"))
        self.nick_input.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 8px 12px;")
        nick_row.addWidget(self.nick_input, 1)
        nick_save = QPushButton(tr(self.main_window.settings_store, "Change"))
        nick_save.setAccessibleName(tr(self.main_window.settings_store, "Change Nickname"))
        nick_save.setAccessibleDescription(tr(self.main_window.settings_store, "Save the new nickname"))
        nick_save.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        nick_save.clicked.connect(self._change_nickname)
        nick_row.addWidget(nick_save)
        nick_layout.addLayout(nick_row)
        nick_layout.addStretch()
        self._add_nav_item("Change Nickname", nick_widget)

        # 3. Change Status
        status_widget = QWidget()
        status_layout = QVBoxLayout(status_widget)
        status_layout.setContentsMargins(32, 24, 32, 24)
        status_title = QLabel(tr(self.main_window.settings_store, "Change Status"))
        status_title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        status_layout.addWidget(status_title)
        status_desc = QLabel(tr(self.main_window.settings_store, "Set your availability status."))
        status_desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; margin-bottom: 8px;")
        status_layout.addWidget(status_desc)
        self.status_combo = QComboBox()
        self.status_combo.addItems([tr(self.main_window.settings_store, "Available"), tr(self.main_window.settings_store, "Away"), tr(self.main_window.settings_store, "Busy"), tr(self.main_window.settings_store, "Question")])
        self.status_combo.setAccessibleName(tr(self.main_window.settings_store, "Status Selection"))
        self.status_combo.setAccessibleDescription(tr(self.main_window.settings_store, "Choose your availability status"))
        self.status_combo.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 8px 12px;")
        status_layout.addWidget(self.status_combo)
        self.status_msg_input = QLineEdit()
        self.status_msg_input.setPlaceholderText(tr(self.main_window.settings_store, "Status message (optional)"))
        self.status_msg_input.setAccessibleName(tr(self.main_window.settings_store, "Status Message"))
        self.status_msg_input.setAccessibleDescription(tr(self.main_window.settings_store, "Enter an optional status message"))
        self.status_msg_input.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 8px 12px;")
        status_layout.addWidget(self.status_msg_input)
        status_save = QPushButton(tr(self.main_window.settings_store, "Update Status"))
        status_save.setAccessibleName(tr(self.main_window.settings_store, "Update Status"))
        status_save.setAccessibleDescription(tr(self.main_window.settings_store, "Save the new status"))
        status_save.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        status_save.clicked.connect(self._change_status)
        status_layout.addWidget(status_save, alignment=Qt.AlignmentFlag.AlignLeft)
        status_layout.addStretch()
        self._add_nav_item("Change Status", status_widget)

        # 4. Notifications
        notif_widget = QWidget()
        notif_layout = QVBoxLayout(notif_widget)
        notif_layout.setContentsMargins(32, 24, 32, 24)
        notif_title = QLabel(tr(self.main_window.settings_store, "Notifications"))
        notif_title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        notif_layout.addWidget(notif_title)

        notif_desc = QLabel(tr(self.main_window.settings_store, "Choose a sound scheme, then decide which TeamTalk-style events should make noise."))
        notif_desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        notif_desc.setWordWrap(True)
        notif_layout.addWidget(notif_desc)

        self.dm_notifications_cb = QCheckBox(tr(
            self.main_window.settings_store,
            "Notify me in the app when a monitor receives a direct message"))
        self.dm_notifications_cb.setChecked(bool(self.main_window.settings_store.get("monitor_dm_notifications", False)))
        dm_notif_desc = tr(
            self.main_window.settings_store,
            "Off by default. When on, a banner appears in ColliderTalk when somebody sends a direct message to one of your monitors. Click the banner to open the chat.")
        self.dm_notifications_cb.setAccessibleName(tr(
            self.main_window.settings_store,
            "Notify me in the app when a monitor receives a direct message"))
        self.dm_notifications_cb.setAccessibleDescription(dm_notif_desc)
        self.dm_notifications_cb.setToolTip(dm_notif_desc)
        self.dm_notifications_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        self.dm_notifications_cb.toggled.connect(self._save_dm_notification_setting)
        notif_layout.addWidget(self.dm_notifications_cb)

        scheme_row = QHBoxLayout()
        scheme_label = QLabel(tr(self.main_window.settings_store, "Sound Scheme"))
        scheme_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        scheme_label.setFixedWidth(120)
        self.sound_scheme_combo = QComboBox()
        self.sound_scheme_combo.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        self._reload_sound_scheme_choices()
        self.sound_scheme_combo.currentTextChanged.connect(self._on_sound_scheme_selected)
        scheme_row.addWidget(scheme_label)
        scheme_row.addWidget(self.sound_scheme_combo, 1)
        notif_layout.addLayout(scheme_row)

        import_scheme_btn = QPushButton(tr(self.main_window.settings_store, "Import Sound Scheme"))
        import_scheme_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 6px 14px; border-radius: 6px;")
        import_scheme_btn.clicked.connect(self._import_sound_scheme)
        notif_layout.addWidget(import_scheme_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        self.sound_events_cb = QCheckBox(tr(self.main_window.settings_store, "Enable Sound Events"))
        events_enabled = any(
            self.main_window.settings_store.sound_event(key)
            for key in (
                "channel_message", "private_message", "message_self",
                "login", "logout", "user_joined", "user_left",
                "connection_lost", "file_update", "file_transfer_complete",
                "question_mode", "voice_activation", "mute_all", "media_stream",
            )
        )
        self.sound_events_cb.setChecked(events_enabled)
        self.sound_events_cb.setAccessibleName(tr(self.main_window.settings_store, "Enable Sound Events"))
        self.sound_events_cb.setAccessibleDescription(tr(self.main_window.settings_store, "Enable Sound EventsDesc"))
        self.sound_events_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        notif_layout.addWidget(self.sound_events_cb)

        self.channel_msg_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Channel Messages"), "channel_message")
        self.private_msg_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Private Messages"), "private_message")
        self.message_self_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "My Sent Messages"), "message_self")
        self.login_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Connected To Server"), "login")
        self.logout_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Disconnected From Server"), "logout")
        self.user_joined_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Users Join"), "user_joined")
        self.user_left_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Users Leave"), "user_left")
        self.connection_lost_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Connection Lost"), "connection_lost")
        self.file_update_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "File List Changes"), "file_update")
        self.file_complete_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "File Transfer Complete"), "file_transfer_complete")
        self.question_mode_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Question Status"), "question_mode")
        self.voice_activation_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Voice Activation"), "voice_activation")
        self.mute_all_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Mute Or Unmute All"), "mute_all")
        self.media_stream_cb = self._make_event_checkbox(tr(self.main_window.settings_store, "Media Streaming"), "media_stream")

        event_rows = [
            ("Channel message", self.channel_msg_cb, "channel_message"),
            ("Private message", self.private_msg_cb, "private_message"),
            ("My sent message", self.message_self_cb, "message_self"),
            ("Connected to server", self.login_cb, "login"),
            ("Disconnected from server", self.logout_cb, "logout"),
            ("User joined", self.user_joined_cb, "join_channel"),
            ("User left", self.user_left_cb, "leave_channel"),
            ("Connection lost", self.connection_lost_cb, "connection_lost"),
            ("File list changed", self.file_update_cb, "file_update"),
            ("File transfer complete", self.file_complete_cb, "file_tx_complete"),
            ("Question status", self.question_mode_cb, "question_mode"),
            ("Voice activation on", self.voice_activation_cb, "voiceact_on"),
            ("Mute all audio", self.mute_all_cb, "mute_all"),
            ("Media stream start", self.media_stream_cb, "stream_start"),
        ]

        event_group = QFrame()
        event_group.setStyleSheet(f"background: {BG_TERTIARY}; border: 1px solid {BORDER}; border-radius: 8px;")
        event_layout = QGridLayout(event_group)
        event_layout.setContentsMargins(12, 12, 12, 12)
        event_layout.setHorizontalSpacing(12)
        event_layout.setVerticalSpacing(8)
        event_layout.addWidget(QLabel(tr(self.main_window.settings_store, "Event")), 0, 0)
        event_layout.addWidget(QLabel(tr(self.main_window.settings_store, "Enabled")), 0, 1)
        event_layout.addWidget(QLabel(tr(self.main_window.settings_store, "Test")), 0, 2)

        for col in range(3):
            label = event_layout.itemAtPosition(0, col).widget()
            label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; font-weight: bold;")

        self._sound_test_buttons = {}
        for row_index, (label_text, checkbox, sound_key) in enumerate(event_rows, start=1):
            label = QLabel(label_text)
            label.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
            event_layout.addWidget(label, row_index, 0)
            event_layout.addWidget(checkbox, row_index, 1)
            test_btn = QPushButton(tr(self.main_window.settings_store, "Play"))
            test_btn.setFixedWidth(70)
            test_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 4px 10px; border-radius: 6px;")
            test_btn.clicked.connect(lambda checked=False, key=sound_key: self._test_sound(key))
            self._sound_test_buttons[sound_key] = test_btn
            event_layout.addWidget(test_btn, row_index, 2)

        self._refresh_sound_test_buttons()

        notif_layout.addWidget(event_group)

        self.tts_cb = QCheckBox(tr(self.main_window.settings_store, "Enable Text-To-Speech Events"))
        self.tts_cb.setChecked(self.main_window.settings_store.get("tts", False))
        self.tts_cb.setAccessibleName(tr(self.main_window.settings_store, "Enable Text-To-Speech Events"))
        self.tts_cb.setAccessibleDescription(tr(self.main_window.settings_store, "Enable Text-To-Speech Events"))
        self.tts_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        notif_layout.addWidget(self.tts_cb)

        self.share_avatar_cb = QCheckBox(tr(self.main_window.settings_store, "Share my profile picture with other ColliderTalk users"))
        self.share_avatar_cb.setChecked(bool(self.main_window.settings_store.get("share_profile_picture", False)))
        share_desc = tr(
            self.main_window.settings_store,
            "Off by default. When on, your picture is sent to others and may appear in some TeamTalk clients' private messages.",
        )
        self.share_avatar_cb.setAccessibleName(tr(self.main_window.settings_store, "Share my profile picture with other ColliderTalk users"))
        self.share_avatar_cb.setAccessibleDescription(share_desc)
        self.share_avatar_cb.setToolTip(share_desc)
        self.share_avatar_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        notif_layout.addWidget(self.share_avatar_cb)

        apply_notifications_btn = QPushButton(tr(self.main_window.settings_store, "Apply Notification Settings"))
        apply_notifications_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        apply_notifications_btn.clicked.connect(self._apply_notification_settings)
        notif_layout.addWidget(apply_notifications_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        notif_layout.addStretch()
        self._add_nav_item("Notifications", notif_widget)

        # 4b. Monitor (built-in TTCom)
        self.monitor_page = MonitorPage(self.main_window)
        self._add_nav_item("Monitor", self.monitor_page)

        shortcuts_widget = QWidget()
        shortcuts_layout = QVBoxLayout(shortcuts_widget)
        shortcuts_layout.setContentsMargins(32, 24, 32, 24)
        self.shortcuts_title = QLabel("Keyboard shortcuts")
        self.shortcuts_title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        shortcuts_layout.addWidget(self.shortcuts_title)
        self.shortcuts_desc = QLabel("Choose your own shortcut keys for common actions. Leave a field blank to disable that action.")
        self.shortcuts_desc.setWordWrap(True)
        self.shortcuts_desc.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        shortcuts_layout.addWidget(self.shortcuts_desc)

        self.shortcut_inputs = {}
        self.shortcut_labels = {}
        actions = [
            ("go_home", "Go to Home"),
            ("go_server", "Go to Server"),
            ("go_settings", "Go to Settings"),
            ("toggle_stream", "Toggle Media Stream"),
            ("toggle_voice_activation", "Toggle Voice Activation"),
            ("toggle_mic", "Toggle Microphone"),
            ("toggle_deafen", "Toggle Deafen"),
            ("open_dm", "Open Direct Message"),
            ("focus_channels", "Focus Channel List"),
            ("escape", "Close or Back"),
            ("open_sound_schemes", "Open Sound Schemes"),
            ("change_nickname", "Open Change Nickname"),
            ("change_status", "Open Change Status"),
        ]
        shortcuts_grid = QGridLayout()
        shortcuts_grid.addWidget(QLabel("Action"), 0, 0)
        shortcuts_grid.addWidget(QLabel("Shortcut"), 0, 1)
        for row, (action_key, action_label) in enumerate(actions, start=1):
            label = QLabel(action_label)
            edit = QLineEdit()
            edit.setText(str((self.main_window.settings_store.get("shortcuts", {}) or {}).get(action_key, "") or ""))
            edit.setPlaceholderText("Ctrl+Shift+Key")
            edit.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 8px 12px;")
            shortcuts_grid.addWidget(label, row, 0)
            shortcuts_grid.addWidget(edit, row, 1)
            self.shortcut_labels[action_key] = label
            self.shortcut_inputs[action_key] = edit
        shortcuts_layout.addLayout(shortcuts_grid)
        self.shortcuts_apply_btn = QPushButton("Apply Shortcuts")
        self.shortcuts_apply_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        self.shortcuts_apply_btn.clicked.connect(self._apply_shortcuts)
        shortcuts_layout.addWidget(self.shortcuts_apply_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        shortcuts_layout.addStretch()
        self._add_nav_item("Shortcuts", shortcuts_widget)

        # 5. Help
        help_widget = QWidget()
        help_layout = QVBoxLayout(help_widget)
        help_layout.setContentsMargins(32, 24, 32, 24)
        help_title = QLabel("Help")
        help_title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        help_layout.addWidget(help_title)
        help_text = QLabel(
            "<b>ColliderTalk</b> is a TeamTalk5 client.<br><br>"
            "<b>Getting Started:</b><br>"
            "1. Add a server from the Home screen<br>"
            "2. Click Connect to join<br>"
            "3. Select a channel from the sidebar<br>"
            "4. Use the control bar to mute/unmute, record, or share your screen<br><br>"
            "<b>Controls:</b><br>"
            "- <b>Mute (TX)</b>: Toggle microphone transmission<br>"
            "- <b>Deafen</b>: Mute all audio locally<br>"
            "- <b>Record</b>: Record channel audio to a WAV file<br>"
            "- <b>Share Screen</b>: Enable desktop sharing<br>"
            "- <b>Raise Hand</b>: Signal that you want to speak<br><br>"
            "<b>Chat, Logs & Files:</b><br>"
            "The right panel has Chat, Logs, Desktops, and Files tabs for messaging, session logs, screen sharing, and file transfer."
        )
        help_text.setWordWrap(True)
        help_text.setStyleSheet(f"color: {TEXT}; font-size: 13px; line-height: 1.6;")
        help_layout.addWidget(help_text)
        help_layout.addStretch()
        self._add_nav_item("Help", help_widget)

        # 6. About
        about_widget = QWidget()
        about_layout = QVBoxLayout(about_widget)
        about_layout.setContentsMargins(32, 24, 32, 24)
        about_title = QLabel("ColliderTalk")
        about_title.setStyleSheet(f"font-size: 22px; font-weight: bold; color: {ACCENT};")
        about_layout.addWidget(about_title)
        about_ver = QLabel("Version 1.0.0")
        about_ver.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; margin-bottom: 12px;")
        about_layout.addWidget(about_ver)
        about_desc = QLabel(
            "ColliderTalk is a desktop TeamTalk5 voice, video and text client "
            "built with Python and PySide6 (Qt). It uses the official BearWare "
            "TeamTalk SDK through the TeamTalk5 DLL."
        )
        about_desc.setWordWrap(True)
        about_desc.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        about_layout.addWidget(about_desc)

        # BearWare SDK license (the 30-day trial expires and blocks login).
        license_title = QLabel()
        license_title.setStyleSheet(f"font-size: 15px; font-weight: bold; color: {ACCENT}; margin-top: 16px;")
        about_layout.addWidget(license_title)
        self.license_title = license_title

        self.license_status = QLabel()
        self.license_status.setWordWrap(True)
        self.license_status.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        about_layout.addWidget(self.license_status)

        self.license_hint = QLabel()
        self.license_hint.setWordWrap(True)
        self.license_hint.setStyleSheet(f"color: #555; font-size: 11px;")
        about_layout.addWidget(self.license_hint)

        license_form = QFormLayout()
        license_form.setSpacing(10)
        self.license_name_input = QLineEdit()
        self.license_key_input = QLineEdit()
        self.license_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        for w in (self.license_name_input, self.license_key_input):
            w.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        self.license_name_label = QLabel()
        self.license_key_label = QLabel()
        for lbl in (self.license_name_label, self.license_key_label):
            lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        license_form.addRow(self.license_name_label, self.license_name_input)
        license_form.addRow(self.license_key_label, self.license_key_input)
        about_layout.addLayout(license_form)

        license_btn_row = QHBoxLayout()
        license_btn_row.setSpacing(8)
        self.license_save_btn = QPushButton()
        self.license_save_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        self.license_save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.license_save_btn.clicked.connect(self._save_sdk_license)
        self.license_clear_btn = QPushButton()
        self.license_clear_btn.setStyleSheet(f"background: {RED}; color: white; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        self.license_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.license_clear_btn.clicked.connect(self._clear_sdk_license)
        license_btn_row.addWidget(self.license_save_btn)
        license_btn_row.addWidget(self.license_clear_btn)
        license_btn_row.addStretch()
        about_layout.addLayout(license_btn_row)

        about_layout.addStretch()
        self._add_nav_item("About", about_widget)
        self._refresh_license_status()

    def _build_sound_page(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(12)

        title = QLabel(tr(self.main_window.settings_store, "Sound Configuration"))
        title.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        layout.addWidget(title)

        self.input_combo = QComboBox()
        self.output_combo = QComboBox()
        for label_text, combo in [("Input Device:", self.input_combo), ("Output Device:", self.output_combo)]:
            row = QHBoxLayout()
            lbl = QLabel(label_text)
            lbl.setFixedWidth(120)
            lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
            combo.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
            row.addWidget(lbl)
            row.addWidget(combo, 1)
            layout.addLayout(row)

        refresh_btn = QPushButton(tr(self.main_window.settings_store, "Refresh Devices"))
        refresh_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 6px 14px; border-radius: 6px;")
        refresh_btn.clicked.connect(self._load_sound_devices)
        layout.addWidget(refresh_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        self.echo_cb = QCheckBox(tr(self.main_window.settings_store, "Enable Echo Cancellation"))
        self.agc_cb = QCheckBox(tr(self.main_window.settings_store, "Enable Automatic Gain Control"))
        self.denoise_cb = QCheckBox(tr(self.main_window.settings_store, "Enable Denoising"))
        for cb, key in [
            (self.echo_cb, "echo_cancellation"),
            (self.agc_cb, "agc"),
            (self.denoise_cb, "denoise"),
        ]:
            cb.setChecked(bool(self.main_window.settings_store.get(key, True)))
            cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
            layout.addWidget(cb)

        self.voice_activation_enabled_cb = QCheckBox(tr(self.main_window.settings_store, "Enable Voice Activation (off by default)"))
        self.voice_activation_enabled_cb.setChecked(bool(self.main_window.settings_store.get("voice_activation", False)))
        self.voice_activation_enabled_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        layout.addWidget(self.voice_activation_enabled_cb)

        va_row = QHBoxLayout()
        va_label = QLabel(tr(self.main_window.settings_store, "Voice Activation Level"))
        va_label.setFixedWidth(140)
        va_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        va_row.addWidget(va_label)
        self.voice_activation_slider = QSlider(Qt.Orientation.Horizontal)
        self.voice_activation_slider.setRange(1, 100)
        current_level = float(self.main_window.settings_store.get("voice_activation_level", 0.05) or 0.05)
        self.voice_activation_slider.setValue(max(1, min(100, int(current_level * 100))))
        va_row.addWidget(self.voice_activation_slider, 1)
        self.voice_activation_value = QLabel(f"{self.voice_activation_slider.value()}%")
        self.voice_activation_value.setStyleSheet(f"color: {TEXT}; font-size: 12px;")
        va_row.addWidget(self.voice_activation_value)
        self.voice_activation_slider.valueChanged.connect(
            lambda value: self.voice_activation_value.setText(f"{value}%")
        )
        layout.addLayout(va_row)

        # Voice effect selection
        effect_row = QHBoxLayout()
        effect_label = QLabel(tr(self.main_window.settings_store, "Voice Effect"))
        effect_label.setFixedWidth(120)
        effect_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        effect_row.addWidget(effect_label)
        self.voice_effect_combo = QComboBox()
        self.voice_effect_combo.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        for key, label in VOICE_EFFECTS:
            self.voice_effect_combo.addItem(tr(self.main_window.settings_store, label), key)

        current_effect = normalize_effect(self.main_window.settings_store.get("voice_effect", "normal"))
        idx = self.voice_effect_combo.findData(current_effect)
        if idx >= 0:
            self.voice_effect_combo.setCurrentIndex(idx)
        effect_row.addWidget(self.voice_effect_combo, 1)
        layout.addLayout(effect_row)
        self.voice_effect_combo.currentIndexChanged.connect(self._on_voice_effect_changed)

        voice_fx_btn = QPushButton(tr(self.main_window.settings_store, "Voice Effects and Echo / Reverb Settings..."))
        voice_fx_btn.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; padding: 8px 14px; border: 1px solid {BORDER}; border-radius: 6px;")
        voice_fx_btn.clicked.connect(self.main_window.show_voice_effects_dialog)
        layout.addWidget(voice_fx_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        # Share Desktop Audio (TeamTalk X feature; sent as media-file audio)
        self.share_desktop_audio_cb = QCheckBox(tr(self.main_window.settings_store, "Share Desktop Audio"))
        self.share_desktop_audio_cb.setChecked(bool(self.main_window.settings_store.get("share_desktop_audio", True)))
        self.share_desktop_audio_cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        layout.addWidget(self.share_desktop_audio_cb)

        da_row = QHBoxLayout()
        da_label = QLabel(tr(self.main_window.settings_store, "Desktop Audio Volume"))
        da_label.setFixedWidth(140)
        da_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        da_row.addWidget(da_label)
        self.desktop_audio_volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.desktop_audio_volume_slider.setRange(0, 100)
        self.desktop_audio_volume_slider.setValue(max(0, min(100, int(self.main_window.settings_store.get("desktop_audio_volume", 100) or 100))))
        da_row.addWidget(self.desktop_audio_volume_slider, 1)
        self.desktop_audio_volume_value = QLabel(f"{self.desktop_audio_volume_slider.value()}%")
        self.desktop_audio_volume_value.setStyleSheet(f"color: {TEXT}; font-size: 12px;")
        da_row.addWidget(self.desktop_audio_volume_value)
        self.desktop_audio_volume_slider.valueChanged.connect(
            lambda value: self.desktop_audio_volume_value.setText(f"{value}%")
        )
        layout.addLayout(da_row)

        apply_btn = QPushButton(tr(self.main_window.settings_store, "Apply Sound Settings"))
        apply_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        apply_btn.clicked.connect(self._apply_sound_settings)
        layout.addWidget(apply_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        layout.addStretch()
        lang_row = QHBoxLayout()
        lang_label = QLabel(tr(self.main_window.settings_store, "Language"))
        lang_label.setFixedWidth(120)
        lang_label.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        self.language_combo = QComboBox()
        self.language_combo.setStyleSheet(f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; border-radius: 6px; padding: 6px 10px;")
        self.language_combo.addItem(tr(self.main_window.settings_store, "English"), "en")
        self.language_combo.addItem(tr(self.main_window.settings_store, "Spanish"), "es")
        self._select_combo_value(self.language_combo, self.main_window.settings_store.get("language", "en"))
        self.language_label = lang_label
        lang_row.addWidget(lang_label)
        lang_row.addWidget(self.language_combo, 1)
        layout.addLayout(lang_row)

        self.language_apply_btn = QPushButton(tr(self.main_window.settings_store, "Apply Language"))
        self.language_apply_btn.setStyleSheet(f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        self.language_apply_btn.clicked.connect(self._apply_language)
        layout.addWidget(self.language_apply_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        self._load_sound_devices()
        return widget

    def refresh_runtime_state(self):
        self._load_sound_devices()
        self._reload_sound_scheme_choices()
        if hasattr(self, "monitor_page"):
            self.monitor_page.refresh()

    def _change_nickname(self):
        name = self.nick_input.text().strip()
        if not name:
            return
        self.main_window.settings_store.set("display_name", name)
        if self.main_window.client:
            self.main_window.client.change_nickname(name)
        QMessageBox.information(self, tr(self.main_window.settings_store, "Nickname Changed"), tr(self.main_window.settings_store, "Nickname changed to: {name}", name=name))

    def _change_status(self):
        status_map = {"Available": 0, "Away": 1, "Busy": 2, "Question": 4}
        status = self.status_combo.currentText()
        mode = status_map.get(status, 0)
        msg = self.status_msg_input.text().strip()
        if self.main_window.client:
            self.main_window.client.change_status(mode, msg)
        QMessageBox.information(self, tr(self.main_window.settings_store, "Status Updated"), tr(self.main_window.settings_store, "Status set to: {status}", status=status))

    def _load_sound_devices(self):
        self.input_combo.clear()
        self.output_combo.clear()
        client = self.main_window.client
        try:
            if client:
                devices, default_in, default_out = client.get_sound_devices()
            else:
                devices, default_in, default_out = self._standalone_sound_devices()
        except Exception:
            self.input_combo.addItem(tr(self.main_window.settings_store, "Use system default"), 0)
            self.output_combo.addItem(tr(self.main_window.settings_store, "Use system default"), 0)
            self.input_combo.setToolTip(tr(self.main_window.settings_store, "Could not load microphone devices."))
            self.output_combo.setToolTip(tr(self.main_window.settings_store, "Could not load speaker devices."))
            return
        self.input_combo.addItem(tr(self.main_window.settings_store, "Use system default"), default_in)
        self.output_combo.addItem(tr(self.main_window.settings_store, "Use system default"), default_out)
        for device in devices:
            name = device.get("name") or f"Device {device.get('device_id')}"
            device_id = device.get("device_id", 0)
            if device.get("max_input_channels", 0) > 0:
                self.input_combo.addItem(name, device_id)
            if device.get("max_output_channels", 0) > 0:
                self.output_combo.addItem(name, device_id)
        if self.input_combo.count() <= 1:
            self.input_combo.addItem(tr(self.main_window.settings_store, "No input devices detected"), -1)
        if self.output_combo.count() <= 1:
            self.output_combo.addItem(tr(self.main_window.settings_store, "No output devices detected"), -1)
        self._select_combo_value(self.input_combo, self.main_window.settings_store.get("input_device", default_in))
        self._select_combo_value(self.output_combo, self.main_window.settings_store.get("output_device", default_out))
        self.input_combo.setToolTip(f"{max(0, self.input_combo.count() - 1)} microphone option(s) loaded.")
        self.output_combo.setToolTip(f"{max(0, self.output_combo.count() - 1)} speaker option(s) loaded.")

    def _standalone_sound_devices(self):
        from TeamTalk5 import TeamTalk
        temp_client = TeamTalk()
        try:
            devices = temp_client.getSoundDevices() or []
            default_in, default_out = temp_client.getDefaultSoundDevices() or (0, 0)
            result = []
            for d in devices:
                result.append({
                    "device_id": int(d.nDeviceID),
                    "name": (d.szDeviceName or "").strip(),
                    "system": int(d.nSoundSystem),
                    "max_input_channels": int(d.nMaxInputChannels),
                    "max_output_channels": int(d.nMaxOutputChannels),
                    "features": int(d.uSoundDeviceFeatures),
                })
            return result, int(getattr(default_in, "value", default_in)), int(getattr(default_out, "value", default_out))
        finally:
            try:
                temp_client.closeTeamTalk()
            except Exception:
                pass

    def _select_combo_value(self, combo, value):
        for index in range(combo.count()):
            if str(combo.itemData(index)) == str(value):
                combo.setCurrentIndex(index)
                return

    def _apply_sound_settings(self):
        input_id = self.input_combo.currentData()
        output_id = self.output_combo.currentData()
        if input_id == -1 or output_id == -1:
            QMessageBox.warning(self, tr(self.main_window.settings_store, "Sound Settings"), tr(self.main_window.settings_store, "A real microphone and speaker must be available before these settings can be applied."))
            return
        self.main_window.settings_store.set("input_device", input_id)
        self.main_window.settings_store.set("output_device", output_id)
        self.main_window.settings_store.set("echo_cancellation", self.echo_cb.isChecked())
        self.main_window.settings_store.set("agc", self.agc_cb.isChecked())
        self.main_window.settings_store.set("denoise", self.denoise_cb.isChecked())
        self.main_window.settings_store.set("voice_activation", self.voice_activation_enabled_cb.isChecked())
        self.main_window.settings_store.set("voice_activation_level", self.voice_activation_slider.value() / 100.0)
        self.main_window.settings_store.set("voice_effect", self.voice_effect_combo.currentData())
        self.main_window.settings_store.set("share_desktop_audio", self.share_desktop_audio_cb.isChecked())
        self.main_window.settings_store.set("desktop_audio_volume", self.desktop_audio_volume_slider.value())

        client = self.main_window.client
        if client:
            init_ok = bool(client.init_duplex(input_id, output_id))
            client.apply_audio_settings({
                "echo_cancellation": self.echo_cb.isChecked(),
                "agc": self.agc_cb.isChecked(),
                "denoise": self.denoise_cb.isChecked(),
                "input_gain": self.main_window.settings_store.get("input_gain", 1.0),
                "output_volume": self.main_window.settings_store.get("output_volume", 100),
            })
            client.set_voice_activation(
                self.voice_activation_enabled_cb.isChecked(),
                self.voice_activation_slider.value() / 100.0,
            )
            if self.main_window.settings_store.sound_event("voice_activation"):
                sounds.play_event("voiceact_on" if self.voice_activation_enabled_cb.isChecked() else "voiceact_off")
            if self.main_window.client:
                self.main_window.client.set_desktop_audio_volume(
                    self.desktop_audio_volume_slider.value() / 100.0)
                self.main_window.client.set_voice_effect(
                    self.main_window.settings_store.get("voice_effect", "normal"),
                    self.main_window.voice_echo_reverb_config(),
                )
            if not init_ok:
                QMessageBox.warning(self, tr(self.main_window.settings_store, "Sound Settings"), tr(self.main_window.settings_store, "The selected microphone or speaker could not be opened."))
                return
        QMessageBox.information(self, tr(self.main_window.settings_store, "Sound Settings"), tr(self.main_window.settings_store, "Microphone and speaker settings updated."))

    def _on_voice_effect_changed(self):
        """Handle voice effect combo box change."""
        if self.main_window.client:
            effect = self.voice_effect_combo.currentData()
            self.main_window.client.set_voice_effect(
                effect, self.main_window.voice_echo_reverb_config())
            # Store the selected effect
            self.main_window.settings_store.set("voice_effect", effect)

    def _reload_sound_scheme_choices(self):
        current_scheme = self.main_window.settings_store.get("sound_scheme", "bundled")
        self.sound_scheme_combo.blockSignals(True)
        self.sound_scheme_combo.clear()
        for scheme in sounds.available_sound_schemes():
            self.sound_scheme_combo.addItem(scheme)
        index = self.sound_scheme_combo.findText(current_scheme)
        self.sound_scheme_combo.setCurrentIndex(index if index >= 0 else 0)
        self.sound_scheme_combo.blockSignals(False)

    def _on_sound_scheme_selected(self, scheme):
        if not scheme:
            return
        sounds.set_sound_scheme(scheme)
        self.main_window.settings_store.set("sound_scheme", scheme)
        self._refresh_sound_test_buttons()

    def _refresh_sound_test_buttons(self):
        for key, btn in getattr(self, "_sound_test_buttons", {}).items():
            btn.setEnabled(sounds.has_event_sound(key))

    def _save_dm_notification_setting(self, checked):
        """Save the in-app DM notification switch as soon as it is clicked."""
        try:
            self.main_window.settings_store.set("monitor_dm_notifications", bool(checked))
        except Exception:
            pass

    def _apply_notification_settings(self):
        master = self.sound_events_cb.isChecked()
        self.main_window.settings_store.set_sound_event("channel_message", master and self.channel_msg_cb.isChecked())
        self.main_window.settings_store.set_sound_event("private_message", master and self.private_msg_cb.isChecked())
        self.main_window.settings_store.set_sound_event("message_self", master and self.message_self_cb.isChecked())
        self.main_window.settings_store.set_sound_event("login", master and self.login_cb.isChecked())
        self.main_window.settings_store.set_sound_event("logout", master and self.logout_cb.isChecked())
        self.main_window.settings_store.set_sound_event("user_joined", master and self.user_joined_cb.isChecked())
        self.main_window.settings_store.set_sound_event("user_left", master and self.user_left_cb.isChecked())
        self.main_window.settings_store.set_sound_event("connection_lost", master and self.connection_lost_cb.isChecked())
        self.main_window.settings_store.set_sound_event("file_update", master and self.file_update_cb.isChecked())
        self.main_window.settings_store.set_sound_event("file_transfer_complete", master and self.file_complete_cb.isChecked())
        self.main_window.settings_store.set_sound_event("question_mode", master and self.question_mode_cb.isChecked())
        self.main_window.settings_store.set_sound_event("voice_activation", master and self.voice_activation_cb.isChecked())
        self.main_window.settings_store.set_sound_event("mute_all", master and self.mute_all_cb.isChecked())
        self.main_window.settings_store.set_sound_event("media_stream", master and self.media_stream_cb.isChecked())
        self.main_window.settings_store.set("tts", self.tts_cb.isChecked())
        self.main_window.settings_store.set("monitor_dm_notifications", self.dm_notifications_cb.isChecked())
        share_was = bool(self.main_window.settings_store.get("share_profile_picture", False))
        share_now = self.share_avatar_cb.isChecked()
        self.main_window.settings_store.set("share_profile_picture", share_now)
        if share_now and not share_was and self.main_window.client:
            try:
                self.main_window.client.send_profile_picture(force=True)
            except Exception:
                pass
        scheme = self.sound_scheme_combo.currentText() or "bundled"
        self.main_window.settings_store.set("sound_scheme", scheme)
        sounds.set_sound_scheme(scheme)
        voice_activation = self.main_window.settings_store.get("voice_activation", False)
        if self.main_window.client:
            self.main_window.client.set_voice_activation(
                voice_activation,
                self.main_window.settings_store.get("voice_activation_level", 0.05),
            )
            if master and self.voice_activation_cb.isChecked():
                sounds.play_event("voiceact_on" if voice_activation else "voiceact_off")
        QMessageBox.information(self, tr(self.main_window.settings_store, "Notifications"), tr(self.main_window.settings_store, "Sound scheme set to: {scheme}", scheme=scheme))

    def _import_sound_scheme(self):
        folder = QFileDialog.getExistingDirectory(self, tr(self.main_window.settings_store, "Choose Sound Scheme Folder"))
        if not folder:
            return
        scheme_name = os.path.basename(folder.rstrip("\\/"))
        target_root = os.path.join(config.DATA_DIR, "sound_schemes")
        os.makedirs(target_root, exist_ok=True)
        target_dir = os.path.join(target_root, scheme_name)
        if os.path.exists(target_dir):
            QMessageBox.warning(self, tr(self.main_window.settings_store, "Import Sound Scheme"), tr(self.main_window.settings_store, "A sound scheme named '{scheme_name}' already exists.", scheme_name=scheme_name))
            return
        import shutil
        shutil.copytree(folder, target_dir)
        self._reload_sound_scheme_choices()
        index = self.sound_scheme_combo.findText(scheme_name)
        if index >= 0:
            self.sound_scheme_combo.setCurrentIndex(index)
        QMessageBox.information(self, tr(self.main_window.settings_store, "Import Sound Scheme"), tr(self.main_window.settings_store, "Imported sound scheme: {scheme_name}", scheme_name=scheme_name))

    def _make_event_checkbox(self, label, key):
        cb = QCheckBox()
        cb.setChecked(self.main_window.settings_store.sound_event(key))
        cb.setAccessibleName(label)
        cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        return cb

    def _test_sound(self, sound_key):
        sounds.play_event(sound_key)

    def _apply_language(self):
        language = self.language_combo.currentData() or "en"
        self.main_window.settings_store.set("language", language)
        self.refresh_translations()
        self.main_window.refresh_translations()
        QMessageBox.information(self, tr(self.main_window.settings_store, "Language"), tr(self.main_window.settings_store, "Language updated. Restart the app if a window does not refresh immediately."))

    def _apply_shortcuts(self):
        shortcuts = dict(self.main_window.settings_store.get("shortcuts", {}) or {})
        for action_key, edit in self.shortcut_inputs.items():
            shortcuts[action_key] = edit.text().strip()
        self.main_window.settings_store.set("shortcuts", shortcuts)
        self.main_window._reload_shortcuts()
        QMessageBox.information(self, tr(self.main_window.settings_store, "Shortcuts"), tr(self.main_window.settings_store, "Shortcuts updated."))

    # ------------------------------------------------------------------
    # BearWare SDK license (Settings > About)
    # ------------------------------------------------------------------
    def _refresh_license_status(self):
        s = self.main_window.settings_store
        if config.TEAMTALK_REG_NAME and config.TEAMTALK_REG_KEY:
            self.license_status.setText(tr(
                s, "SDK license saved for: {name}",
                name=config.TEAMTALK_REG_NAME))
            self.license_status.setStyleSheet(f"color: {ACCENT}; font-size: 12px; font-weight: bold;")
            if not self.license_name_input.text().strip():
                self.license_name_input.setText(config.TEAMTALK_REG_NAME)
        else:
            self.license_status.setText(tr(
                s, "No SDK license yet - the TeamTalk SDK is running in its 30-day trial mode, which expires and then blocks logging in."))
            self.license_status.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px;")
        self.license_clear_btn.setEnabled(bool(config.TEAMTALK_REG_NAME and config.TEAMTALK_REG_KEY))

    def _save_sdk_license(self):
        s = self.main_window.settings_store
        name = self.license_name_input.text().strip()
        key = self.license_key_input.text().strip()
        if not name or not key:
            QMessageBox.warning(
                self, tr(s, "SDK License"),
                tr(s, "Enter both the license name and the license key from BearWare.dk."))
            return
        try:
            config.save_license(name, key)
        except OSError as exc:
            QMessageBox.warning(
                self, tr(s, "SDK License"),
                tr(s, "Could not write the license file: {error}", error=str(exc)))
            return
        config.TEAMTALK_REG_NAME = name
        config.TEAMTALK_REG_KEY = key
        applied = False
        try:
            from TeamTalk5 import setLicense
            applied = bool(setLicense(name, key))
        except Exception:
            applied = False
        self.license_key_input.clear()
        self._refresh_license_status()
        if applied:
            QMessageBox.information(
                self, tr(s, "SDK License"),
                tr(s, "License saved and applied. Restart ColliderTalk if you still see the trial message."))
        else:
            QMessageBox.information(
                self, tr(s, "SDK License"),
                tr(s, "License saved. Restart ColliderTalk to apply it."))

    def _clear_sdk_license(self):
        s = self.main_window.settings_store
        answer = QMessageBox.question(
            self, tr(s, "SDK License"),
            tr(s, "Remove the saved SDK license from this computer?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        config.clear_license()
        config.TEAMTALK_REG_NAME = ""
        config.TEAMTALK_REG_KEY = ""
        self.license_name_input.clear()
        self.license_key_input.clear()
        self._refresh_license_status()

    def refresh_translations(self):
        s = self.main_window.settings_store
        self.setAccessibleName(tr(s, "Settings Page"))
        self.setAccessibleDescription(tr(s, "Application settings including profile, sound, nickname, and notifications"))
        self.nav_header.setText(f"  {tr(s, 'SettingsNav')}")
        self.back_btn.setText(tr(s, "Back"))
        items = [
            "Preferences",
            "Sound Configuration",
            "Change Nickname",
            "Change Status",
            "Notifications",
            "Monitor",
            "Shortcuts",
            "Help",
            "About",
        ]
        for i, key in enumerate(items):
            if i < self.nav_list.count():
                self.nav_list.item(i).setText(tr(s, key))
        if hasattr(self, "prefs_title"):
            self.prefs_title.setText(tr(s, "Profile Picture"))
            self.prefs_desc.setText(tr(s, "Your profile picture is shown as a circular avatar on your tiles and home screen badge."))
            self.choose_pfp_btn.setText(tr(s, "Choose Picture"))
            self.remove_pfp_btn.setText(tr(s, "Remove"))
        if hasattr(self, "shortcuts_title"):
            self.shortcuts_title.setText(tr(s, "Keyboard shortcuts"))
            self.shortcuts_desc.setText(tr(s, "Choose your own shortcut keys for common actions. Leave a field blank to disable that action."))
            for action_key, label in self.shortcut_labels.items():
                mapping = {
                    "go_home": "Go to Home",
                    "go_server": "Go to Server",
                    "go_settings": "Go to Settings",
                    "toggle_stream": "Toggle Media Stream",
                    "toggle_voice_activation": "Toggle Voice Activation",
                    "toggle_mic": "Toggle Microphone",
                    "toggle_deafen": "Toggle Deafen",
                    "open_dm": "Open Direct Message",
                    "focus_channels": "Focus Channel List",
                    "escape": "Close or Back",
                    "open_sound_schemes": "Open Sound Schemes",
                    "change_nickname": "Open Change Nickname",
                    "change_status": "Open Change Status",
                }
                label.setText(tr(s, mapping[action_key]))
            self.shortcuts_apply_btn.setText(tr(s, "Apply Shortcuts"))
        if hasattr(self, "monitor_page"):
            self.monitor_page.refresh_texts()
        if hasattr(self, "license_title"):
            self.license_title.setText(tr(s, "TeamTalk SDK License"))
            self.license_hint.setText(tr(
                s, "Free for open-source projects: email contact@bearware.dk describing "
                   "ColliderTalk and you will receive a license name and key. Paste them "
                   "here - the key is stored only on this computer (bearware.key)."))
            self.license_name_label.setText(tr(s, "License name:"))
            self.license_key_label.setText(tr(s, "License key:"))
            self.license_save_btn.setText(tr(s, "Save License"))
            self.license_clear_btn.setText(tr(s, "Remove License"))
            self._refresh_license_status()
