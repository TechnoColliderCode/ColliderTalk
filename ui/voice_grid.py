"""Voice grid — Google Meet-style user tiles."""

from PySide6.QtWidgets import (
    QWidget, QGridLayout, QLabel, QVBoxLayout, QFrame, QSizePolicy,
    QMenu, QHBoxLayout, QPushButton, QDialog, QSlider, QApplication
)
from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import (
    QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
)

import math
import os

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, RED, TEXT, TEXT_DIM, BORDER, YELLOW, FOCUS_BLUE, FOCUS_BLUE_GLOW
from .accessibility import announce, AccessibleMenu
from .i18n import tr

from backend.teamtalk_client import (STATUS_LABELS, STATUSMODE_AVAILABLE, STATUSMODE_AWAY, STATUSMODE_BUSY,
                                     SOUND_VOLUME_MAX, SOUND_VOLUME_DEFAULT,
                                     SUBSCRIPTION_ITEMS,
                                     volume_debug_log)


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


class VideoView(QWidget):
    """Shows a live RGB32 webcam frame, or a camera icon before frames arrive."""

    def __init__(self, parent=None, mirror=False):
        super().__init__(parent)
        self._image = None
        self._mirror = bool(mirror)
        self._placeholder = _camera_placeholder_pixmap()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(88)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet("background: transparent;")

    def set_frame(self, image):
        self._image = image
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = self.rect()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(rect), 8, 8)
        p.setClipPath(clip)
        p.fillRect(rect, QColor("#111214"))
        if self._image is not None and not self._image.isNull():
            scaled = self._image.scaled(
                rect.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation)
            x = (scaled.width() - rect.width()) // 2
            y = (scaled.height() - rect.height()) // 2
            p.save()
            if self._mirror:
                # Mirror your own preview like Meet/Discord so movement matches.
                p.translate(rect.width(), 0)
                p.scale(-1, 1)
            p.drawImage(-x, -y, scaled)
            p.restore()
        else:
            pm = self._placeholder
            p.drawPixmap(rect.center().x() - pm.width() // 2,
                         rect.center().y() - pm.height() // 2, pm)
        p.end()


def _camera_placeholder_pixmap():
    pm = QPixmap(72, 48)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("#9aa0a6"))
    pen.setWidthF(2.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(8, 12, 36, 24), 5, 5)
    lens = QPainterPath()
    lens.moveTo(44, 22)
    lens.lineTo(64, 14)
    lens.lineTo(64, 34)
    lens.lineTo(44, 26)
    lens.closeSubpath()
    p.drawPath(lens)
    p.end()
    return pm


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

        name = user.get("nickname", "") or user.get("username", "") or "User"
        if is_me and settings_store:
            name = settings_store.get("display_name", "User")
        is_talking = user.get("is_talking", False)
        is_muted = user.get("is_muted", False)
        status = "speaking" if is_talking else ("muted" if is_muted else "online")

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
                profile_path = profile_mod.avatar_path(user.get("username") or "") \
                    or profile_mod.avatar_path(name)
            except Exception:
                try:
                    import profile as profile_mod
                    profile_path = profile_mod.avatar_path(user.get("username") or "") \
                        or profile_mod.avatar_path(name)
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

        layout.addWidget(self.avatar, alignment=Qt.AlignmentFlag.AlignCenter)

        name_lbl = QLabel(name_text)
        name_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name_color = ACCENT if is_me else TEXT
        name_lbl.setStyleSheet(f"color: {name_color}; font-size: 13px; font-weight: 500;")
        layout.addWidget(name_lbl)

        if is_talking:
            status = "Speaking"
            status_color = ACCENT
        elif is_muted:
            status = "Muted"
            status_color = RED
        else:
            status = "Online"
            status_color = TEXT_DIM

        status_lbl = QLabel(status)
        status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_lbl.setStyleSheet(f"color: {status_color}; font-size: 11px;")
        layout.addWidget(status_lbl)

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

        if is_muted:
            mute_icon = QLabel("\U0001F507")
            mute_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mute_icon.setStyleSheet("font-size: 14px; background: transparent;")
            layout.addWidget(mute_icon)

        self.update_accessible_name()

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
        talking = bool(u.get("is_talking", False))
        muted = self._stream_muted("voice") or bool(u.get("is_muted", False))
        status = "speaking" if talking else ("muted" if muted else "online")

        s = self.server_page.main_window.settings_store if self.server_page else None
        parts = [f"{name}, {status}"]
        if self._camera_on or bool(u.get("is_camera_on", False)):
            parts.append("camera on")
        if self._selected_for_move:
            parts.append(tr(s, "Selected for move"))
        if self.pos_label:
            parts.append(self.pos_label)
        self.setAccessibleName(", ".join(parts))

        hint = tr(s, "Press Enter or the Menu key to open options")
        self.setAccessibleDescription(f"{hint}")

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
        if key == Qt.Key.Key_Context_Menu or (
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
        menu = AccessibleMenu(self)
        self._show_context_menu(menu)
        menu.exec(self.mapToGlobal(pos))

    def _open_menu_centered(self):
        menu = AccessibleMenu(self)
        self._show_context_menu(menu)
        menu.exec(self.mapToGlobal(self.rect().center()))

    def _show_context_menu(self, menu):
        s = self.server_page.main_window.settings_store
        uid = self.user.get("user_id", 0)
        can_moderate = bool(
            self.server_page
            and (self.server_page.is_admin or self.server_page.user_type == 2))

        # Always show the moderation structure on other people's profiles;
        # entries are greyed out when your account lacks the permission.
        if not self.is_me and uid:
            can_select_move = True
            sel_action = menu.addAction(tr(s, "Select for Move"))
            sel_action.setCheckable(True)
            sel_action.setChecked(bool(self.server_page.is_selected_for_move(uid)))
            sel_action.setEnabled(can_select_move)
            if can_select_move:
                sel_action.triggered.connect(self._toggle_selected_for_move)
            menu.addSeparator()

        menu.addAction(tr(s, "User Information")).triggered.connect(self._show_user_info)

        menu.addAction(tr(s, "Message")).triggered.connect(self._open_dm)

        vol_action = menu.addAction(tr(s, "Volume"))
        vol_action.triggered.connect(self._show_volume_dialog)

        mute_menu = AccessibleMenu(tr(s, "Mute"), menu)
        menu.addMenu(mute_menu)
        voice_action = mute_menu.addAction(tr(s, "Mute Voice"))
        voice_action.setCheckable(True)
        voice_action.setChecked(self._stream_muted("voice"))
        voice_action.triggered.connect(lambda: self._set_stream_mute("voice"))

        media_action = mute_menu.addAction(tr(s, "Mute Media File"))
        media_action.setCheckable(True)
        media_action.setChecked(self._stream_muted("media"))
        media_action.triggered.connect(lambda: self._set_stream_mute("media"))

        if not self.is_me and uid:
            menu.addSeparator()
            subs_menu = AccessibleMenu(tr(s, "Subscriptions"), menu)
            menu.addMenu(subs_menu)
            mask = self.server_page.user_subscriptions(self.user)
            for _key, bit, label in SUBSCRIPTION_ITEMS:
                sub_action = subs_menu.addAction(tr(s, label))
                sub_action.setCheckable(True)
                sub_action.setChecked(bool(mask & bit))
                sub_action.triggered.connect(
                    lambda checked=False, b=bit, lbl=label: self._toggle_subscription(b, lbl))

            trans_action = menu.addAction(tr(s, "Transmission Control"))
            trans_action.setEnabled(bool(uid))
            trans_action.triggered.connect(self._show_transmission_control)

        if not self.is_me:
            menu.addSeparator()
            kick_menu = AccessibleMenu(tr(s, "Kick"), menu)
            menu.addMenu(kick_menu)
            actions = [
                (kick_menu.addAction(tr(s, "Kick From Channel")), self._kick_from_channel),
                (kick_menu.addAction(tr(s, "Kick and Ban From Channel")), self._kick_and_ban_from_channel),
                (kick_menu.addAction(tr(s, "Kick From Server")), self._kick_from_server),
                (kick_menu.addAction(tr(s, "Kick and Ban From Server")), self._kick_and_ban_from_server),
            ]
            for action, handler in actions:
                action.setEnabled(can_moderate)
                if can_moderate:
                    action.triggered.connect(handler)

    def _show_user_info(self):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        info_lines = [
            f"Username: {u.get('username', 'N/A')}",
            f"Nickname: {u.get('nickname', 'N/A')}",
            f"User ID: {u.get('user_id', 'N/A')}",
            f"IP Address: {u.get('ip_address', 'N/A')}",
            f"Client: {u.get('client_name', 'N/A')}",
            f"Status Message: {u.get('status_message', '') or '(none)'}",
        ]
        QMessageBox.information(self, tr(s, "User Info — {name}", name=name), "\n".join(info_lines))

    def _open_dm(self):
        u = self.user
        uid = u.get("user_id", 0)
        name = u.get("nickname", "") or u.get("username", "Unknown")
        if uid and self.server_page:
            self.server_page.open_dm(uid, name)

    def _show_transmission_control(self):
        if self.is_me or not self.server_page:
            return
        from .channel_dialogs import TransmissionControlDialog
        dlg = TransmissionControlDialog(self, self.server_page, self.user)
        dlg.exec()

    def _show_volume_dialog(self):
        from PySide6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QPushButton,
            QCheckBox, QGroupBox,
        )
        s = self.server_page.main_window.settings_store
        u = self.user
        uid = u.get("user_id", 0)
        # The tile's user dict is a snapshot that can go stale; read the
        # live volume/stereo state from the SDK so the dialog always opens
        # at the user's actual current level.
        try:
            fresh = self._get_client().get_user(uid) if uid else None
        except Exception:
            fresh = None
        if fresh:
            u = {**u, **{k: v for k, v in fresh.items()
                         if k in ("volume_voice", "volume_media",
                                  "stereo_voice_left", "stereo_voice_right",
                                  "stereo_media_left", "stereo_media_right")}}
        volume_debug_log(
            f"open uid={uid} snapshot=({self.user.get('volume_voice')},"
            f"{self.user.get('volume_media')}) effective=({u.get('volume_voice')},"
            f"{u.get('volume_media')}) fetched={bool(fresh)}")
        name = u.get("nickname", "") or u.get("username", "Unknown")

        def to_pct(raw):
            # SDK volumes are PERMILLE GAIN where 1000 = normal (1.0x).
            # The official TeamTalk client uses an exponential percent
            # scale (0-100%) where the normal level maps to exactly 50%.
            # refVolume(percent) = 82.832 * exp(0.0508 * percent) - 50
            # refVolumeToPercent(volume) = ln((volume + 50) / 82.832) / 0.0508
            try:
                raw = int(raw) or 0
                if raw <= 0:
                    return 0
                pct = math.log((raw + 50) / 82.832) / 0.0508 + 0.5
                return max(0, min(100, int(pct)))
            except Exception:
                return 50

        def to_permille(pct):
            try:
                pct = max(0.0, min(100.0, float(pct)))
                if pct <= 0:
                    return 0
                raw = int(82.832 * math.exp(0.0508 * pct) - 50)
                return max(0, min(int(SOUND_VOLUME_MAX), raw))
            except Exception:
                return int(SOUND_VOLUME_DEFAULT)

        client_for_live = self._get_client()
        pending_media = {}
        if client_for_live is not None:
            pending_media = dict(getattr(client_for_live, "_pending_media_volume", {}) or {})

        dlg = QDialog()
        dlg.setWindowTitle(tr(s, "Volume — {name}", name=name))
        dlg.setStyleSheet(f"background: {BG_SECONDARY}; color: {TEXT};")

        vlay = QVBoxLayout(dlg)
        vlay.setContentsMargins(16, 16, 16, 16)

        sections = {}
        for key, title_key in (("voice", "Voice Volume Settings"),
                               ("media", "Media File Volume Settings")):
            group = QGroupBox(tr(s, title_key), dlg)
            group.setStyleSheet(
                f"QGroupBox {{ color: {ACCENT}; font-weight: bold; }}"
                f"QGroupBox::title {{ subcontrol-origin: margin; left: 8px; }}")
            glay = QVBoxLayout(group)

            raw_field = "volume_voice" if key == "voice" else "volume_media"
            if key == "media" and uid in pending_media:
                # A previous media-volume change is still pending (their
                # media playback wasn't active). Show the requested level
                # so lowering doesn't appear to "snap back".
                start_raw = int(pending_media[uid] * 1000)
            else:
                start_raw = u.get(raw_field, SOUND_VOLUME_DEFAULT)
            start_pct = to_pct(start_raw)
            slider = QSlider(Qt.Orientation.Horizontal, group)
            slider.setAccessibleName(tr(s, "{stream} volume for {name}", stream=tr(s, title_key), name=name))
            slider.setAccessibleDescription(tr(s, "Adjust the volume level for this user"))
            slider.setRange(0, 100)
            slider.setValue(start_pct)
            glay.addWidget(slider)

            val_label = QLabel(f"{start_pct}%")
            val_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            glay.addWidget(val_label)
            slider.valueChanged.connect(lambda v, lbl=val_label: lbl.setText(f"{v}%"))

            stereo_row = QHBoxLayout()
            stereo_lbl = QLabel(tr(s, "Stereo Option:"))
            stereo_row.addWidget(stereo_lbl)
            lf = "stereo_voice_left" if key == "voice" else "stereo_media_left"
            rf = "stereo_voice_right" if key == "voice" else "stereo_media_right"
            mute_left_cb = QCheckBox(tr(s, "Mute left"))
            mute_left_cb.setChecked(False)
            mute_left_cb.setAccessibleName(tr(s, "{stream} mute left channel", stream=title_key))
            stereo_row.addWidget(mute_left_cb)
            mute_right_cb = QCheckBox(tr(s, "Mute right"))
            mute_right_cb.setChecked(False)
            mute_right_cb.setAccessibleName(tr(s, "{stream} mute right channel", stream=title_key))
            stereo_row.addWidget(mute_right_cb)
            stereo_row.addStretch()
            glay.addLayout(stereo_row)

            vlay.addWidget(group)
            sections[key] = (slider, mute_left_cb, mute_right_cb, start_pct)

        btn_row = QHBoxLayout()
        default_btn = QPushButton(tr(s, "Default"))
        ok_btn = QPushButton(tr(s, "OK"))
        cancel_btn = QPushButton(tr(s, "Cancel"))
        btn_row.addWidget(default_btn)
        btn_row.addStretch()
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        vlay.addLayout(btn_row)

        def reset_defaults():
            for key, (slider, ml, mr, _) in sections.items():
                slider.setValue(to_pct(SOUND_VOLUME_DEFAULT))
                ml.setChecked(False)
                mr.setChecked(False)
                slider.setFocus()

        default_btn.clicked.connect(reset_defaults)

        def apply_all():
            client = self._get_client()
            if client and uid:
                for key, (slider, ml, mr, _) in sections.items():
                    pct = int(slider.value())
                    raw = to_permille(pct)
                    fraction = raw / 1000.0
                    ok = client.set_user_volume(uid, fraction, stream=key)
                    client.set_user_stereo(uid, stream=key,
                                           mute_left=ml.isChecked(),
                                           mute_right=mr.isChecked())
                    volume_debug_log(
                        f"apply uid={uid} stream={key} pct={pct} raw={raw} tt_ok={ok}")
                    vol_field = "volume_voice" if key == "voice" else "volume_media"
                    lf = "stereo_voice_left" if key == "voice" else "stereo_media_left"
                    rf = "stereo_voice_right" if key == "voice" else "stereo_media_right"
                    self.user[vol_field] = raw
                    self.user[lf] = not ml.isChecked()
                    self.user[rf] = not mr.isChecked()
            # Volumes are deliberately NOT remembered between sessions
            # (official TeamTalk behaviour), so nothing is stored here.
            dlg.accept()

        ok_btn.clicked.connect(apply_all)
        ok_btn.setDefault(True)
        cancel_btn.clicked.connect(dlg.reject)
        dlg.exec()

    def _stream_muted(self, stream):
        pref = {}
        if self.server_page is not None:
            pref = self.server_page.user_audio_pref(self.user)
        if stream == "media":
            return bool(pref.get("muted_media", False))
        if "muted_voice" in pref:
            return bool(pref.get("muted_voice", False))
        if "muted" in pref:
            return bool(pref.get("muted", False))
        return bool(self.user.get("is_muted", False))

    def _set_stream_mute(self, stream):
        uid = self.user.get("user_id", 0)
        name = self.user.get("nickname", "") or self.user.get("username", "Unknown")
        client = self._get_client()
        if client and uid:
            muted = not self._stream_muted(stream)
            client.set_user_muted(uid, muted, stream=stream)
            if self.server_page is not None:
                if stream == "media":
                    self.server_page.save_user_audio_pref(self.user, muted_media=muted)
                else:
                    self.server_page.save_user_audio_pref(self.user, muted_voice=muted)
            s = self.server_page.main_window.settings_store
            if stream == "media":
                key = "Media file muted for {name}." if muted else "Media file unmuted for {name}."
            else:
                key = "Voice muted for {name}." if muted else "Voice unmuted for {name}."
            announce(tr(s, key, name=name))
            self.update_accessible_name()

    def _toggle_subscription(self, bit, label):
        sp = self.server_page
        if sp is None or self.is_me:
            return
        mask = sp.toggle_user_subscription(self.user, bit)
        name = self.user.get("nickname", "") or self.user.get("username", "Unknown")
        s = sp.main_window.settings_store
        key = "{label} from {name} enabled" if mask & bit else "{label} from {name} disabled"
        announce(tr(s, key, label=tr(s, label), name=name))

    def _toggle_selected_for_move(self):
        sp = self.server_page
        if not sp or self.is_me:
            return
        self._selected_for_move = sp.toggle_select_for_move(self.user)
        self._apply_frame_style()
        self.update_accessible_name()
        s = sp.main_window.settings_store
        name = self.user.get("nickname", "") or self.user.get("username", "Unknown")
        if self._selected_for_move:
            key = "{name} selected for move"
        else:
            key = "{name} removed from move selection"
        announce(tr(s, key, name=name))

    def _get_client(self):
        if self.server_page:
            return self.server_page.main_window.client
        return None

    def _kick_and_ban(self, channel_scope):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        uid = u.get("user_id", 0)
        client = self._get_client()
        if client and uid:
            try:
                if channel_scope:
                    ch_id = self.server_page.current_channel_id
                    client.ban_user(uid, ch_id)
                    client.kick_user(uid, ch_id)
                else:
                    client.ban_user_from_server(uid)
                    client.kick_user_from_server(uid)
            except Exception:
                pass
            if channel_scope:
                key = "Kicked and banned {name} from channel."
            else:
                key = "Kicked and banned {name} from server."
            QMessageBox.information(self, tr(s, "Kick"), tr(s, key, name=name))

    def _kick_from_channel(self):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        uid = u.get("user_id", 0)
        client = self._get_client()
        if client and uid:
            ch_id = self.server_page.current_channel_id
            client.kick_user(uid, ch_id)
            QMessageBox.information(self, tr(s, "Kick"), tr(s, "Kicked {name} from channel.", name=name))

    def _kick_from_server(self):
        from PySide6.QtWidgets import QMessageBox
        s = self.server_page.main_window.settings_store
        u = self.user
        name = u.get("nickname", "") or u.get("username", "Unknown")
        uid = u.get("user_id", 0)
        client = self._get_client()
        if client and uid:
            client.kick_user_from_server(uid)
            QMessageBox.information(self, tr(s, "Kick"), tr(s, "Kicked {name} from server.", name=name))

    def _kick_and_ban_from_channel(self):
        self._kick_and_ban(channel_scope=True)

    def _kick_and_ban_from_server(self):
        self._kick_and_ban(channel_scope=False)


