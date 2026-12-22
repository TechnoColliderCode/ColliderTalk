"""Camera panel: live webcam video for people in your channel.

Replaces the old voice grid. Who is on the server, and every per-person
action, now lives in the channel tree (an ordinary, screen-reader friendly
tree). This panel only appears while somebody in your channel has their
camera on, and it never takes keyboard focus, so it does not get in the way
of Tab navigation.
"""

from PySide6.QtWidgets import (
    QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout, QScrollArea, QSizePolicy
)
from PySide6.QtCore import Qt, QTimer, QRectF, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap

from .style import BG_SECONDARY, ACCENT, TEXT, BORDER
from .i18n import tr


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
                # Mirror your own preview so movement matches, like Meet.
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


class _CameraTile(QFrame):
    """One person's camera: video with their name underneath."""

    def __init__(self, user_id, name, is_me, parent=None):
        super().__init__(parent)
        self.user_id = user_id
        self.is_me = is_me
        self._talking = False
        self.setObjectName("cameraTile")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedWidth(220)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.video = VideoView(self, mirror=is_me)
        layout.addWidget(self.video, 1)
        self.name_label = QLabel(self)
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_label.setStyleSheet(
            f"color: {ACCENT if is_me else TEXT}; font-size: 12px; font-weight: 600;"
            " background: transparent; border: none;")
        layout.addWidget(self.name_label)
        self.set_name(name)
        self.set_talking(False)

    def set_name(self, name):
        self.name_label.setText(name)

    def set_talking(self, talking):
        self._talking = bool(talking)
        border = ACCENT if self._talking else BORDER
        self.setStyleSheet(
            f"QFrame#cameraTile {{ background: #111214; border-radius: 10px;"
            f" border: 2px solid {border}; }}")

    def set_frame(self, frame):
        if not frame:
            return
        try:
            width = int(frame.get("width", 0) or 0)
            height = int(frame.get("height", 0) or 0)
            data = frame.get("bytes") or b""
            if width <= 0 or height <= 0 or len(data) < width * height * 4:
                return
            image = QImage(data, width, height, width * 4,
                           QImage.Format.Format_RGB32).copy()
            self.video.set_frame(image)
        except Exception:
            pass


class CameraPanel(QWidget):
    """Row of camera tiles; hidden whenever nobody's camera is on."""

    visibility_changed = Signal(bool)

    def __init__(self, server_page):
        super().__init__()
        self.server_page = server_page
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(f"background: {BG_SECONDARY};")
        self.setMinimumHeight(170)

        self._row = QWidget()
        self._row.setStyleSheet("background: transparent;")
        self._row_layout = QHBoxLayout(self._row)
        self._row_layout.setContentsMargins(12, 10, 12, 10)
        self._row_layout.setSpacing(10)
        self._row_layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.setWidget(self._row)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self._tiles = {}
        self._video_timer = QTimer(self)
        self._video_timer.setInterval(60)
        self._video_timer.timeout.connect(self._poll_video_frames)

        self.refresh_translations()
        self.hide()

    # ---- data -------------------------------------------------------
    def _my_camera_on(self):
        try:
            return bool(self.server_page.control_bar.camera_btn.isChecked())
        except Exception:
            return False

    def _camera_users(self):
        """[(user_id, name, is_me, is_talking)] for people with cameras on."""
        client = self.server_page.main_window.client
        if not client:
            return []
        try:
            users = client.channel_users(self.server_page.current_channel_id) or []
        except Exception:
            users = []
        my_id = self.server_page.my_user_id
        store = self.server_page.main_window.settings_store
        out = []
        for u in users:
            uid = int(u.get("user_id", 0) or 0)
            is_me = bool(uid) and uid == my_id
            camera = self._my_camera_on() if is_me else bool(u.get("is_camera_on", False))
            if not camera:
                continue
            name = u.get("nickname") or u.get("username") or "User"
            if is_me:
                name = tr(store, "{name} (you)", name=name)
            out.append((uid, name, is_me, bool(u.get("is_talking", False))))
        out.sort(key=lambda t: (0 if t[2] else 1, t[1].lower()))
        return out

    # ---- public API (called by ServerPage) ---------------------------
    def refresh(self):
        people = self._camera_users()
        wanted = [p[0] for p in people]
        if wanted != list(self._tiles):
            for tile in self._tiles.values():
                self._row_layout.removeWidget(tile)
                tile.deleteLater()
            self._tiles = {}
            for uid, name, is_me, _talking in people:
                tile = _CameraTile(uid, name, is_me, self._row)
                self._row_layout.insertWidget(self._row_layout.count() - 1, tile)
                self._tiles[uid] = tile
        for uid, name, _is_me, talking in people:
            tile = self._tiles.get(uid)
            if tile is not None:
                tile.set_name(name)
                tile.set_talking(talking)

        has = bool(self._tiles)
        if has and not self._video_timer.isActive():
            self._video_timer.start()
        elif not has:
            self._video_timer.stop()
        if has != self.isVisible():
            self.setVisible(has)
            self.visibility_changed.emit(has)

    def refresh_talking(self):
        if self._tiles:
            self.refresh()

    def remove_user(self, user_id):
        if user_id in self._tiles:
            self.refresh()

    def clear(self):
        for tile in self._tiles.values():
            tile.deleteLater()
        self._tiles = {}
        self._video_timer.stop()
        if self.isVisible():
            self.hide()
            self.visibility_changed.emit(False)

    def refresh_translations(self):
        s = self.server_page.main_window.settings_store
        self.setAccessibleName(tr(s, "Cameras"))

    # ---- video ------------------------------------------------------
    def _poll_video_frames(self):
        client = self.server_page.main_window.client
        acquire = getattr(client, "acquire_user_video_frame", None) if client else None
        if acquire is None:
            return
        for uid, tile in list(self._tiles.items()):
            try:
                frame = acquire(0 if tile.is_me else uid)
            except Exception:
                frame = None
            if frame:
                tile.set_frame(frame)
