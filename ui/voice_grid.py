"""Voice grid — Google Meet-style user tiles."""

import os
import time

from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QGroupBox, QLabel, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter

from backend.teamtalk_values import STATUS_LABELS, STATUSMODE_AWAY, STATUSMODE_BUSY
from .camera_panel import VideoView
from .style import DARK_BG, BG_SECONDARY, BG_TERTIARY, ACCENT, RED, TEXT, TEXT_DIM, BORDER, YELLOW, FOCUS_BLUE, FOCUS_BLUE_GLOW
from .user_actions import UserActions
from .i18n import tr


class MarqueeLabel(QWidget):
    """Small ticker for a user's status message on a camera tile."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = str(text or "")
        self._offset = 0.0
        self._gap = 44.0
        self._speed = 1.4
        self._font = self.font()
        self._font.setPointSize(10)
        self._font.setItalic(True)
        self.setFont(self._font)
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAccessibleName(self._text)
        self.setAccessibleDescription(
            f"Status message: {self._text}" if self._text else "")
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._advance)
        self._sync_timer()

    def _text_width(self):
        return QFontMetrics(self._font).horizontalAdvance(self._text)

    def _sync_timer(self):
        needs_scroll = bool(self._text) and self._text_width() > max(1, self.width() - 12)
        if needs_scroll:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._offset = 0.0
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_timer()

    def _advance(self):
        total = self._text_width() + self._gap
        if total <= 0:
            return
        self._offset += self._speed
        if self._offset >= total:
            self._offset = 0.0
        self.update()

    def paintEvent(self, event):
        if not self._text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 150))
        p.drawRoundedRect(self.rect(), 7, 7)
        p.setClipRect(self.rect().adjusted(6, 0, -6, 0))
        p.setFont(self._font)
        p.setPen(QColor("#f1f3f4"))
        fm = QFontMetrics(self._font)
        tw = fm.horizontalAdvance(self._text)
        y = (self.height() + fm.ascent() - fm.descent()) / 2.0
        inner_w = max(1, self.width() - 12)
        if tw <= inner_w:
            p.drawText(self.rect().adjusted(6, 0, -6, 0),
                       Qt.AlignmentFlag.AlignCenter, self._text)
        else:
            x = 6.0 - self._offset
            while x < self.width():
                p.drawText(QPointF(x, y), self._text)
                x += tw + self._gap
        p.end()


class UserTile(QFrame):
    def __init__(self, user, is_me=False, settings_store=None, server_page=None, parent=None):
        super().__init__(parent)
        self.user = user
        self.is_me = is_me
        self.server_page = server_page
        self.grid = None
        self.pos_label = None
        self._selected_for_move = False
        self._camera_on = bool(user.get("is_camera_on", False))
        self.marquee = None
        self.video_view = None

        self.setMinimumSize(160, 140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Keyboard accessible: reachable with Tab, opens its menu with
        # Enter / Space / the Menu key (Shift+F10), just like TeamTalk 5.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if not is_me and server_page is not None:
            try:
                self._selected_for_move = bool(
                    server_page.is_selected_for_move(user.get("user_id", 0)))
            except Exception:
                self._selected_for_move = False

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self._apply_frame_style()

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(8)

        if is_me and settings_store:
            name = settings_store.get("display_name", "User")
            profile_path = settings_store.get("profile_path")
        else:
            name = user.get("nickname", "") or user.get("username", "") or "User"
            profile_path = None
            try:
                from backend import profile as profile_mod
                profile_path = profile_mod.avatar_path_for_user(user, bool(server_page and getattr(server_page.main_window, "independent", False)))
            except Exception:
                try:
                    import profile as profile_mod
                    profile_path = profile_mod.avatar_path_for_user(user, bool(server_page and getattr(server_page.main_window, "independent", False)))
                except Exception:
                    profile_path = None

        name_text = name
        if is_me:
            name_text += " (you)"
        status_msg = user.get("status_message", "")

        if self._camera_on:
            # Meet-style camera tile: scrolling status message at the top,
            # camera placeholder in the middle, and the name at the bottom.
            layout.setContentsMargins(10, 8, 10, 10)
            layout.setSpacing(4)
            layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            self.marquee = MarqueeLabel(status_msg, self)
            self.marquee.setToolTip(status_msg)
            if status_msg:
                layout.addWidget(self.marquee)
            else:
                layout.addSpacing(22)
            layout.addSpacing(2)
            self.video_view = VideoView(self, mirror=is_me)
            layout.addWidget(self.video_view, 1)
            layout.addSpacing(2)
            name_lbl = QLabel(name_text)
            name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            name_color = ACCENT if is_me else TEXT
            name_lbl.setStyleSheet(
                f"color: {name_color}; font-size: 13px; font-weight: 600; background: transparent;")
            layout.addWidget(name_lbl, alignment=Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter)
            self.update_accessible_name()
            return

        initial = name[0].upper() if name else "?"

        self.avatar = QLabel()
        self.avatar.setFixedSize(80, 80)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)

        if profile_path and os.path.exists(profile_path):
            from PySide6.QtGui import QPixmap, QPainter, QPainterPath
            size = 74
            source = QPixmap(profile_path).scaled(
                size, size, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            target = QPixmap(size, size)
            target.fill(Qt.GlobalColor.transparent)
            painter = QPainter(target)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addEllipse(0, 0, size, size)
            painter.setClipPath(clip)
            painter.drawPixmap(0, 0, source)
            painter.end()
            self.avatar.setPixmap(target)
        else:
            self.avatar.setText(initial)

        layout.addWidget(self.avatar, alignment=Qt.AlignmentFlag.AlignCenter)

        name_lbl = QLabel(name_text)
        name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name_color = ACCENT if is_me else TEXT
        name_lbl.setStyleSheet(f"color: {name_color}; font-size: 13px; font-weight: 500;")
        layout.addWidget(name_lbl)

        self.status_label = QLabel()
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status_label)

        if status_msg:
            msg_lbl = QLabel(status_msg)
            msg_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            msg_lbl.setWordWrap(True)
            msg_lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 10px; font-style: italic;")
            layout.addWidget(msg_lbl)

        status_mode = user.get("status_mode", 0)
        mode_text = STATUS_LABELS.get(status_mode & 0xFFFC, "")
        if not mode_text:
            if status_mode & STATUSMODE_AWAY:
                mode_text = "Away"
            elif status_mode & STATUSMODE_BUSY:
                mode_text = "Busy"
        if mode_text:
            mode_lbl = QLabel(mode_text)
            mode_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mode_lbl.setStyleSheet(f"color: {YELLOW}; font-size: 10px; font-weight: bold;")
            layout.addWidget(mode_lbl)

        self.mute_icon = QLabel("\U0001F507")
        self.mute_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mute_icon.setStyleSheet("font-size: 14px; background: transparent;")
        layout.addWidget(self.mute_icon)
        self.update_activity(user)

    def update_activity(self, user):
        selected = self.server_page.is_selected_for_move(user["user_id"])
        if (self.user == user and self._selected_for_move == selected
                and (self._camera_on or self.status_label.text())):
            return
        self.user = user
        self._selected_for_move = selected
        self._apply_frame_style()
        self.update_accessible_name()
        if self._camera_on:
            return
        is_talking = user.get("is_talking", False)
        is_muted = user.get("is_muted", False)
        self.mute_icon.setVisible(is_muted)
        status = "Speaking" if is_talking else ("Muted" if is_muted else "Online")
        self.status_label.setText(status)
        self.status_label.setStyleSheet(f"color: {ACCENT if is_talking else RED if is_muted else TEXT_DIM}; font-size: 11px;")
        border_color = BORDER
        bg = BG_SECONDARY
        text_color = TEXT_DIM
        if is_talking:
            border_color = ACCENT
            bg = "rgba(0, 212, 170, 0.13)"
            text_color = ACCENT
        elif is_muted:
            border_color = RED
            bg = "rgba(234, 67, 53, 0.13)"
            text_color = RED

        self.avatar.setStyleSheet(f"""
            QLabel {{
                font-size: 28px; font-weight: bold;
                border-radius: 40px;
                border: 3px solid {border_color};
                background: {bg};
                color: {text_color};
            }}
        """)

    def set_video_frame(self, frame):
        if self.video_view is None or not frame:
            return
        try:
            width = int(frame.get("width", 0) or 0)
            height = int(frame.get("height", 0) or 0)
            data = frame.get("bytes") or b""
            if width <= 0 or height <= 0 or len(data) < width * height * 4:
                return
            image = QImage(data, width, height, width * 4,
                           QImage.Format.Format_RGB32).copy()
            self.video_view.set_frame(image)
        except Exception:
            pass

    # ---- Accessibility ----

    def update_accessible_name(self):
        u = self.user
        name = u.get("nickname", "") or u.get("username", "") or "User"
        if self.is_me:
            name += " (you)"
        muted = bool(u.get("is_muted", False))
        status = "muted" if muted else "online"

        s = self.server_page.main_window.settings_store if self.server_page else None
        parts = [f"{name}, {status}"]
        if u.get("connection_id"):
            parts.append(f"Client ID {u['user_id']}")
        if u.get("is_media_muted", False):
            parts.append(tr(s, "Media file muted"))
        if u.get("status_message"):
            parts.append(u["status_message"])
        if self._camera_on or bool(u.get("is_camera_on", False)):
            parts.append("camera on")
        if self._selected_for_move:
            parts.append(tr(s, "Selected for move"))
        if self.pos_label:
            parts.append(self.pos_label)
        label = ", ".join(parts)
        if self.accessibleName() != label:
            self.setAccessibleName(label)

        hint = tr(s, "Press Enter or the Menu key to open options")
        if self.accessibleDescription() != hint:
            self.setAccessibleDescription(hint)

    def _apply_frame_style(self):
        talking = bool(self.user.get("is_talking", False))
        muted = bool(self.user.get("is_muted", False))
        if self._selected_for_move:
            border_color = YELLOW
        elif talking:
            border_color = ACCENT
        elif muted:
            border_color = RED
        else:
            border_color = BORDER
        focus_border = YELLOW if self._selected_for_move else FOCUS_BLUE
        tile_bg = "#111214" if self._camera_on else BG_TERTIARY
        self.setStyleSheet(f"""
            QFrame {{
                background: {tile_bg};
                border-radius: 12px;
                border: 2px solid {border_color};
            }}
            QFrame:focus {{
                background: {FOCUS_BLUE_GLOW};
                border: 3px solid {focus_border};
            }}
        """)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._open_menu_centered()
            event.accept()
            return
        if key == Qt.Key.Key_Menu or (
                key == Qt.Key.Key_F10 and modifiers & Qt.KeyboardModifier.ShiftModifier):
            self._open_menu_centered()
            event.accept()
            return
        nav = {
            Qt.Key.Key_Left: (0, -1),
            Qt.Key.Key_Right: (0, 1),
            Qt.Key.Key_Up: (-1, 0),
            Qt.Key.Key_Down: (1, 0),
        }.get(key)
        if nav and self.grid is not None and self.grid.move_focus(self, *nav):
            event.accept()
            return
        super().keyPressEvent(event)

    def _on_context_menu(self, pos):
        actions = UserActions(self.server_page, self.user, self, on_change=self.grid.refresh)
        actions.exec_menu(self.mapToGlobal(pos))

    def _open_menu_centered(self):
        self._on_context_menu(self.rect().center())


class VoiceGrid(QWidget):
    def __init__(self, server_page):
        super().__init__()
        self.server_page = server_page
        self.setStyleSheet(f"background: {DARK_BG};")
        # The accessible group directly owns its tiles. Neither the viewport
        # nor the group needs a Tab stop of its own.
        self.scroll = QGroupBox()
        self.scroll.setStyleSheet("QGroupBox { background: transparent; border: none; }")
        self.grid_layout = QGridLayout(self.scroll)
        self.grid_layout.setSpacing(16)
        self.grid_layout.setContentsMargins(24, 24, 24, 24)

        self.scroll_area = QScrollArea()
        self.scroll_area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(self.scroll)
        self.scroll_area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.viewport().setStyleSheet(f"background-color: {DARK_BG};")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.scroll_area)

        self._tiles = []
        self._video_seen = {}
        self._video_stale = set()
        self._video_timer = QTimer(self)
        self._video_timer.setInterval(60)
        self._video_timer.timeout.connect(self._poll_video_frames)

        self.refresh_translations()

    def _poll_video_frames(self):
        client = self.server_page.main_window.client
        if not client:
            return
        acquire = getattr(client, "acquire_user_video_frame", None)
        if acquire is None:
            return
        now = time.monotonic()
        for tile in list(getattr(self, "_tiles", [])):
            uid = 0 if tile.is_me else int(tile.user.get("user_id", 0) or 0)
            if not getattr(tile, "_camera_on", False) and uid not in self._video_stale:
                continue
            try:
                frame = acquire(uid)
            except Exception:
                frame = None
            if frame:
                if uid and uid in self._video_stale:
                    self._video_stale.discard(uid)
                    self._video_seen[uid] = now
                    self.refresh()
                    break
                if getattr(tile, "_camera_on", False):
                    tile.set_video_frame(frame)
                if uid:
                    self._video_seen[uid] = now
            elif uid and getattr(tile, "_camera_on", False):
                seen = self._video_seen.get(uid, now)
                if now - seen > 2.0:
                    # TeamTalk does not tell clients when a camera stops. Hide
                    # the frozen picture until new frames arrive.
                    self._video_seen.pop(uid, None)
                    self._video_stale.add(uid)
                    self.refresh()
                    break

    def clear(self):
        self._video_timer.stop()
        while self.grid_layout.count():
            widget = self.grid_layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self._tiles = []

    def refresh(self, force=False):
        page = self.server_page
        client = page.main_window.client
        try:
            users = [dict(u) for u in client.channel_users(page.current_channel_id)] if client and page.current_channel_id else []
        except Exception:
            return
        users.sort(key=lambda u: (u["user_id"] != page.my_user_id, u.get("nickname") or u.get("username") or ""))
        present = {int(u.get("user_id", 0) or 0) for u in users}
        self._video_stale.intersection_update(present)
        for user in users:
            uid = int(user.get("user_id", 0) or 0)
            if uid == page.my_user_id:
                user["is_camera_on"] = page.control_bar.camera_btn.isChecked()
            elif uid in self._video_stale:
                user["is_camera_on"] = False

        # Never tear down the focused widget for speaking/mute changes.
        fields = ("user_id", "connection_id", "nickname", "username", "is_camera_on", "status_message", "status_mode")
        if not force and users and len(users) == len(self._tiles) and all(
            tile.is_me == (user["user_id"] == page.my_user_id)
            and all(tile.user.get(k) == user.get(k) for k in fields)
            for tile, user in zip(self._tiles, users)
        ):
            for tile, user in zip(self._tiles, users):
                tile.update_activity(user)
            return

        focus = QApplication.focusWidget()
        focused_index = self._tiles.index(focus) if focus in self._tiles else None
        focused_uid = focus.user["user_id"] if focused_index is not None else None
        focused_connection = focus.user.get("connection_id") if focused_index is not None else None
        self.clear()
        self._video_seen = {uid: seen for uid, seen in self._video_seen.items() if uid in present}
        store = page.main_window.settings_store
        previous = page.leave_btn
        if not users:
            empty = QLabel(tr(store, "No one is here\nJoin a channel to start talking"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {TEXT_DIM}; font-size: 14px; padding: 40px;")
            self.grid_layout.addWidget(empty, 0, 0)

        for index, user in enumerate(users):
            tile = UserTile(user, user["user_id"] == page.my_user_id, store, page, self.scroll)
            tile.grid = self
            tile.pos_label = tr(store, "{index} of {total}", index=index + 1, total=len(users))
            tile.update_accessible_name()
            self.grid_layout.addWidget(tile, *divmod(index, 4))
            self._tiles.append(tile)
            tile.show()
            if tile._camera_on:
                self._video_seen[int(user.get("user_id", 0) or 0)] = time.monotonic()
            self.setTabOrder(previous, tile)
            previous = tile
        self.setTabOrder(previous, page.control_bar.mic_btn)
        if any(tile._camera_on for tile in self._tiles) or self._video_stale:
            self._video_timer.start()
        if focused_index is not None:
            if self._tiles:
                fallback = self._tiles[min(focused_index, len(self._tiles) - 1)]
                target = next((t for t in self._tiles if t.user["user_id"] == focused_uid and
                               t.user.get("connection_id") == focused_connection), fallback)
                target.setFocus(Qt.FocusReason.OtherFocusReason)
                self.scroll_area.ensureWidgetVisible(target)
            else:
                page.channel_sidebar.tree.setFocus(Qt.FocusReason.OtherFocusReason)

    def move_focus(self, tile, d_row, d_col):
        """Move keyboard focus to the neighbouring tile (arrow-key navigation)."""
        layout = self.grid_layout
        positions = {}
        current = None
        for i in range(layout.count()):
            w = layout.itemAt(i).widget()
            if isinstance(w, UserTile):
                r, c, _, _ = layout.getItemPosition(i)
                r, c = int(r), int(c)
                positions[(r, c)] = w
                if w is tile:
                    current = (r, c)
        if current is None:
            return False
        max_row = max((r for r, _ in positions), default=0)
        max_col = max((c for _, c in positions), default=0)
        r, c = current
        nr, nc = r + d_row, c + d_col
        while 0 <= nr <= max_row and 0 <= nc <= max_col:
            target = positions.get((nr, nc))
            if target is not None:
                target.setFocus(Qt.FocusReason.TabFocusReason)
                self.scroll_area.ensureWidgetVisible(target)
                return True
            if d_row:
                nr += d_row
            elif d_col:
                nc += d_col
            else:
                break
        return False

    def refresh_talking(self):
        self.refresh()

    def remove_user(self, user_id):
        self.refresh()

    def refresh_translations(self):
        s = self.server_page.main_window.settings_store
        self.scroll.setAccessibleName(tr(s, "Voice Channel Grid"))
        self.scroll.setAccessibleDescription(tr(s, "Grid of user tiles showing who is in the current voice channel"))