class VoiceGrid(QWidget):
    def __init__(self, server_page):
        super().__init__()
        self.server_page = server_page
        self.setAccessibleName(tr(self.server_page.main_window.settings_store, "Voice Channel Grid"))
        self.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Grid of user tiles showing who is in the current voice channel"))
        self.setStyleSheet(f"background: {BG_SECONDARY};")

        self.scroll = QFrame()
        self.scroll.setStyleSheet("background: transparent; border: none;")
        self.grid_layout = QGridLayout(self.scroll)
        self.grid_layout.setSpacing(16)
        self.grid_layout.setContentsMargins(24, 24, 24, 24)

        from PySide6.QtWidgets import QScrollArea
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(self.scroll)
        self.scroll_area.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.scroll_area)

        self._tiles = []
        self._video_timer = QTimer(self)
        self._video_timer.setInterval(60)
        self._video_timer.timeout.connect(self._poll_video_frames)

        self.refresh_translations()
        self.refresh()

    def _poll_video_frames(self):
        client = self.server_page.main_window.client
        if not client:
            return
        acquire = getattr(client, "acquire_user_video_frame", None)
        if acquire is None:
            return
        for tile in list(getattr(self, "_tiles", [])):
            if not getattr(tile, "_camera_on", False):
                continue
            try:
                uid = 0 if tile.is_me else int(tile.user.get("user_id", 0) or 0)
                frame = acquire(uid)
            except Exception:
                frame = None
            if frame:
                tile.set_video_frame(frame)

    def refresh(self):
        # Remember which tile has focus (if any) so Tab position survives rebuilds.
        focused_uid = None
        app = QApplication.instance()
        fw = app.focusWidget() if app else None
        while fw is not None:
            if isinstance(fw, UserTile):
                focused_uid = fw.user.get("user_id", 0)
                break
            fw = fw.parentWidget()

        while self.grid_layout.count():
            item = self.grid_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._tiles = []

        client = self.server_page.main_window.client
        if not client:
            self._video_timer.stop()
            return
        try:
            users = client.channel_users(self.server_page.current_channel_id)
        except Exception:
            users = []

        self.server_page.prune_selected_for_move({u.get("user_id", 0) for u in users})

        if not users:
            empty = QLabel(tr(self.server_page.main_window.settings_store, "No one is here\nJoin a channel to start talking"))
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {TEXT_DIM}; font-size: 14px; padding: 40px;")
            self.grid_layout.addWidget(empty, 0, 0, 1, 1)
            self._video_timer.stop()
            return

        my_id = self.server_page.my_user_id
        users.sort(key=lambda u: (0 if u.get("user_id") == my_id else 1, u.get("nickname", "") or u.get("username", "")))

        cols = min(4, max(1, len(users)))
        settings_store = self.server_page.main_window.settings_store
        total = len(users)
        new_tiles = []
        for i, user in enumerate(users):
            self.apply_user_audio_preferences(user)
            row, col = divmod(i, cols)
            is_me = user.get("user_id") == my_id
            if is_me:
                try:
                    if self.server_page.control_bar.camera_btn.isChecked():
                        user = dict(user)
                        user["is_camera_on"] = True
                except Exception:
                    pass
            tile = UserTile(user, is_me, settings_store, self.server_page)
            tile.grid = self
            tile.pos_label = tr(settings_store, "{index} of {total}", index=i + 1, total=total)
            tile.update_accessible_name()
            self.grid_layout.addWidget(tile, row, col)
            new_tiles.append(tile)

        self._tiles = new_tiles
        if any(getattr(t, "_camera_on", False) for t in new_tiles):
            if not self._video_timer.isActive():
                self._video_timer.start()
        else:
            self._video_timer.stop()

        names = [u.get("nickname", "") or u.get("username", "User") for u in users]
        announce(f"{len(users)} users in channel: {', '.join(names)}")

        if focused_uid is not None:
            for tile in new_tiles:
                if tile.user.get("user_id", 0) == focused_uid:
                    tile.setFocus(Qt.FocusReason.OtherFocusReason)
                    self.scroll_area.ensureWidgetVisible(tile)
                    break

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
        self.setAccessibleName(tr(s, "Voice Channel Grid"))
        self.setAccessibleDescription(tr(s, "Grid of user tiles showing who is in the current voice channel"))

    def _open_selected_dm(self):
        me = self.server_page.my_user_id
        for i in range(self.grid_layout.count()):
            tile = self.grid_layout.itemAt(i).widget()
            if not isinstance(tile, UserTile):
                continue
            uid = tile.user.get("user_id", 0)
            if uid and uid != me:
                name = tile.user.get("nickname", "") or tile.user.get("username", "Unknown")
                self.server_page.open_dm(uid, name)
                return

    def _server_key(self):
        return self.server_page._server_audio_key()

    def _user_pref_key(self, user):
        return self.server_page.user_audio_key(user)

    def _user_pref(self, user):
        return self.server_page.user_audio_pref(user)

    def _save_user_pref(self, user, **changes):
        self.server_page.save_user_audio_pref(user, **changes)

    def apply_user_audio_preferences(self, user):
        if not user:
            return
        uid = int(user.get("user_id", 0) or 0)
        if not uid or uid == self.server_page.my_user_id:
            return
        pref = self._user_pref(user)
        if not pref:
            return
        client = self.server_page.main_window.client
        if not client:
            return
        # Volumes/stereo are session-only (official TeamTalk behaviour);
        # only mute preferences persist across sessions.
        if "muted_voice" in pref or "muted" in pref:
            muted = bool(pref.get("muted_voice", pref.get("muted", False)))
            client.set_user_muted(uid, muted, stream="voice")
        if "muted_media" in pref:
            client.set_user_muted(uid, bool(pref.get("muted_media", False)), stream="media")
