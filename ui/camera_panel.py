"""Webcam rendering for voice channel tiles."""

from PySide6.QtWidgets import QWidget, QSizePolicy
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap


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
