"""Desktop share viewer — shows a received TeamTalk desktop stream."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QComboBox
)
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QImage, QPainter, QColor

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER
from .i18n import tr

BMP_RGB8_PALETTE = 1
BMP_RGB16_555 = 2
BMP_RGB24 = 3
BMP_RGB32 = 4


class _DesktopCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self._image = None
        self._placeholder = ""
        self.setMinimumHeight(120)
        self.setStyleSheet("background: #000;")

    def set_image(self, image):
        self._image = image
        self._placeholder = ""
        self.update()

    def set_placeholder(self, text):
        self._image = None
        self._placeholder = text
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#000000"))
        if self._image is not None and not self._image.isNull():
            scaled = self._image.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawImage(x, y, scaled)
        elif self._placeholder:
            painter.setPen(QColor(TEXT_DIM))
            painter.drawText(
                QRectF(self.rect()),
                Qt.AlignmentFlag.AlignCenter,
                self._placeholder,
            )
        painter.end()


class DesktopViewer(QWidget):
    """Top pane of the middle column while a desktop session is active."""

    def __init__(self, server_page):
        super().__init__()
        self.server_page = server_page
        self._last_seq = {}
        self.setAccessibleName(tr(server_page.main_window.settings_store, "Screen Share Viewer"))
        self.setAccessibleDescription(tr(server_page.main_window.settings_store, "Shows the currently shared desktop"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame()
        header.setFixedHeight(34)
        header.setStyleSheet(f"background: {BG_TERTIARY}; border-bottom: 1px solid {BORDER};")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 0, 8, 0)
        header_layout.setSpacing(8)

        title = QLabel(tr(server_page.main_window.settings_store, "Screen Share"))
        title.setStyleSheet(f"color: {ACCENT}; font-weight: bold; font-size: 12px;")
        header_layout.addWidget(title)

        self.sharer_combo = QComboBox()
        self.sharer_combo.setStyleSheet(f"""
            QComboBox {{
                background: {BG_SECONDARY}; color: {TEXT};
                border: 1px solid {BORDER}; border-radius: 6px;
                padding: 2px 8px; font-size: 12px;
            }}
        """)
        self.sharer_combo.setVisible(False)
        self.sharer_combo.currentIndexChanged.connect(self._on_sharer_changed)
        header_layout.addWidget(self.sharer_combo, 1)
        layout.addWidget(header)

        self.canvas = _DesktopCanvas()
        self.canvas.set_placeholder(tr(server_page.main_window.settings_store, "Waiting For The Screen To Share..."))
        layout.addWidget(self.canvas, 1)

    def _on_sharer_changed(self, index):
        uid = self.sharer_combo.itemData(index) if index >= 0 else None
        if uid is not None:
            self.server_page.select_desktop_sharer(int(uid))

    def update_session_list(self, names_by_uid):
        selected = self.current_sharer_id()
        self.sharer_combo.blockSignals(True)
        self.sharer_combo.clear()
        for uid in sorted(names_by_uid):
            self.sharer_combo.addItem(names_by_uid[uid], int(uid))
        self.sharer_combo.setVisible(self.sharer_combo.count() > 1)
        if selected is not None:
            idx = self.sharer_combo.findData(int(selected))
            if idx >= 0:
                self.sharer_combo.setCurrentIndex(idx)
        self.sharer_combo.blockSignals(False)

    def current_sharer_id(self):
        data = self.sharer_combo.currentData()
        return int(data) if data is not None else None

    def update_frame(self, frame):
        if not frame:
            return
        uid = self.server_page.selected_desktop_sharer()
        seq = frame.get("seq", 0)
        if uid is not None and self._last_seq.get(uid) == seq:
            return
        if uid is not None:
            self._last_seq[uid] = seq

        width = int(frame.get("width", 0))
        height = int(frame.get("height", 0))
        bpl = int(frame.get("bytes_per_line", 0))
        fmt_code = int(frame.get("bmp_format", BMP_RGB24))
        data = frame.get("data", b"")

        if width <= 0 or height <= 0 or not data:
            return
        if not bpl:
            bpl = {BMP_RGB24: 3, BMP_RGB32: 4, BMP_RGB16_555: 2}.get(fmt_code, 3) * width
        max_rows = len(data) // bpl
        if max_rows < height:
            height = max_rows
        if height <= 0:
            return

        if fmt_code == BMP_RGB32:
            qfmt = QImage.Format.Format_RGB32
        elif fmt_code == BMP_RGB16_555:
            qfmt = QImage.Format.Format_RGB555
        else:
            # TeamTalk desktop bitmaps are top-down BGR (Windows DIB order).
            qfmt = QImage.Format.Format_BGR888

        try:
            image = QImage(data, width, height, bpl, qfmt)
            if not image.isNull():
                self.canvas.set_image(image.copy())
        except Exception:
            pass

    def reset(self):
        self._last_seq.clear()
        self.sharer_combo.blockSignals(True)
        self.sharer_combo.clear()
        self.sharer_combo.blockSignals(False)
        self.sharer_combo.setVisible(False)
        self.canvas.set_placeholder(tr(self.server_page.main_window.settings_store, "Waiting For The Screen To Share..."))
