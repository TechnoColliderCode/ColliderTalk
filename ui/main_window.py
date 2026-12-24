"""Main window: manages page switching (Home / Server / Settings)."""

import sys
import os
import json
import threading
import time
import queue
import ctypes
import subprocess

from PySide6.QtWidgets import QMainWindow, QStackedWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel
from PySide6.QtCore import Qt, Signal, QObject, QTimer
from PySide6.QtGui import QShortcut, QKeySequence

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

from store import ServerStore, SettingsStore
from bearware_login import is_web_login
from monitor_store import MonitorStore
from monitor import MonitorService
from list_sync import sync_server_and_monitor_lists
from teamtalk_transfer import detect_teamtalk_apps, import_teamtalk_source
from config import APP_NAME, APP_VERSION
import sounds

from .home_page import HomePage
from .accessibility import announce
from .notifications import InAppNotification, ReconnectDialog
from teamtalk_values import STATUSMODE_QUESTION, SUBSCRIPTION_ITEMS
from command_errors import describe
from .i18n import tr


class BackendSignals(QObject):
    event = Signal(dict)


class MainWindow(QMainWindow):
    TT_EVENT_MSG = 0x8001

    def __init__(self, independent=False):
        super().__init__()
        self.independent = independent
        self._web_login = None
        self._server_error_dialog = None
        self._server_error_key = None
        self._server_errors = []
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — TeamTalk5 Client")
        if independent:
            self.setWindowTitle(f"{APP_NAME} Independent Preview v{APP_VERSION}")
        self.setAccessibleName(f'{APP_NAME} Independent Preview' if independent else APP_NAME)
        self.setAccessibleDescription(tr(None, "ColliderTalk main application window"))
        self.setMinimumSize(1100, 700)
        self.resize(1280, 820)

        self.client = None
        self.server_store = ServerStore()
        self.settings_store = SettingsStore()
        from .accessibility import set_settings_store
        set_settings_store(self.settings_store)
        sounds.set_sound_scheme(self.settings_store.get("sound_scheme", "bundled"))
        self.signals = BackendSignals()

        # Built-in TTCom-style monitors: background logins that notify locally.
        self.monitor_store = MonitorStore()
        # Keep the Home server list and Monitor list in step: every saved
        # server also has a Monitor entry (stopped until started).
        try:
            sync_server_and_monitor_lists(self.server_store, self.monitor_store)
        except Exception:
            pass
        self.monitor_service = MonitorService(self.monitor_store, self.settings_store, self)
        self._last_dm_notification = None
        self.in_app_notification = InAppNotification(self)
        self.in_app_notification.clicked.connect(self._open_notification_chat)
        self.monitor_service.notification.connect(self._on_monitor_notification)

        # Auto-reconnect state for a lost server connection.
        self._reconnecting = False
        self._reconnect_entry = None
        self._reconnect_channel_path = ""
        self._reconnect_in_flight = False
        self._reconnect_attempt_started = 0.0
        self._reconnect_dialog = None
        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setInterval(3000)
        self._reconnect_timer.timeout.connect(self._attempt_reconnect)
        self._reconnect_dialog_timer = QTimer(self)
        self._reconnect_dialog_timer.setSingleShot(True)
        self._reconnect_dialog_timer.timeout.connect(self._show_reconnect_dialog)

        self._recent_logins = {}  # user_id -> timestamp, to suppress auto-join sounds
        self._user_status_modes = {}  # user_id -> TeamTalk status mode bitmask
        self._suppress_presence_sounds_until = 0.0
        self._suppress_file_sounds_until = 0.0
        self._completed_transfer_sound_keys = set()
        self._seen_server_users = set()
        self._channel_presence_ready_at = 0.0
        self._transfer_status_by_key = {}
        self._last_file_update_sound_at = 0.0
        self._last_my_channel_sound_at = 0.0

        self._backend_running = False
        self._backend_thread = None

        self.stack = QStackedWidget()
        shell = QWidget()
        self.setCentralWidget(shell)
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Start with the Home page only. The heavier Server and Settings
        # pages are created the first time the user opens them.
        self._server_page = None
        self._settings_page = None
        self.home_page = HomePage(self)

        layout.addWidget(self.home_page.icon_bar)
        layout.addWidget(self.stack, 1)
        self.stack.currentChanged.connect(self.home_page._update_rail_styles)
        self.stack.addWidget(self.home_page)

        self.stack.setCurrentWidget(self.home_page)

        self._shortcuts = []
        self._shortcut_actions = {
            "go_home": lambda: self.stack.setCurrentWidget(self.home_page),
            "go_server": lambda: self.stack.setCurrentWidget(self.server_page),
            "go_settings": lambda: self.stack.setCurrentWidget(self.settings_page),
            "toggle_stream": self._toggle_streaming_shortcut,
            "toggle_voice_activation": self._toggle_voice_activation_shortcut,
            "toggle_mic": self._toggle_mic_shortcut,
            "toggle_deafen": self._toggle_deafen_shortcut,
            "open_dm": self._open_selected_dm_shortcut,
            "focus_channels": self._focus_channel_list_shortcut,
            "focus_history": self._focus_history_shortcut,
            "escape": self._on_escape,
            "open_sound_schemes": self._open_sound_schemes_shortcut,
            "change_nickname": self._open_change_nickname_shortcut,
            "change_status": self._open_change_status_shortcut,
        }
        self._reload_shortcuts()

        self.signals.event.connect(self._handle_event)
        self.refresh_translations()

        # Start saved monitors shortly after launch, once the window is up.
        QTimer.singleShot(1500, self.monitor_service.start_service)
        # Offer to transfer saved servers from another installed TeamTalk app.
        QTimer.singleShot(900, self._check_teamtalk_transfer)

    @property
    def server_page(self):
        if self._server_page is None:
            from .server_page import ServerPage
            page = ServerPage(self)
            self._server_page = page
            for button in (page.control_bar.mic_btn, page.control_bar.camera_btn, page.control_bar.share_btn):
                button.toggled.connect(self.home_page._update_rail_styles)
            self.stack.addWidget(page)
        return self._server_page

    @property
    def settings_page(self):
        if self._settings_page is None:
            from .settings_page import SettingsPage
            page = SettingsPage(self)
            self._settings_page = page
            self.stack.addWidget(page)
        return self._settings_page

    def _refresh_after_teamtalk_transfer(self):
        try:
            self.monitor_service.sync()
        except Exception:
            pass
        try:
            self.home_page.refresh_servers()
            display_name = self.settings_store.get("display_name", "User")
            self.home_page.topbar_name.setText(display_name)
            self.home_page._update_topbar_avatar(display_name)
        except Exception:
            pass
        try:
            if self._settings_page is not None:
                self._settings_page.monitor_page.refresh()
        except Exception:
            pass

    def _check_teamtalk_transfer(self):
        """Detect installed TeamTalk clients and ask once to transfer data."""
        if self.independent:
            return
        try:
            from PySide6.QtWidgets import QMessageBox
            if self.settings_store.get("teamtalk_transfer_prompted", False):
                return
            sources = detect_teamtalk_apps()
            sources = [s for s in sources if (s.get("servers") or [])]
            old_done = self.settings_store.get("teamtalk_transfer_done", {})
            if not isinstance(old_done, dict):
                old_done = {}

            # Upgrade from the earlier build that asked once per TeamTalk app.
            # Do not show the message again: silently finish the sources the
            # user already said Yes to, then remember that the ask is done.
            if old_done:
                for source in sources:
                    if old_done.get(source.get("id", "")) == "imported":
                        try:
                            import_teamtalk_source(
                                source, self.server_store, self.settings_store,
                                self.monitor_store)
                        except Exception:
                            pass
                self.settings_store.set("teamtalk_transfer_prompted", True)
                self._refresh_after_teamtalk_transfer()
                return

            if not sources:
                return
            total_servers = sum(len(s.get("servers", []) or []) for s in sources)
            app_list = ", ".join(
                f"{s.get('name', 'TeamTalk')} ({len(s.get('servers', []) or [])})"
                for s in sources)
            box = QMessageBox(self)
            box.setWindowTitle(tr(self.settings_store, "TeamTalk Data Transfer"))
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(tr(
                self.settings_store,
                "TeamTalk app detected, do you wish to transfer the data "
                "from that Client over to here?"))
            box.setInformativeText(tr(
                self.settings_store,
                "Detected: {apps}\nSaved servers found: {count}",
                apps=app_list, count=total_servers))
            yes_btn = box.addButton(QMessageBox.StandardButton.Yes)
            box.addButton(QMessageBox.StandardButton.No)
            box.setDefaultButton(yes_btn)
            box.exec()
            # Ask once only: any answer is remembered for good.
            self.settings_store.set("teamtalk_transfer_prompted", True)
            done = {}
            if box.clickedButton() is yes_btn:
                total_added_servers = 0
                total_added_monitors = 0
                total_skipped = 0
                for source in sources:
                    try:
                        result = import_teamtalk_source(
                            source, self.server_store, self.settings_store,
                            self.monitor_store)
                        done[source.get("id", "")] = "imported"
                        total_added_servers += result.get("servers_added", 0)
                        total_added_monitors += result.get("monitors_added", 0)
                        total_skipped += result.get("servers_skipped", 0)
                    except Exception:
                        done[source.get("id", "")] = "imported"
                self.settings_store.set("teamtalk_transfer_done", done)
                self._refresh_after_teamtalk_transfer()
                QMessageBox.information(
                    self, tr(self.settings_store, "Transfer Complete"),
                    tr(self.settings_store,
                       "Transferred TeamTalk data:\n"
                       "{servers} server(s) added ({skipped} already saved), "
                       "{monitors} monitor(s) added.",
                       servers=total_added_servers,
                       skipped=total_skipped,
                       monitors=total_added_monitors))
            else:
                for source in sources:
                    done[source.get("id", "")] = "declined"
                self.settings_store.set("teamtalk_transfer_done", done)
        except Exception:
            pass

    def closeEvent(self, event):
        self._forget_web_login()
        if self.independent and self._settings_page is not None:
            self._settings_page.media_bot_page.manager.shutdown()
        try:
            self.monitor_service.stop_service()
        except Exception:
            pass
        try:
            self.stop_backend()
        except Exception:
            pass
        super().closeEvent(event)

    def _forget_web_login(self):
        if self._web_login is not None:
            self._web_login.clear()
            self._web_login = None

    def navigate_home(self):
        self._stop_reconnect_state()
        self._pending_login = None
        if self._server_page is not None:
            try:
                self._server_page.control_bar.force_stop_recording()
            except Exception:
                pass
            try:
                self._server_page.control_bar.stop_camera()
            except Exception:
                pass
        self.stop_backend()
        self._forget_web_login()
        self.client = None
        try:
            self.monitor_service.resume_all_paused()
        except Exception:
            pass
        if self._server_page is not None:
            self._server_page.reset_desktop_view()
        self.stack.setCurrentWidget(self.home_page)
        self.home_page.refresh_servers()
        self._announce(tr(self.settings_store, "Returned to home screen"))

    # ---- Auto-reconnect after a lost connection ----

    def _begin_reconnect(self, entry):
        if self._reconnecting:
            return
        self._reconnecting = True
        self._reconnect_entry = entry
        self._reconnect_channel_path = ""
        cid = int(getattr(self._server_page, "current_channel_id", 0) or 0)
        if cid and self.client:
            try:
                self._reconnect_channel_path = str(self.client.getChannelPath(cid) or "")
            except Exception:
                pass
        self._reconnect_in_flight = False
        self._reconnect_attempt_started = 0.0
        self._log_event(tr(self.settings_store, "Connection to server lost. Trying to reconnect..."), "error")
        if self.settings_store.sound_event("connection_lost"):
            sounds.play_event("connection_lost")
        self._announce(tr(self.settings_store, "Connection lost. Trying to reconnect."))
        if self._server_page is not None:
            try:
                self._server_page.control_bar.force_stop_recording()
            except Exception:
                pass
            try:
                self._server_page.control_bar.stop_camera()
            except Exception:
                pass
        try:
            self.stop_backend()
        except Exception:
            pass
        self.client = None
        self._pending_login = None
        self._reconnect_timer.start()
        QTimer.singleShot(400, self._attempt_reconnect)
        self._reconnect_dialog_timer.start(30000)

    def _attempt_reconnect(self):
        if not self._reconnecting:
            return
        entry = self._reconnect_entry
        if entry is None:
            self._cancel_reconnect()
            return
        if self.stack.currentWidget() is not self.server_page:
            self.stack.setCurrentWidget(self.server_page)
        now = time.monotonic()
        if self._reconnect_in_flight:
            if now - self._reconnect_attempt_started < 12.0:
                return
            self._end_reconnect_attempt()
        self._reconnect_in_flight = True
        self._reconnect_attempt_started = now
        ok = False
        try:
            self.start_backend()
            self._pending_login = entry
            self.server_page.current_channel_id = 0
            self.server_page.my_user_id = 0
            self.server_page.users = []
            self.server_page.set_current_server(entry)
            try:
                devs, def_in, def_out = self.client.get_sound_devices()
                self.client.init_duplex(def_in, def_out)
            except Exception as e:
                print(f"[Sound init warning] {e}")
            ok = self.client.start_connect(
                entry.host, entry.tcp_port, entry.udp_port, entry.encrypted)
        except Exception as e:
            print(f"[Reconnect warning] {e}")
        if not ok:
            self._end_reconnect_attempt()

    def _end_reconnect_attempt(self):
        self._reconnect_in_flight = False
        try:
            self.stop_backend()
        except Exception:
            pass
        self.client = None

    def _finish_reconnect(self):
        self._stop_reconnect_state()
        self._log_event(tr(self.settings_store, "Reconnected to the server."), "login")
        self._announce(tr(self.settings_store, "Reconnected to the server."))

    def _cancel_reconnect(self):
        if not self._reconnecting and not (
                self._reconnect_dialog is not None and self._reconnect_dialog.isVisible()):
            return
        self._stop_reconnect_state()
        self._log_event(tr(self.settings_store, "Reconnection cancelled."), "info")
        self._announce(tr(self.settings_store, "Reconnection cancelled."))
        self.navigate_home()

    def _stop_reconnect_state(self):
        self._reconnecting = False
        self._reconnect_entry = None
        self._reconnect_channel_path = ""
        self._reconnect_in_flight = False
        self._reconnect_attempt_started = 0.0
        try:
            self._reconnect_timer.stop()
        except Exception:
            pass
        try:
            self._reconnect_dialog_timer.stop()
        except Exception:
            pass
        self._hide_reconnect_dialog()

    def _show_reconnect_dialog(self):
        if not self._reconnecting:
            return
        message = tr(
            self.settings_store,
            "The Signal Has Been Lost or The Internet Connection Has Gone Offline. "
            "We Are Currently Trying to Reconnect, Please Wait...")
        if self._reconnect_dialog is None:
            self._reconnect_dialog = ReconnectDialog(
                self,
                title=tr(self.settings_store, "Reconnecting"),
                message=message,
                cancel_text=tr(self.settings_store, "Cancel"),
                accessible_description=tr(
                    self.settings_store,
                    "ColliderTalk is trying to reconnect to the server. "
                    "Use the Cancel button to stop reconnecting."))
            self._reconnect_dialog.cancelled.connect(self._cancel_reconnect)
        self._reconnect_dialog.adjustSize()
        try:
            center = self.frameGeometry().center()
            self._reconnect_dialog.move(
                center.x() - self._reconnect_dialog.width() // 2,
                center.y() - self._reconnect_dialog.height() // 2)
        except Exception:
            pass
        self._reconnect_dialog.show()
        self._reconnect_dialog.raise_()
        self._reconnect_dialog.activateWindow()
        self._announce(message)

    def _hide_reconnect_dialog(self):
        try:
            if self._reconnect_dialog is not None:
                self._reconnect_dialog.hide()
        except Exception:
            pass

    def navigate_server(self):
        self.stack.setCurrentWidget(self.server_page)
        self._announce(tr(self.settings_store, "Connected to server"))

    def navigate_settings(self, back_to="home"):
        self.settings_page.set_back_target(back_to)
        self.settings_page.refresh_runtime_state()
        self.stack.setCurrentWidget(self.settings_page)
        self._announce(tr(self.settings_store, "Settings opened"))

    def navigate_settings_section(self, row, back_to="home"):
        self.navigate_settings(back_to)
        try:
            self.settings_page.nav_list.setCurrentRow(int(row))
        except Exception:
            pass

    def voice_echo_reverb_config(self):
        return {
            "voice_echo_enabled": bool(self.settings_store.get("voice_echo_enabled", True)),
            "voice_reverb_enabled": bool(self.settings_store.get("voice_reverb_enabled", True)),
            "voice_echo_level": int(self.settings_store.get("voice_echo_level", 100) or 0),
            "voice_reverb_level": int(self.settings_store.get("voice_reverb_level", 100) or 0),
            "voice_reverb_room_size": int(self.settings_store.get("voice_reverb_room_size", 100) or 0),
        }

    def show_voice_effects_dialog(self):
        from .voice_effects_dialog import VoiceEffectsDialog
        dlg = getattr(self, "_voice_effects_dialog", None)
        if dlg is None:
            dlg = VoiceEffectsDialog(self)
            self._voice_effects_dialog = dlg
        dlg.reload()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def launch_new_instance(self):
        try:
            if getattr(sys, "frozen", False):
                subprocess.Popen([sys.executable], cwd=os.path.dirname(sys.executable))
            else:
                app_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
                subprocess.Popen([sys.executable, "independent.py" if self.independent else "main.py"], cwd=app_root)
            self._announce(tr(self.settings_store, "Opened a new ColliderTalk window"))
            return True
        except Exception:
            return False

    def _on_escape(self):
        if self._settings_page is not None and self.stack.currentWidget() == self._settings_page:
            self._settings_page._go_back()
        elif self._server_page is not None and self.stack.currentWidget() == self._server_page and hasattr(self._server_page, 'chat_panel'):
            if self._server_page.chat_panel.isVisible():
                self._server_page._toggle_chat_panel()

    def start_backend(self):
        if self._backend_running:
            return
        self._backend_running = True
        if self.independent:
            from independent_client import IndependentClient
            self.client = IndependentClient(self, self._handle_event)
            return
        from teamtalk_client import Client
        hwnd = int(self.winId()) if sys.platform == "win32" else 0
        if sys.platform == "win32" and hwnd > 1:
            self.client = Client(hwnd=hwnd, event_msg=self.TT_EVENT_MSG)
            self._backend_thread = None
        else:
            self.client = Client()
            self._backend_thread = threading.Thread(target=self._poll_loop, daemon=True)
            self._backend_thread.start()

    def stop_backend(self):
        self._backend_running = False
        if self.independent and self.client:
            self.client.stop()
            self.client = None
            if self._server_page is not None:
                self._server_page.end_independent_session()
            self._user_status_modes.clear()
            return
        try:
            if self.client:
                self.client.do_logout()
        except Exception:
            pass
        try:
            if self.client:
                self.client.disconnect()
        except Exception:
            pass
        if self.client:
            self.client.stop()

    def _poll_loop(self):
        while self._backend_running:
            try:
                self.client.runEventLoop(50)
            except Exception:
                time.sleep(0.05)
            events = self.client.drain_events()
            for name, payload in events:
                self.signals.event.emit({"_name": name, **payload})

    def nativeEvent(self, eventType, message):
        if not getattr(self, "independent", False) and sys.platform == "win32" and self._backend_running and self.client:
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == self.TT_EVENT_MSG:
                    # One TeamTalk event per posted window message.
                    self.client.runEventLoop(0)
                    for name, payload in self.client.drain_events():
                        self.signals.event.emit({"_name": name, **payload})
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def _handle_event(self, event):
        name = event.get("_name", event.get("type", ""))

        if name == "connect_success":
            self._log_event(tr(self.settings_store, "Connected to server. Logging in..."), "connect")
            entry = getattr(self, '_pending_login', None)
            if entry:
                nickname = self.settings_store.get("display_name", "User")
                if self.independent and self._web_login is not None:
                    self._log_event("Authorizing this server with BearWare.dk…", "connect")
                    self.client.web_login(nickname, self._web_login)
                else:
                    self.client.do_login(nickname, entry.username, entry.password)
                self._pending_login = None
        elif name == "connect_failed":
            if self._reconnecting:
                self._end_reconnect_attempt()
                return
            reason = event.get("message") if self.independent else None
            self._log_event(reason or tr(self.settings_store, "Connection failed."), "error")
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, tr(self.settings_store, "Connection Failed"),
                                reason or tr(self.settings_store, "Could not connect to server."))
            self.navigate_home()
        elif name == "connection_lost":
            if self._reconnecting:
                self._end_reconnect_attempt()
                return
            entry = getattr(self.server_page, "current_server", None)
            if entry is not None:
                self._begin_reconnect(entry)
                return
            self._log_event(tr(self.settings_store, "Connection to server lost."), "error")
            if self.settings_store.sound_event("connection_lost"):
                sounds.play_event("connection_lost")
            self.navigate_home()
        elif name == "connect_crypt_error":
            from PySide6.QtWidgets import QMessageBox
            msg = event.get("message") or tr(self.settings_store, "TLS setup failed while connecting to the server.")
            self._log_event(msg, "error")
            if self._reconnecting:
                self._stop_reconnect_state()
            QMessageBox.warning(self, tr(self.settings_store, "Secure Connection Failed"), msg)
            self.navigate_home()
        elif name == "login_success":
            was_reconnecting = self._reconnecting
            self._log_event(tr(self.settings_store, "Logged in."), "login")
            self.server_page.on_login_success(event.get("user_id", 0))
            my_user_id = int(event.get("user_id", 0) or 0)
            self._user_status_modes[my_user_id] = 0
            now = time.time()
            self._suppress_presence_sounds_until = now + 4.0
            self._suppress_file_sounds_until = now + 6.0
            self._completed_transfer_sound_keys.clear()
            self._transfer_status_by_key.clear()
            self._seen_server_users = {my_user_id} if my_user_id else set()
            self._channel_presence_ready_at = 0.0
            mic_enabled = bool(self.settings_store.get("mic_enabled", True))
            deafen = bool(self.settings_store.get("deafen", False))
            if self.independent:
                # Independent sessions always start with transmission off.
                mic_enabled = False
                self.settings_store.set("mic_enabled", False)
            self.client.set_mic_enabled(mic_enabled and not deafen)
            self.client.set_output_muted(deafen)
            self.client.set_voice_activation(
                bool(self.settings_store.get("voice_activation", False)),
                float(self.settings_store.get("voice_activation_level", 0.05) or 0.05),
            )
            self.client.set_voice_effect(
                self.settings_store.get("voice_effect", "normal"),
                self.voice_echo_reverb_config(),
            )
            try:
                self.client.set_desktop_audio_volume(
                    float(self.settings_store.get("desktop_audio_volume", 100)) / 100.0)
            except Exception:
                pass
            self.server_page.control_bar.set_mic_state(mic_enabled and not deafen)
            self.server_page.control_bar.set_deafen_state(deafen)
            entry = getattr(self.server_page, "current_server", None)
            if entry:
                # Keep monitors online while the user joins the server too.
                self.server_store.touch_connected(entry.id)
                self.home_page.refresh_servers()
                if was_reconnecting:
                    channel_path = self._reconnect_channel_path or entry.channel or ""
                    if channel_path:
                        self.client.join_channel_by_path(channel_path, "")
                elif self.settings_store.get("auto_join_channel", True):
                    path = entry.channel
                    if self.independent and not path and not self.client.my_channel():
                        # A server-only link has no path. Join the lobby muted.
                        path = "/"
                    if path:
                        self.client.join_channel_by_path(path, "")
            try:
                self._maybe_send_avatar(force=True)
            except Exception:
                pass
            if self.settings_store.sound_event("login"):
                sounds.play_event("login")
            if was_reconnecting:
                self._finish_reconnect()
        elif name == "login_failed":
            reason = tr(self.settings_store, "The server rejected the login details.")
            if self.independent and event.get("number"):
                reason = describe(event.get("number"), event.get("server_message"))
            elif self.independent and event.get("message"):
                reason = event["message"]
            if self._web_login is not None:
                if not event.get("number"):
                    reason = event.get("message") or "The server rejected BearWare.dk login. Check that this account is allowed on the server."
                if str(event.get("number")) == "3016":
                    reason += "\n\nYour saved sign-in has not changed."
                self._forget_web_login()
            self._log_event(reason, "error")
            from PySide6.QtWidgets import QMessageBox
            if self._reconnecting:
                self._stop_reconnect_state()
            QMessageBox.warning(self, tr(self.settings_store, "Login Failed"), reason)
            self.navigate_home()
        elif name == "channel_new":
            self.server_page.on_channel_update()
        elif name == "channel_update":
            self.server_page.on_channel_update()
        elif name == "channel_remove":
            self.server_page.on_channel_update()
        elif name == "my_channel_joined":
            previous_channel_id = int(self.server_page.current_channel_id or 0)
            channel_id = int(event.get("channel_id", 0) or 0)
            self.server_page.on_my_channel_joined(channel_id)
            self._channel_presence_ready_at = time.time() + 2.0
            try:
                self._maybe_send_avatar(force=True)
            except Exception:
                pass
            if (
                channel_id
                and channel_id != previous_channel_id
                and time.time() - float(self._last_my_channel_sound_at or 0.0) > 1.0
                and self.settings_store.sound_event("user_joined")
            ):
                self._last_my_channel_sound_at = time.time()
                sounds.play_event("join_channel")
        elif name == "user_logged_in":
            user = event.get("user", {})
            uid = int(user.get("user_id", 0) or 0)
            if uid:
                self._seen_server_users.add(uid)
            self.server_page.on_user_joined(user)
            try:
                self.server_page.apply_user_subscriptions(user)
            except Exception:
                pass
            if uid and uid != self.server_page.my_user_id:
                if not self._presence_sound_suppressed() and self.settings_store.sound_event("login"):
                    sounds.play_event("login")
                try:
                    self._maybe_send_avatar()
                except Exception:
                    pass
        elif name == "user_logged_out":
            self.server_page.on_user_left(event.get("user", {}))
            user = event.get("user", {})
            uid = user.get("user_id", 0)
            if self.independent:
                self.server_page.close_conversation(uid)
            self._seen_server_users.discard(uid)
            self._user_status_modes.pop(uid, None)
            if uid and uid != self.server_page.my_user_id:
                if self.settings_store.sound_event("logout"):
                    sounds.play_event("logout")
        elif name == "user_update":
            user = event.get("user", {})
            uid = user.get("user_id", 0)
            old_mode = self._user_status_modes.get(uid, 0)
            new_mode = user.get("status_mode", 0)
            self._user_status_modes[uid] = new_mode
            self.server_page.on_user_update(user)
            if uid == self.server_page.my_user_id:
                old_question = bool(old_mode & STATUSMODE_QUESTION)
                new_question = bool(new_mode & STATUSMODE_QUESTION)
                if new_question and not old_question and self.settings_store.sound_event("question_mode"):
                    sounds.play_event("question_mode")
        elif name == "user_joined":
            user = event.get("user", {})
            uid = int(user.get("user_id", 0) or 0)
            joined_channel_id = int(user.get("channel_id", 0) or 0)
            self._user_status_modes[uid] = user.get("status_mode", 0)
            if self.independent and uid not in self._seen_server_users:
                self._seen_server_users.add(uid)
                self.server_page.apply_user_subscriptions(user)
            self.server_page.on_user_channel_join(user)
            try:
                if uid != self.server_page.my_user_id:
                    self._maybe_send_avatar()
            except Exception:
                pass
            if (
                uid != self.server_page.my_user_id
                and self.server_page.current_channel_id
                and joined_channel_id == self.server_page.current_channel_id
                and time.time() >= float(self._channel_presence_ready_at or 0.0)
                and self.settings_store.sound_event("user_joined")
                and not self._presence_sound_suppressed()
            ):
                sounds.play_event("join_channel")
        elif name == "user_left":
            user = event.get("user", {})
            left_channel = event.get("channel_id", 0)
            if self.independent and user.get("visible") is False:
                uid = user.get("user_id", 0)
                self.server_page.close_conversation(uid)
                self._seen_server_users.discard(uid)
                self._user_status_modes.pop(uid, None)
            self.server_page.on_user_left(user)
            if (
                user.get("user_id", 0) != self.server_page.my_user_id
                and left_channel == self.server_page.current_channel_id
                and self.server_page.current_channel_id
                and time.time() >= float(self._channel_presence_ready_at or 0.0)
            ):
                if self.settings_store.sound_event("user_left") and not self._presence_sound_suppressed():
                    sounds.play_event("leave_channel")
        elif name == "user_state_change":
            self.server_page.on_user_talking(event.get("user", {}))
        elif name == "text_message":
            msg = event.get("message", {})
            if self.independent and not self.server_page.accepts_message(msg):
                return
            self.server_page.on_text_message(msg)
            is_me = msg.get("from_user_id", 0) == self.server_page.my_user_id
            msg_type = msg.get("msg_type", 0)
            if is_me and self.settings_store.sound_event("message_self"):
                sounds.play_event("message_self")
            elif not is_me and msg_type == 1 and self.settings_store.sound_event("private_message"):
                sounds.play_event("private_message")
            elif not is_me and self.settings_store.sound_event("channel_message"):
                sounds.play_event("channel_message")
        elif name == "file_new":
            self.server_page.on_file_new(event.get("file", {}))
            if self.settings_store.sound_event("file_update") and not self._file_sound_suppressed() and self._allow_file_update_sound():
                sounds.play_event("file_update")
        elif name == "file_remove":
            self.server_page.on_file_remove(event.get("file", {}))
            if self.settings_store.sound_event("file_update") and not self._file_sound_suppressed() and self._allow_file_update_sound():
                sounds.play_event("file_update")
        elif name == "stream_media_file":
            self.server_page.on_stream_media_file(event.get("media", {}))
        elif name == "desktop_frame":
            self.server_page.on_desktop_frame_notify(event.get("user_id", 0))
        elif name in ("desktop_share_started", "desktop_share_stopped"):
            self.server_page.on_own_share_changed(name == "desktop_share_started")
        elif name == "avatar_updated":
            self.server_page.voice_grid.refresh(force=True)
            self.server_page.channel_sidebar.refresh()
        elif name == "logged_out":
            self._log_event(tr(self.settings_store, "Logged out."), "login")
            if self.settings_store.sound_event("logout"):
                sounds.play_event("logout")
        elif name in ("user_account_new", "user_account_remove", "banned_user"):
            account_name = event.get("username", "") or event.get("user", {}).get("username", "")
            if name == "user_account_new":
                self._log_event(tr(self.settings_store, "User account created: {name}", name=account_name or "?"), "sys")
            elif name == "user_account_remove":
                self._log_event(tr(self.settings_store, "User account removed: {name}", name=account_name or "?"), "sys")
            else:
                self._log_event(tr(self.settings_store, "User banned: {name}", name=account_name or "?"), "error")
            self.server_page.refresh_server_management()
        elif name == "server_statistics":
            self.server_page.on_server_stats(event.get("stats", {}))
            self.server_page.refresh_server_management_stats(event.get("stats", {}))
        elif name == "sound_device_changed":
            pass
        elif name == "file_transfer":
            transfer = event.get("transfer", {})
            status = transfer.get("status", 0)
            transfer_key = (
                str(transfer.get("remote_name", "") or ""),
                str(transfer.get("local_path", "") or ""),
                int(transfer.get("channel_id", 0) or 0),
                bool(transfer.get("inbound", False)),
                int(transfer.get("size", 0) or 0),
            )
            prev_status = self._transfer_status_by_key.get(transfer_key)
            self._transfer_status_by_key[transfer_key] = status
            if status == 3 and prev_status != 3:
                self._log_event(
                    tr(self.settings_store, "File transfer complete: {name}", name=transfer.get("remote_name", "") or "?"),
                    "file",
                )
            if (
                status == 3
                and prev_status != 3
                and self.settings_store.sound_event("file_transfer_complete")
                and not self._file_sound_suppressed()
                and transfer_key not in self._completed_transfer_sound_keys
            ):
                self._completed_transfer_sound_keys.add(transfer_key)
                sounds.play_event("file_tx_complete")
        elif name == "cmd_error":
            self._handle_command_error(event)
        elif name == "admin_confirmed":
            self._log_event(event["message"], "sys")
            self._announce(event["message"])
            dialog = self.server_page.server_management_page
            if event["refresh"] and dialog and dialog.isVisible():
                dialog.refresh_confirmed(event["refresh"])
        elif name == "server_command_error":
            self._queue_server_error(event)
        elif name == "subscription_confirmed":
            user = event["user"]
            participant = user.get("nickname") or user.get("username") or "User"
            key = "{label} from {name} enabled" if event["enabled"] else "{label} from {name} disabled"
            for _, bit, label in SUBSCRIPTION_ITEMS:
                if event["bits"] & bit:
                    self._announce(tr(self.settings_store, key, label=tr(self.settings_store, label), name=participant))
        elif name == "transport_notice":
            text = event["message"]
            self._log_event(text, "error")
            self.server_page.chat_panel.on_system_message(text)
            self._announce(text)
        elif name == "internal_error":
            msg = (event.get("message") or "").strip()
            lowered = msg.lower()
            if "trial" in lowered or "expire" in lowered:
                return
            if msg:
                self._log_event(msg, "error")

    def _queue_server_error(self, event):
        key = (event.get("command_id"), event.get("title"), event.get("reason"))
        if self._server_error_key == key:
            return
        if any(queued[0] == key for queued in self._server_errors):
            return
        self._log_event(event["reason"], "error")
        page = getattr(self, "_server_page", None)
        if page is not None:
            page.chat_panel.on_system_message(event["reason"])
        self._server_errors.append((key, event))
        self._show_next_server_error()

    def _show_next_server_error(self):
        from PySide6.QtWidgets import QApplication, QMessageBox
        if self._server_error_dialog is not None or not self._server_errors:
            return
        key, event = self._server_errors.pop(0)
        parent = QApplication.activeModalWidget() or self
        dialog = QMessageBox(parent)
        dialog.setWindowTitle(event["title"])
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(event["reason"])
        dialog.setAccessibleName(event["title"])
        dialog.setAccessibleDescription(event["reason"])
        dialog.setStandardButtons(QMessageBox.StandardButton.Ok)
        dialog.setDefaultButton(QMessageBox.StandardButton.Ok)
        self._server_error_key = key
        self._server_error_dialog = dialog

        def finished(_result):
            self._server_error_dialog = None
            self._server_error_key = None
            dialog.deleteLater()
            QTimer.singleShot(0, self._show_next_server_error)

        dialog.finished.connect(finished)
        dialog.open()
        dialog.button(QMessageBox.StandardButton.Ok).setFocus()

    def connect_to_server(self, entry):
        web = self.independent and is_web_login(entry.username)
        switching = self.client and self._server_page and self._server_page.current_server
        if switching:
            if switching.id == entry.id and web == (self._web_login is not None):
                self.home_page._return_to_call()
                return
            from PySide6.QtWidgets import QMessageBox
            if QMessageBox.question(self, "Switch server", "Leave the current server and connect to this one?",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        account = None
        if web:
            from .bearware_dialog import BearWareDialog
            from bearware_login import WebLoginError
            import bearware_store
            from PySide6.QtWidgets import QMessageBox
            try:
                account = bearware_store.load()
            except WebLoginError as exc:
                QMessageBox.warning(self, "BearWare.dk", str(exc))
            if account is None:
                account = BearWareDialog.prompt(self, entry)
            elif not entry.encrypted:
                confirm = QMessageBox(self)
                confirm.setWindowTitle("Unencrypted TeamTalk connection")
                confirm.setTextFormat(Qt.TextFormat.PlainText)
                confirm.setText(f"Use {account.username} on {entry.host}:{entry.tcp_port}? "
                                "This server connection is unencrypted. Your BearWare.dk password and token stay private.")
                confirm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
                confirm.setDefaultButton(QMessageBox.StandardButton.No)
                if confirm.exec() != QMessageBox.StandardButton.Yes:
                    account.clear()
                    return
            if account is None:
                return
        if switching:
            self.navigate_home()
        self._web_login = account
        if self._reconnecting:
            self._stop_reconnect_state()
        self.start_backend()
        self._pending_login = entry
        try:
            self.server_page.chat_panel.clear_log()
            self.server_page.chat_panel.append_log(
                tr(self.settings_store, "Connecting to {host}:{port} ...", host=entry.host, port=entry.tcp_port),
                "connect",
            )
        except Exception:
            pass
        self.server_page.current_channel_id = 0
        self.server_page.my_user_id = 0
        self.server_page.users = []
        self.server_page.set_current_server(entry)
        self.navigate_server()
        self._announce(tr(self.settings_store, "Connecting to {name}", name=entry.name or entry.host))

        try:
            # Init sound devices first
            devs, def_in, def_out = self.client.get_sound_devices()
            self.client.init_duplex(def_in, def_out)
        except Exception as e:
            print(f"[Sound init warning] {e}")

        ok = self.client.start_connect(entry.host, entry.tcp_port, entry.udp_port, entry.encrypted)
        if not ok:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, tr(self.settings_store, "Connection Failed"),
                                tr(self.settings_store, "Could not connect to {host}:{port}\n\nCheck the address and port, and make sure the server is online.", host=entry.host, port=entry.tcp_port))
            self.navigate_home()

    def _announce(self, message):
        announce(message)

    def _log_event(self, text, kind="info"):
        try:
            self.server_page.chat_panel.append_log(text, kind)
        except Exception:
            pass

    def _on_monitor_notification(self, note):
        """React to a monitor event. Direct messages use an in-app banner."""
        dm = note.get("dm")
        if isinstance(dm, dict) and not dm.get("is_me"):
            if not bool(self.settings_store.get("monitor_dm_notifications", False)):
                return
            try:
                if self.settings_store.get("monitor_sounds", True):
                    sound_key = note.get("sound", "")
                    if sound_key:
                        sounds.play_event(sound_key)
            except Exception:
                pass
            self._show_dm_notification(dm, note)
            return
        text = str(note.get("text", "") or "")
        if not text:
            return
        try:
            if self.settings_store.get("monitor_sounds", True):
                sound_key = note.get("sound", "")
                if sound_key:
                    sounds.play_event(sound_key)
        except Exception:
            pass
        from .accessibility import speak_event
        speak_event(text)

    def _show_dm_notification(self, dm, note):
        sender = (dm.get("display_name") or dm.get("name") or
                  dm.get("username") or tr(self.settings_store, "Someone"))
        message = str(dm.get("message") or "").strip()
        self._last_dm_notification = dict(dm)
        title = tr(self.settings_store, "New message from {name}", name=sender)
        self.in_app_notification.show_message(
            title,
            message,
            badge_text=sender,
            accessible_name=f"{title}: {message}",
            dismiss_label=tr(self.settings_store, "Dismiss notification"))
        self._position_in_app_notification()
        from .accessibility import speak_event
        speak_event(f"{title}: {message}")

    def _position_in_app_notification(self):
        try:
            notice = self.in_app_notification
            notice.adjustSize()
            x = max(12, self.width() - notice.width() - 24)
            notice.move(x, 84)
            notice.raise_()
        except Exception:
            pass

    def _open_notification_chat(self):
        dm = self._last_dm_notification
        try:
            self.in_app_notification.dismiss()
        except Exception:
            pass
        if not isinstance(dm, dict):
            return
        self.stack.setCurrentWidget(self.home_page)
        try:
            self.home_page.open_ttcom_conversation(dm)
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "in_app_notification") and self.in_app_notification.isVisible():
            self._position_in_app_notification()

    def _add_shortcut(self, key, callback, application_wide=False):
        shortcut = QShortcut(QKeySequence(key), self)
        shortcut.setAutoRepeat(False)
        if application_wide:
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        shortcut.activated.connect(callback)
        self._shortcuts.append(shortcut)

    def _clear_shortcuts(self):
        for shortcut in self._shortcuts:
            try:
                shortcut.setParent(None)
                shortcut.deleteLater()
            except Exception:
                pass
        self._shortcuts = []

    def _reload_shortcuts(self):
        self._clear_shortcuts()
        shortcuts = dict(self.settings_store.get("shortcuts", {}) or {})
        for action, callback in self._shortcut_actions.items():
            key = str(shortcuts.get(action, "") or "").strip()
            if key:
                self._add_shortcut(key, callback,
                                   application_wide=(action == "focus_channels"))

    def _toggle_streaming_shortcut(self):
        if self._server_page is not None and self.stack.currentWidget() == self._server_page and self._server_page.chat_panel.isVisible():
            self._server_page.chat_panel.toggle_media_stream()

    def _maybe_send_avatar(self, force=False):
        # Avatar sync is opt-in: never transmit anything unless the user
        # explicitly enabled sharing, because other TeamTalk clients (e.g.
        # TT Coms) render these messages in their DM windows.
        if not bool(self.settings_store.get("share_profile_picture", False)):
            return
        if self.client:
            self.client.send_profile_picture(force=force)

    def _toggle_voice_activation_shortcut(self):
        enabled = not bool(self.settings_store.get("voice_activation", False))
        self.settings_store.set("voice_activation", enabled)
        level = float(self.settings_store.get("voice_activation_level", 0.05) or 0.05)
        if self.client:
            self.client.set_voice_activation(enabled, level)
        if sounds.has_event_sound("voiceact_on" if enabled else "voiceact_off"):
            sounds.play_event("voiceact_on" if enabled else "voiceact_off")
        self._announce(tr(self.settings_store, "Voice activation on" if enabled else "Voice activation off"))
        if self._settings_page is not None and hasattr(self._settings_page, "voice_activation_enabled_cb"):
            self._settings_page.voice_activation_enabled_cb.setChecked(enabled)

    def _toggle_mic_shortcut(self):
        self.server_page.control_bar.mic_btn.click()
        self._announce(tr(self.settings_store, "Microphone on" if self.server_page.control_bar.mic_btn.isChecked() else "Microphone off"))

    def _toggle_deafen_shortcut(self):
        self.server_page.control_bar.deafen_btn.click()
        self._announce(tr(self.settings_store, "Deafen toggled"))

    def _open_selected_dm_shortcut(self):
        if self._server_page is not None and self.stack.currentWidget() == self._server_page:
            self._server_page.channel_sidebar.open_selected_dm()

    def _focus_history_shortcut(self):
        if self._server_page is not None and self.stack.currentWidget() == self._server_page:
            self._server_page.focus_chat_history()

    def _focus_channel_list_shortcut(self):
        if self.stack.currentWidget() != self.server_page:
            self.stack.setCurrentWidget(self.server_page)
        try:
            self.raise_()
            self.activateWindow()
        except Exception:
            pass
        self.server_page.channel_sidebar.focus_tree()

    def _open_sound_schemes_shortcut(self):
        self.navigate_settings_section(3, "server" if self.stack.currentWidget() == self.server_page else "home")

    def _open_change_nickname_shortcut(self):
        self.navigate_settings_section(1, "server" if self.stack.currentWidget() == self.server_page else "home")
        try:
            self.settings_page.nick_input.setFocus()
        except Exception:
            pass

    def _open_change_status_shortcut(self):
        self.navigate_settings_section(2, "server" if self.stack.currentWidget() == self.server_page else "home")
        try:
            self.settings_page.status_combo.setFocus()
        except Exception:
            pass

    def _handle_command_error(self, event):
        from PySide6.QtWidgets import QMessageBox

        message = (event.get("message") or "").strip()
        lowered = message.lower()

        if "trial" in lowered or "expire" in lowered:
            return

        if message:
            self._log_event(message, "error")

        if any(token in lowered for token in ("login", "username", "password", "account")):
            if self._reconnecting:
                self._stop_reconnect_state()
            QMessageBox.warning(self, tr(self.settings_store, "Login Failed"), message or tr(self.settings_store, "The server rejected the login details."))
            self.navigate_home()
            return

        if self._reconnecting:
            return

        if any(token in lowered for token in ("channel", "join")):
            QMessageBox.warning(self, tr(self.settings_store, "Channel Join Failed"), message or tr(self.settings_store, "Could not join that channel."))
            return

        if message:
            QMessageBox.warning(self, tr(self.settings_store, "Server Error"), message)

    def refresh_translations(self):
        self.setAccessibleDescription(tr(self.settings_store, "ColliderTalk main application window"))
        if self._server_page is not None:
            self._server_page.refresh_translations()
        if self._settings_page is not None:
            self._settings_page.refresh_translations()

    def _presence_sound_suppressed(self):
        return time.time() < float(self._suppress_presence_sounds_until or 0.0)

    def _file_sound_suppressed(self):
        return time.time() < float(self._suppress_file_sounds_until or 0.0)

    def _allow_file_update_sound(self):
        now = time.time()
        if now - float(self._last_file_update_sound_at or 0.0) < 1.5:
            return False
        self._last_file_update_sound_at = now
        return True
