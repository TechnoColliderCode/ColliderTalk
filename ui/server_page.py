"""Server page: channel tree on the left; chat and files in the main area.

Screen shares and cameras appear above the chat only while they are active.
"""

import threading
import time

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QSplitter, QListWidget, QListWidgetItem, QStackedWidget, QTextEdit,
    QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QMenu, QMessageBox, QGridLayout, QScrollArea, QSizePolicy, QApplication
)
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QFont, QColor, QAction

from .style import BG_SECONDARY, BG_TERTIARY, BG_HOVER, ACCENT, ACCENT_DIM, TEXT, TEXT_DIM, BORDER, RED, YELLOW
from .chat_files_panel import ChatFilesPanel
from .voice_grid import VoiceGrid
from .control_bar import ControlBar
from .channel_sidebar import ChannelSidebar
from .desktop_viewer import DesktopViewer
from .i18n import tr


class ServerPage(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self._migrate_user_audio_scale()
        self.current_server = None
        self.current_channel_id = 0
        self.my_user_id = 0
        self.is_admin = False
        self._account_is_admin = False
        self._server_rights = 0
        self._can_broadcast = False
        self.user_type = 1
        self.selected_for_move = []
        self._move_connections = {}
        self.setAccessibleName(tr(self.main_window.settings_store, "Server Page"))
        self.setAccessibleDescription(tr(self.main_window.settings_store, "Main server view with channel sidebar, voice grid, and chat panel"))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Left: channel sidebar
        self.channel_sidebar = ChannelSidebar(self)
        layout.addWidget(self.channel_sidebar)

        # Middle column: header, screen share, participants and controls
        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(0)

        # Header
        self.header = QFrame()
        self.header.setFixedHeight(48)
        self.header.setStyleSheet(f"background: {BG_SECONDARY}; border-bottom: 1px solid {BORDER};")
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(16, 0, 16, 0)

        self.header_icon = QLabel("\u26A1")
        self.header_icon.setStyleSheet(f"color: {ACCENT}; font-size: 16px;")
        header_layout.addWidget(self.header_icon)

        self.header_title = QLabel("Server")
        self.header_title.setStyleSheet(f"font-weight: bold; font-size: 14px; color: {TEXT};")
        header_layout.addWidget(self.header_title)

        self.header_sub = QLabel("")
        self.header_sub.setStyleSheet(f"color: {TEXT_DIM}; font-size: 11px;")
        header_layout.addWidget(self.header_sub)

        self.admin_badge = QLabel(tr(self.main_window.settings_store, "Admin"))
        self.admin_badge.setAccessibleName("User Role Badge")
        self.admin_badge.setAccessibleDescription("Shows your current role: Admin or Default")
        self.admin_badge.setStyleSheet(f"""
            background: rgba(0, 212, 170, 0.13); color: {ACCENT};
            font-size: 10px; font-weight: bold; padding: 2px 8px; border-radius: 4px;
        """)
        self.admin_badge.setVisible(False)
        header_layout.addWidget(self.admin_badge)

        header_layout.addStretch()

        self.chat_toggle = QPushButton()
        self.chat_toggle.setAccessibleName(tr(self.main_window.settings_store, "Toggle Chat Panel"))
        self.chat_toggle.setAccessibleDescription(tr(self.main_window.settings_store, "Show or hide the chat and files panel"))
        self.chat_toggle.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 6px 12px;")
        self.chat_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chat_toggle.clicked.connect(self._toggle_chat_panel)
        header_layout.addWidget(self.chat_toggle)

        self.settings_btn = QPushButton()
        self.settings_btn.setAccessibleName(tr(self.main_window.settings_store, "Settings"))
        self.settings_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Open settings without leaving the current server"))
        self.settings_btn.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 6px 12px;")
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(lambda: self.main_window.navigate_settings("server"))
        header_layout.addWidget(self.settings_btn)

        # Admin-only Server Settings entry, sits right next to New Window
        self.manage_btn = QPushButton()
        self.manage_btn.setAccessibleName(tr(self.main_window.settings_store, "Server Settings"))
        self.manage_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Server Settings Description"))
        self.manage_btn.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 6px 12px;")
        self.manage_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.manage_btn.setVisible(False)
        self.manage_btn.clicked.connect(self._show_server_management)
        header_layout.addWidget(self.manage_btn)

        self.voice_effects_btn = QPushButton()
        self.voice_effects_btn.setText("Voice Effects")
        self.voice_effects_btn.setAccessibleName("Voice Effects")
        self.voice_effects_btn.setAccessibleDescription("Choose a voice effect for your microphone")
        self.voice_effects_btn.setStyleSheet(f"color: {ACCENT}; font-size: 12px; font-weight: bold; padding: 6px 12px;")
        self.voice_effects_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_effects_btn.clicked.connect(self._show_voice_effects)
        header_layout.addWidget(self.voice_effects_btn)

        self.new_window_btn = QPushButton()
        self.new_window_btn.setAccessibleName(tr(self.main_window.settings_store, "New Window"))
        self.new_window_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Open another ColliderTalk window"))
        self.new_window_btn.setStyleSheet(f"color: {TEXT_DIM}; font-size: 12px; padding: 6px 12px;")
        self.new_window_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_window_btn.clicked.connect(self._open_new_window)
        header_layout.addWidget(self.new_window_btn)

        self.leave_btn = QPushButton()
        self.leave_btn.setAccessibleName(tr(self.main_window.settings_store, "Leave Server"))
        self.leave_btn.setAccessibleDescription(tr(self.main_window.settings_store, "Disconnect from the current server and return to home"))
        self.leave_btn.setStyleSheet(f"background: {RED}; color: white; font-weight: bold; font-size: 12px; padding: 6px 16px; border-radius: 6px;")
        self.leave_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.leave_btn.clicked.connect(self._leave)
        header_layout.addWidget(self.leave_btn)

        middle_layout.addWidget(self.header)

        # Screen sharing stays above the participant tiles in the middle column.
        self.desktop_viewer = DesktopViewer(self)
        self.voice_grid = VoiceGrid(self)
        self.middle_splitter = QSplitter(Qt.Orientation.Vertical)
        self.middle_splitter.setHandleWidth(1)
        self.middle_splitter.setChildrenCollapsible(False)
        self.middle_splitter.addWidget(self.desktop_viewer)
        self.middle_splitter.addWidget(self.voice_grid)
        self.desktop_viewer.hide()
        self._selected_sharer = None
        self._sharer_names = {}
        self._own_sharing = False
        self._desktop_wait_key = None
        self._desktop_wait_until = 0.0
        self._desktop_no_session_since = 0.0
        self._own_preview_lock = threading.Lock()
        self._own_preview_pending = None
        self._own_preview_shown_seq = 0
        self._own_preview_seq = 0
        self._own_preview_stop = None
        self._own_preview_thread = None

        middle_layout.addWidget(self.middle_splitter, 1)

        # Control bar
        self.control_bar = ControlBar(self)
        middle_layout.addWidget(self.control_bar)

        self._desktop_timer = QTimer(self)
        self._desktop_timer.setInterval(100)
        self._desktop_timer.timeout.connect(self._poll_desktop_sessions)
        self._desktop_timer.start()

        self.chat_panel = ChatFilesPanel(self)
        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setHandleWidth(1)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(middle)
        self._splitter.addWidget(self.chat_panel)
        self._splitter.setStretchFactor(0, 1)
        self._splitter.setStretchFactor(1, 0)
        self._splitter.setSizes([800, 320])
        layout.addWidget(self._splitter, 1)
        self.voice_grid.refresh()

        self.server_management_page = None
        self._dm_windows = {}
        self._dm_parts = {}
        self._dm_session_history = {}
        self._unidentified_dms = set()
        self.refresh_translations()

    def close_conversation(self, uid):
        self._dm_parts.pop(uid, None)
        for key in list(self.chat_panel._pending_messages):
            if key[1] == uid:
                self.chat_panel._pending_messages.pop(key, None)
        win = self._dm_windows.pop(uid, None)
        if win:
            win.close()

    def end_independent_session(self):
        for uid in list(self._dm_windows):
            self.close_conversation(uid)
        self._dm_parts.clear()
        self._dm_session_history.clear()
        for window in list(self._unidentified_dms):
            window.close()
        self._unidentified_dms.clear()
        self.current_channel_id = self.my_user_id = self.user_type = 0
        self.users = []
        self.selected_for_move = []
        self._move_connections.clear()
        self._account_is_admin = False
        self._can_broadcast = False
        self._server_rights = 0
        self._set_admin_status(False)
        if self.server_management_page:
            self.server_management_page.close()
            self.server_management_page = None
        self.chat_panel._pending_messages.clear()
        self.chat_panel.reset_files()
        self.chat_panel.update_transfer("reset", {})
        self.voice_grid.refresh()
        self.channel_sidebar.refresh()
        self.control_bar.set_mic_state(False)

    def set_current_server(self, entry):
        if getattr(self.main_window, "independent", False):
            self.chat_panel.update_transfer("reset", {})
            if not self.main_window._reconnecting:
                panel = self.chat_panel
                panel._chat_history.clear()
                panel._global_entries.clear()
                for widget in (panel.chat_display, panel.global_display, panel.chat_input, panel.global_input):
                    widget.clear()
        self.current_server = entry
        self.header_title.setText(entry.name or entry.host)
        self.header_sub.setText(f"{entry.host}:{entry.tcp_port}")

    def on_login_success(self, user_id):
        self.my_user_id = user_id
        client = self.main_window.client
        # Determine admin status immediately from our own user record;
        # don't wait for a user-update event that may never arrive.
        try:
            me = client.get_user(int(user_id))
            if me:
                self._update_admin_status(me)
        except Exception:
            pass
        # The user record can arrive before the server fills in the user type.
        # Also check the logged-in account so admins always get Server Settings.
        self._detect_account_admin()
        if getattr(self.main_window, "independent", False):
            for user in client.server_users():
                self.apply_user_subscriptions(user)
        server_name = "Server"
        try:
            props = client.get_server_properties()
            if props:
                if props.get("szServerName"):
                    server_name = props["szServerName"]
                    self.header_title.setText(server_name)
                motd = props.get("szMOTD", "")
                self.chat_panel.on_system_message(
                    f"Server Name: {server_name}", bold=True
                )
                if motd:
                    self.chat_panel.on_system_message(
                        f"Message Of The Day: {motd}"
                    )
        except Exception:
            pass
        self.channel_sidebar.refresh()
        self.voice_grid.refresh()
        self.chat_panel.reset_files()
        self.chat_panel.set_current_channel(self.current_channel_id)

    def on_channel_update(self):
        self.channel_sidebar.refresh()

    def on_my_channel_joined(self, channel_id):
        self.current_channel_id = int(channel_id or 0)
        # Safety net: re-check admin status in case the login-time lookup
        # raced ahead of the server's user data.
        try:
            me = self.main_window.client.get_user(int(self.my_user_id))
            if me:
                self._update_admin_status(me)
        except Exception:
            pass
        self.chat_panel.set_current_channel(self.current_channel_id)
        self.channel_sidebar._show_channel_join(self.current_channel_id)
        self.channel_sidebar.refresh()
        self.voice_grid.refresh()

    def on_user_update(self, user):
        self.voice_grid.refresh()
        self.channel_sidebar.refresh()
        self._update_admin_status(user)

    def on_user_joined(self, user):
        name = user.get("nickname") or user.get("username", "Unknown")
        self._sys(f"{name} has logged in.")
        self.channel_sidebar.refresh()

    def on_user_channel_join(self, user):
        name = user.get("nickname") or user.get("username", "Unknown")
        ch_name = user.get("channel_name", "")
        if not ch_name:
            ch_id = user.get("channel_id", 0)
            if ch_id:
                try:
                    chans = self.main_window.client.channels()
                    for c in chans:
                        if c.get("channel_id") == ch_id:
                            ch_name = c.get("name", "")
                            break
                except Exception:
                    pass
        self._sys(f"{name} Joined Channel {ch_name}")
        self.voice_grid.refresh()
        self.channel_sidebar.refresh()

    def _sys(self, text, bold=False):
        self.chat_panel.on_system_message(text, bold=bold)

    def on_user_left(self, user):
        uid = user.get("user_id", 0) if isinstance(user, dict) else getattr(user, "nUserID", 0)
        name = ""
        if isinstance(user, dict):
            name = user.get("nickname") or user.get("username", "")
        self._sys(f"{name} has left the channel.")
        client = self.main_window.client
        if client and uid and hasattr(client, "drop_desktop_session"):
            client.drop_desktop_session(uid)
            self._selected_sharer = None if self._selected_sharer == uid else self._selected_sharer
        if uid in self.selected_for_move:
            self.selected_for_move.remove(uid)
            self._move_connections.pop(uid, None)
        self.voice_grid.remove_user(uid)
        self.channel_sidebar.refresh()

    # ---- Desktop share viewing ----

    def selected_desktop_sharer(self):
        return self._selected_sharer

    def select_desktop_sharer(self, user_id):
        self._selected_sharer = int(user_id)

    def on_desktop_frame_notify(self, user_id=0):
        self._poll_desktop_sessions()

    def on_own_share_changed(self, started):
        self._own_sharing = bool(started)
        if not started:
            self._stop_own_preview()
            if self._selected_sharer == -1:
                self._selected_sharer = None
            self.desktop_viewer.canvas.set_placeholder(
                tr(self.main_window.settings_store, "Waiting For The Screen To Share..."))
        self._poll_desktop_sessions()

    def _start_own_preview(self):
        if (self._own_preview_thread is not None
                and self._own_preview_thread.is_alive()):
            return
        stop = threading.Event()
        self._own_preview_stop = stop

        def _loop():
            import ctypes
            import ctypes.wintypes as wt
            from PySide6.QtGui import QImage
            try:
                class _BMIH(ctypes.Structure):
                    _fields_ = [
                        ("biSize", wt.DWORD), ("biWidth", wt.LONG),
                        ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                        ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                        ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                        ("biClrImportant", wt.DWORD),
                    ]

                user32 = ctypes.WinDLL("user32", use_last_error=True)
                gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
                user32.GetDC.restype = ctypes.c_void_p
                user32.GetDC.argtypes = [ctypes.c_void_p]
                user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
                gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
                gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
                gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p,
                                                        ctypes.c_int, ctypes.c_int]
                gdi32.SelectObject.restype = ctypes.c_void_p
                gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                gdi32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_void_p,
                                         ctypes.c_int, ctypes.c_int, wt.DWORD]
                gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                            wt.UINT, wt.UINT, ctypes.c_void_p,
                                            ctypes.c_void_p, wt.UINT]
                gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
                gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
                width = int(user32.GetSystemMetrics(0))
                height = int(user32.GetSystemMetrics(1))
                if width <= 0 or height <= 0:
                    return
                hdc = user32.GetDC(None)
                memdc = gdi32.CreateCompatibleDC(hdc)
                bmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
                old = gdi32.SelectObject(memdc, bmp)
                bih = _BMIH()
                bih.biSize = ctypes.sizeof(_BMIH)
                bih.biWidth = width
                bih.biHeight = -height
                bih.biPlanes = 1
                bih.biBitCount = 32
                bih.biCompression = 0
                raw = bytearray(width * height * 4)
                ptr = (ctypes.c_char * len(raw)).from_buffer(raw)
                target_w = min(width, 800)
                target_h = max(1, int(round(height * target_w / max(1, width))))
                period = 0.06  # start the next frame as soon as possible
                try:
                    while not stop.is_set():
                        started = time.perf_counter()
                        ok = gdi32.BitBlt(memdc, 0, 0, width, height, hdc,
                                          0, 0, 0x00CC0020)
                        rows = gdi32.GetDIBits(memdc, bmp, 0, height, ptr,
                                               ctypes.byref(bih), 0) if ok else 0
                        if ok and int(rows) >= height:
                            image = QImage(memoryview(raw), width, height,
                                           width * 4,
                                           QImage.Format.Format_RGB32)
                            if not image.isNull():
                                scaled = image.scaled(
                                    target_w, target_h,
                                    Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
                                if not scaled.isNull():
                                    with self._own_preview_lock:
                                        self._own_preview_seq += 1
                                        self._own_preview_pending = (
                                            self._own_preview_seq, scaled)
                        wait = period - (time.perf_counter() - started)
                        if wait > 0:
                            stop.wait(wait)
                finally:
                    gdi32.SelectObject(memdc, old)
                    gdi32.DeleteObject(bmp)
                    gdi32.DeleteDC(memdc)
                    user32.ReleaseDC(None, hdc)
            except Exception:
                return

        thread = threading.Thread(target=_loop, daemon=True,
                                  name="OwnScreenPreview")
        self._own_preview_thread = thread
        thread.start()

    def _stop_own_preview(self):
        stop = self._own_preview_stop
        self._own_preview_stop = None
        self._own_preview_thread = None
        if stop is not None:
            stop.set()
        with self._own_preview_lock:
            self._own_preview_pending = None

    def _take_own_preview_image(self):
        with self._own_preview_lock:
            pending = self._own_preview_pending
            if pending is None or pending[0] == self._own_preview_shown_seq:
                return None
            self._own_preview_pending = None
        seq, image = pending
        self._own_preview_shown_seq = seq
        return image

    def _poll_desktop_sessions(self):
        client = self.main_window.client
        if not client or not hasattr(client, "desktop_sessions"):
            return
        try:
            self._own_sharing = bool(client.is_desktop_sharing())
        except Exception:
            pass
        try:
            client.prune_desktop_sessions()
            sessions = dict(client.desktop_sessions())
            stale_own = [uid for uid in sessions
                         if uid == getattr(client, "my_user_id", 0) and not self._own_sharing]
            for uid in stale_own:
                client.drop_desktop_session(uid)
                sessions.pop(uid, None)
        except Exception:
            sessions = {}
        if self._own_sharing:
            sessions[-1] = {"width": 0, "height": 0, "seq": 0, "age": 0}
        else:
            sessions.pop(-1, None)
        self._sync_desktop_viewer(sessions)

    def _sync_desktop_viewer(self, sessions):
        names = {}
        for uid in sessions:
            if uid == -1:
                names[uid] = tr(self.main_window.settings_store, "You")
                continue
            name = f"User {uid}"
            try:
                info = self.main_window.client.user(uid)
                if info:
                    name = info.get("nickname") or info.get("username") or name
            except Exception:
                pass
            names[uid] = name

        had_sessions = bool(self.desktop_viewer.isVisible())
        has_sessions = bool(sessions)

        if self._sharer_names != names or sorted(self._sharer_names) != sorted(names):
            self.desktop_viewer.update_session_list(names)
            self._sharer_names = dict(names)

        if has_sessions and (self._selected_sharer is None or self._selected_sharer not in sessions):
            real = [uid for uid in sessions if uid != -1]
            self._selected_sharer = min(real) if real else -1

        if has_sessions and getattr(self.main_window, "independent", False) and self.main_window.client:
            self.desktop_viewer.sync_controls(self.main_window.client, self._selected_sharer)

        if has_sessions and not had_sessions:
            self.desktop_viewer.setVisible(True)
            self._balance_middle()
            from .accessibility import announce
            if self._selected_sharer == -1:
                announce(tr(self.main_window.settings_store, "You are sharing your screen"))
            else:
                first_name = names.get(self._selected_sharer, "someone")
                from .accessibility import speak_event
                speak_event(tr(self.main_window.settings_store, "{name} is sharing their screen", name=first_name))
        elif not has_sessions and had_sessions:
            self._selected_sharer = None

        if self.desktop_viewer.isVisible() != has_sessions:
            self.desktop_viewer.setVisible(has_sessions)
            self._balance_middle()

        if not has_sessions:
            now = time.time()
            if not self._desktop_no_session_since:
                self._desktop_no_session_since = now
            # Keep the wait key for a short gap so a brief drop does not
            # replay the 3 second waiting screen.
            if now - self._desktop_no_session_since > 2.0:
                self._desktop_wait_key = None
                self._desktop_wait_until = 0.0
        else:
            self._desktop_no_session_since = 0.0

        if has_sessions and self._selected_sharer is not None:
            if self._selected_sharer == -1:
                self._desktop_wait_until = 0.0
                self._desktop_no_session_since = 0.0
                # The screenshot runs in a worker thread, and only a few
                # frames per second are drawn.  The old main-thread grab
                # every 100 ms starved the desktop audio capture thread and
                # made the shared sound cut out.
                if getattr(self.main_window, "independent", False):
                    image = self.main_window.client.media.desktop.preview
                else:
                    self._start_own_preview()
                    image = self._take_own_preview_image()
                if image is not None:
                    self._desktop_wait_key = -1
                    self.desktop_viewer.canvas.set_image(image)
                elif self._desktop_wait_key != -1:
                    self._desktop_wait_key = -1
                    self.desktop_viewer.canvas.set_placeholder(
                        tr(self.main_window.settings_store,
                           "You are sharing your screen"))
            else:
                self._stop_own_preview()
                # One waiting screen per share, even if the desktop session
                # number changes while the same user keeps sharing.
                wait_key = self._selected_sharer
                now = time.time()
                if wait_key != self._desktop_wait_key:
                    self._desktop_wait_key = wait_key
                    self._desktop_wait_until = now + 3.0
                    self.desktop_viewer.canvas.set_placeholder(
                        tr(self.main_window.settings_store, "Waiting For The Screen To Share..."))
                if now < self._desktop_wait_until:
                    return
                frame = None
                try:
                    frame = self.main_window.client.take_desktop_frame(self._selected_sharer)
                except Exception:
                    frame = None
                self.desktop_viewer.update_frame(frame)

    def reset_desktop_view(self):
        client = self.main_window.client
        if client:
            try:
                for uid in list(client.desktop_sessions()):
                    client.drop_desktop_session(uid)
            except Exception:
                pass
        self._own_sharing = False
        self._stop_own_preview()
        self._selected_sharer = None
        self._sharer_names = {}
        self._desktop_wait_key = None
        self._desktop_wait_until = 0.0
        self._desktop_no_session_since = 0.0
        self.desktop_viewer.reset()
        self.desktop_viewer.hide()
        self.voice_grid.clear()
        self._balance_middle()

    def on_user_talking(self, user):
        # The channel tree updates in place, so this never moves the
        # screen reader's position or re-announces anything.
        self.channel_sidebar.refresh()
        self.voice_grid.refresh_talking()

    def on_text_message(self, msg):
        msg_type = msg.get("msg_type", 0)
        # Final guard: internal avatar-sync chunks are never chat content.
        prefix = getattr(self.main_window.client, "PFP_PREFIX", "CTPFP|")
        if str(msg.get("message", "") or "").lstrip().startswith(prefix):
            return
        if msg_type == 1:
            self._on_dm(msg)
        else:
            self.chat_panel.on_message(msg)

    def _on_dm(self, msg):
        from_user_id = msg.get("from_user_id", 0)
        from_name = msg.get("from_username", "Unknown")
        message = msg.get("message", "")
        if from_user_id == self.my_user_id:
            return
        independent = getattr(self.main_window, "independent", False)
        if independent:
            if not from_user_id or msg.get("to_user_id") not in (0, None, self.my_user_id):
                return
            user = self.main_window.client.get_user(from_user_id) or {}
            if msg.get("from_connection_id") and msg["from_connection_id"] != user.get("connection_id"):
                return
            if not user.get("connection_id"):
                from .accessibility import speak_event
                from .dm_window import DMWindow
                label = f"{from_name or 'Unknown'} (client {from_user_id}, identity unavailable)"
                win = DMWindow(self, from_user_id, label, unavailable=True)
                self._unidentified_dms.add(win)
                win.destroyed.connect(lambda *_: self._unidentified_dms.discard(win))
                win.receive_message(from_user_id, label, message)
                win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
                win.show()
                speak_event(f"Private message from {label}: {message}")
                return
            parts = self._dm_parts.pop(from_user_id, "")
            if parts is None or len(parts) + len(message) > 65536:
                if msg.get("more"):
                    self._dm_parts[from_user_id] = None
                return
            message = parts + message
            if msg.get("more"):
                self._dm_parts[from_user_id] = message
                return
            from_name = user.get("nickname") or from_name or str(from_user_id)
            existing = self._dm_windows.get(from_user_id)
            if existing and existing.connection_id != user.get("connection_id"):
                self.close_conversation(from_user_id)
        from .accessibility import speak_event
        speak_event(tr(self.main_window.settings_store, "Private message from {name}: {message}",
                       name=from_name, message=message))
        win = self._dm_windows.get(from_user_id)
        if win:
            win.receive_message(from_user_id, from_name, message)
            if not independent:
                win.raise_()
                win.activateWindow()
        else:
            self.open_dm(from_user_id, from_name, background=independent)
            win = self._dm_windows.get(from_user_id)
            if win:
                win.receive_message(from_user_id, from_name, message)

    def open_dm(self, user_id, username=None, background=False):
        win = self._dm_windows.get(user_id)
        if win and getattr(self.main_window, "independent", False):
            user = self.main_window.client.get_user(user_id) or {}
            if win.connection_id != user.get("connection_id") or win._session is not self.main_window.client:
                self.close_conversation(user_id)
                win = None
        if win:
            if background:
                return
            win.show()
            win.raise_()
            win.activateWindow()
            try:
                win.msg_input.setFocus()
            except Exception:
                pass
            return
        if not username:
            try:
                u = self.main_window.client.user(user_id)
                username = u.get("nickname") or u.get("username", str(user_id)) if u else str(user_id)
            except Exception:
                username = str(user_id)
        from .dm_window import DMWindow
        win = DMWindow(self, user_id, username)
        def forget(*args):
            if self._dm_windows.get(user_id) is win:
                self._dm_windows.pop(user_id, None)
        win.destroyed.connect(forget)
        self._dm_windows[user_id] = win
        if background:
            previous = QApplication.activeWindow()
            win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            win.show()
            if previous is not None:
                previous.activateWindow()
            return
        win.show()
        win.raise_()
        win.activateWindow()
        try:
            win.msg_input.setFocus()
        except Exception:
            pass

    # ---- Select for Move (TeamTalk-style user moving) ----

    def moderation_actions(self, channel_id=0):
        """Enable only actions covered by the account or this room's operator role."""
        client = self.main_window.client
        if not client:
            return set()
        account = client.my_account_info()
        if account.get("user_type") == 2:
            return {"create", "modify", "move", "kick", "ban", "operator", "room_kick", "room_ban"}
        rights = account.get("user_rights", 0)
        actions = {name for name, mask in (("create", 4 | 8), ("modify", 8),
                   ("operator", 256), ("move", 128), ("kick", 32), ("ban", 64)) if rights & mask}
        if "kick" in actions:
            actions.add("room_kick")
        if "ban" in actions:
            actions.add("room_ban")
        if channel_id and client.is_channel_operator(channel_id):
            actions.update(("modify", "room_kick", "room_ban"))
        return actions

    def toggle_select_for_move(self, user):
        uid = int(user.get("user_id", 0) or 0)
        if getattr(self.main_window, "independent", False):
            from backend.participant import same_participant
            if not same_participant(user, self.main_window.client.get_user(uid)):
                return False
        if uid in self.selected_for_move:
            self.selected_for_move.remove(uid)
            self._move_connections.pop(uid, None)
            return False
        if uid:
            self.selected_for_move.append(uid)
            self._move_connections[uid] = user.get("connection_id")
        return True

    def is_selected_for_move(self, uid):
        return int(uid or 0) in self.selected_for_move

    def prune_selected_for_move(self, valid_ids):
        valid = set(valid_ids or [])
        self.selected_for_move = [u for u in self.selected_for_move if u in valid]
        self._move_connections = {uid: token for uid, token in self._move_connections.items() if uid in valid}

    def move_selected_users_to(self, channel_id):
        client = self.main_window.client
        count = 0
        if client:
            for uid in list(self.selected_for_move):
                try:
                    if getattr(self.main_window, "independent", False):
                        current = client.get_user(uid)
                        if not current or current.get("connection_id") != self._move_connections.get(uid):
                            continue
                    if client.move_user(uid, channel_id) is not False:
                        count += 1
                except Exception:
                    pass
        self.selected_for_move = []
        self._move_connections.clear()
        return count

    # ---- Per-user audio preferences (shared by voice grid and user tiles) ----

    def _server_audio_key(self):
        entry = self.current_server
        if not entry:
            return "global"
        return f"{entry.host}:{entry.tcp_port}"

    def user_audio_key(self, user):
        username = (user.get("username") or user.get("nickname") or str(user.get("user_id", 0))).strip().lower()
        return f"{self._server_audio_key()}::{username}"

    def user_audio_pref(self, user):
        prefs = dict(self.main_window.settings_store.get("user_audio", {}) or {})
        return dict(prefs.get(self.user_audio_key(user), {}))

    def _migrate_user_audio_scale(self):
        """v2: halve legacy volumes (old scale had 100 = no gain, TT uses 50).

        v3: volumes are no longer persisted across sessions at all (official
        TeamTalk behaviour) - strip any remembered volume/stereo fields so
        stale junk can never resurface.
        """
        store = self.main_window.settings_store
        if not bool(store.get("user_audio_scale_v2", False)):
            prefs = dict(store.get("user_audio", {}) or {})
            for key, entry in list(prefs.items()):
                entry = dict(entry or {})
                changed = False
                for field in ("volume", "volume_media"):
                    if field in entry:
                        try:
                            entry[field] = max(0, min(100, int(float(entry[field]) / 2 + 0.5)))
                        except Exception:
                            entry[field] = 50
                        changed = True
                if changed:
                    prefs[key] = entry
            store.set("user_audio", prefs)
            store.set("user_audio_scale_v2", True)
        if not bool(store.get("user_audio_v3_strip_volumes", False)):
            prefs = dict(store.get("user_audio", {}) or {})
            for key, entry in list(prefs.items()):
                entry = dict(entry or {})
                for field in ("volume", "volume_media",
                              "muted_stereo_voice_left", "muted_stereo_voice_right",
                              "muted_stereo_media_left", "muted_stereo_media_right"):
                    entry.pop(field, None)
                if entry:
                    prefs[key] = entry
                else:
                    prefs.pop(key, None)
            store.set("user_audio", prefs)
            store.set("user_audio_v3_strip_volumes", True)

    def save_user_audio_pref(self, user, **changes):
        store = self.main_window.settings_store
        prefs = dict(store.get("user_audio", {}) or {})
        key = self.user_audio_key(user)
        current = dict(prefs.get(key, {}))
        current.update(changes)
        prefs[key] = current
        store.set("user_audio", prefs)

    def clear_user_audio_pref(self, user):
        store = self.main_window.settings_store
        prefs = dict(store.get("user_audio", {}) or {})
        prefs.pop(self.user_audio_key(user), None)
        store.set("user_audio", prefs)

    # ---- Per-user subscriptions (right-click > Subscriptions) ----
    #
    # A subscription mask says which messages/streams are RECEIVED from a
    # user. The SDK subscribes to everything by default, so only the
    # disabled bits need to be applied (via TT_DoUnsubscribe).

    def user_subscriptions(self, user, requested=False):
        """Enabled subscription bits for a user; defaults to everything."""
        from teamtalk_values import SUBSCRIBE_ALL
        if getattr(self.main_window, "independent", False):
            client = self.main_window.client
            return client.subscription_mask(int(user.get("user_id", 0)), requested=requested) if client else 0
        store = self.main_window.settings_store
        subs = dict(store.get("user_subscriptions", {}) or {})
        key = self.user_audio_key(user)
        if key not in subs:
            return SUBSCRIBE_ALL
        try:
            mask = int(subs[key])
        except (TypeError, ValueError):
            return SUBSCRIBE_ALL
        return mask & SUBSCRIBE_ALL

    def set_user_subscriptions(self, user, mask):
        from teamtalk_values import SUBSCRIBE_ALL
        store = self.main_window.settings_store
        subs = dict(store.get("user_subscriptions", {}) or {})
        key = self.user_audio_key(user)
        mask = int(mask) & SUBSCRIBE_ALL
        if mask == SUBSCRIBE_ALL:
            subs.pop(key, None)
        else:
            subs[key] = mask
        store.set("user_subscriptions", subs)

    def toggle_user_subscription(self, user, bit, enabled=None):
        """Toggle one subscription bit, apply it live, return the new mask."""
        uid = int(user.get("user_id", 0) or 0)
        mask = self.user_subscriptions(user, requested=True)
        enabled = not bool(bit & mask) if enabled is None else bool(enabled)
        mask = mask | bit if enabled else mask & ~bit
        client = self.main_window.client
        if getattr(self.main_window, "independent", False):
            if not client or not uid:
                return None
            command = client.subscribe_user if enabled else client.unsubscribe_user
            return mask if command(uid, bit) else None
        self.set_user_subscriptions(user, mask)
        if client and uid:
            if bit & mask:
                client.subscribe_user(uid, bit)
            else:
                client.unsubscribe_user(uid, bit)
        return mask

    def accepts_message(self, msg):
        # A message may already be queued while unsubscribe is in flight.
        from teamtalk_values import SUBSCRIBE_USER_MSG, SUBSCRIBE_CHANNEL_MSG, SUBSCRIBE_BROADCAST_MSG
        uid = msg.get("from_user_id")
        if uid == self.my_user_id:
            return True
        user = self.main_window.client.get_user(uid)
        bit = {1: SUBSCRIBE_USER_MSG, 2: SUBSCRIBE_CHANNEL_MSG, 3: SUBSCRIBE_BROADCAST_MSG}.get(msg.get("msg_type"))
        if user and bit and not (self.user_subscriptions(user) & bit):
            if bit == SUBSCRIBE_USER_MSG:
                self._dm_parts.pop(uid, None)
            else:
                self.chat_panel._pending_messages.pop((msg["msg_type"], uid, self.chat_panel._history_key(), msg.get("from_connection_id")), None)
            return False
        return True

    def apply_user_subscriptions(self, user):
        """Apply stored subscriptions when a user logs in."""
        # Account names are ambiguous when several clients share one login.
        # The independent client uses the server's per-user subscription state.
        if getattr(self.main_window, "independent", False):
            return
        uid = int(user.get("user_id", 0) or 0)
        if not uid or uid == self.my_user_id:
            return
        from teamtalk_values import SUBSCRIBE_ALL
        mask = self.user_subscriptions(user)
        disabled = SUBSCRIBE_ALL & ~mask
        client = self.main_window.client
        if not disabled:
            return
        if client:
            client.unsubscribe_user(uid, disabled)

    def on_file_new(self, file_info):
        name = file_info.get("name", "")
        if name:
            self.chat_panel.append_log(
                tr(self.main_window.settings_store, "File added to channel: {name}", name=name), "file"
            )
        self.chat_panel.on_file_new(file_info)

    def on_file_remove(self, file_info):
        name = file_info.get("name", "")
        if name:
            self.chat_panel.append_log(
                tr(self.main_window.settings_store, "File removed from channel: {name}", name=name), "file"
            )
        self.chat_panel.on_file_remove(file_info)

    def on_stream_media_file(self, media_info):
        self.chat_panel.on_stream_media_file(media_info)

    def on_server_stats(self, stats):
        pass

    def refresh_server_management(self):
        if self.server_management_page is not None and self.server_management_page.isVisible():
            self.server_management_page.refresh()

    def refresh_server_management_stats(self, stats):
        if self.server_management_page is not None:
            self.server_management_page.update_stats(stats)

    def _update_admin_status(self, user):
        uid = user.get("user_id", 0) if isinstance(user, dict) else 0
        if uid != self.my_user_id:
            return
        utype = user.get("user_type", 1) if isinstance(user, dict) else 1
        self.user_type = utype
        # TeamTalk SDK: USERTYPE_DEFAULT = 1, USERTYPE_ADMIN = 2
        self._set_admin_status(int(utype) >= 2 or self._account_is_admin)

    def _detect_account_admin(self):
        client = self.main_window.client
        if not client:
            return
        try:
            info = client.my_account_info()
        except Exception:
            info = None
        if info and getattr(self.main_window, "independent", False):
            self._server_rights = info.get("user_rights", 0) & (0x800 | 0x40)
            self.manage_btn.setVisible(self.is_admin or bool(self._server_rights))
            self._can_broadcast = bool(info.get("user_rights", 0) & 0x10)
            self.chat_panel.set_global_send_enabled(self.is_admin or self._can_broadcast)
        if info and int(info.get("user_type", 0) or 0) >= 2:
            self._account_is_admin = True
            self.user_type = max(int(self.user_type or 0), 2)
            self._set_admin_status(True)

    def _set_admin_status(self, is_admin):
        self.is_admin = bool(is_admin)
        self.admin_badge.setVisible(self.is_admin)
        if self.is_admin:
            self.admin_badge.setText(tr(self.main_window.settings_store, "Admin"))
        self.manage_btn.setVisible(self.is_admin or bool(getattr(self, '_server_rights', 0)))
        try:
            self.chat_panel.set_global_send_enabled(self.is_admin or self._can_broadcast)
        except Exception:
            pass

    def _leave(self):
        self.selected_for_move = []
        if self.main_window.client:
            self.main_window.client.leave_channel()
        self.main_window.navigate_home()

    def _show_server_management(self):
        if getattr(self.main_window, "independent", False) and not (self.is_admin or self._server_rights):
            return
        if self.server_management_page is None:
            from .server_management import ServerSettingsDialog
            self.server_management_page = ServerSettingsDialog(self)
        self.server_management_page.refresh()
        self.server_management_page.show()

    def _show_voice_effects(self):
        self.main_window.show_voice_effects_dialog()

    def _balance_middle(self):
        total = max(self.middle_splitter.height(), 400)
        share = int(total * 0.65) if self.desktop_viewer.isVisibleTo(self) else 0
        self.middle_splitter.setSizes([share, total - share])

    def focus_chat_history(self):
        if not self.chat_panel.isVisibleTo(self):
            self.chat_panel.show()
        self.chat_panel._switch_tab("Chat")
        self.chat_panel.chat_display.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _toggle_chat_panel(self):
        s = self.main_window.settings_store
        if self.chat_panel.isVisibleTo(self):
            # Don't leave keyboard focus inside a hidden panel.
            focus = QApplication.focusWidget()
            had_focus = focus is not None and self.chat_panel.isAncestorOf(focus)
            self.chat_panel.hide()
            if had_focus:
                self.channel_sidebar.tree.setFocus(Qt.FocusReason.OtherFocusReason)
            self.main_window._announce(tr(s, "Chat panel hidden"))
        else:
            self.chat_panel.show()
            self.main_window._announce(tr(s, "Chat panel shown"))

    def _open_new_window(self):
        if not self.main_window.launch_new_instance():
            QMessageBox.warning(self, "New Window", "Could not open another ColliderTalk window.")

    def refresh_translations(self):
        s = self.main_window.settings_store
        self.setAccessibleName(tr(s, "Server Page"))
        self.setAccessibleDescription(tr(s, "Main server view with channel sidebar, voice grid, and chat panel"))
        if not self.admin_badge.isVisible() or self.user_type >= 2:
            self.admin_badge.setText(tr(s, "Admin"))
        self.manage_btn.setText(tr(s, "Server Settings"))
        self.manage_btn.setAccessibleName(tr(s, "Server Settings"))
        self.manage_btn.setAccessibleDescription(tr(s, "Server Settings Description"))
        self.voice_effects_btn.setText(tr(s, "Voice Effects"))
        self.voice_effects_btn.setAccessibleName(tr(s, "Voice Effects"))
        self.voice_effects_btn.setAccessibleDescription(tr(s, "Choose a voice effect for your microphone"))
        self.chat_toggle.setText(tr(s, "Chat"))
        self.settings_btn.setText(tr(s, "Settings"))
        self.new_window_btn.setText(tr(s, "New Window"))
        self.leave_btn.setText(tr(s, "Leave"))
        self.voice_grid.refresh_translations()
