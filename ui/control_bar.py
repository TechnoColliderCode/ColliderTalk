"""Control bar — TeamTalk voice controls with Google Meet style icons."""

from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QPushButton, QLabel, QFrame, QFileDialog,
    QMessageBox, QDialog
)
from PySide6.QtCore import Qt, QSize, QPointF, QRectF
from PySide6.QtGui import (
    QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
)

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import sounds

from .style import (
    BG_SECONDARY, BG_TERTIARY, ACCENT, RED, YELLOW, TEXT, TEXT_DIM, BORDER,
    FOCUS_BLUE
)
from .i18n import tr


# Google Meet-like control colors.
MEET_BUTTON = "#3c4043"
MEET_BUTTON_HOVER = "#4d5156"
MEET_ICON = "#ffffff"
MEET_GREEN = ACCENT
MEET_GREEN_HOVER = "#14e0b6"
MEET_RED_HOVER = "#f05b4f"
MEET_DARK_ICON = "#202124"

_ICON_CACHE = {}


def _icon_pixmap(kind, color, size=24):
    """Paint a clean line/solid call icon at 2x for crisp edges."""
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(scale, scale)

    pen = QPen(QColor(color))
    pen.setWidthF(2.0)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind in ("mic", "mic_off"):
        # Capsule microphone, U-shaped cradle, stem and base.
        p.drawRoundedRect(QRectF(9, 2.8, 6, 9.8), 3, 3)
        path = QPainterPath()
        path.moveTo(5, 11)
        path.lineTo(5, 12)
        path.cubicTo(5, 15.9, 8.1, 19, 12, 19)
        path.cubicTo(15.9, 19, 19, 15.9, 19, 12)
        path.lineTo(19, 11)
        p.drawPath(path)
        p.drawLine(QPointF(12, 19), QPointF(12, 21.5))
        p.drawLine(QPointF(8, 21.5), QPointF(16, 21.5))
        if kind == "mic_off":
            p.drawLine(QPointF(4, 4), QPointF(20, 20))

    elif kind in ("headphones", "headphones_off"):
        # Headband plus two ear cups.
        path = QPainterPath()
        path.moveTo(4, 13.5)
        path.lineTo(4, 12)
        path.cubicTo(4, 7.58, 7.58, 4, 12, 4)
        path.cubicTo(16.42, 4, 20, 7.58, 20, 12)
        path.lineTo(20, 13.5)
        p.drawPath(path)
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(3, 13, 4.2, 7), 2, 2)
        p.drawRoundedRect(QRectF(16.8, 13, 4.2, 7), 2, 2)
        p.restore()
        if kind == "headphones_off":
            p.drawLine(QPointF(4, 4), QPointF(20, 20))

    elif kind == "record":
        # Record ring with a filled centre dot.
        p.drawEllipse(QPointF(12, 12), 7.2, 7.2)
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12, 12), 3.1, 3.1)
        p.restore()

    elif kind == "stop":
        # Filled square shown while recording.
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(7.2, 7.2, 9.6, 9.6), 2, 2)
        p.restore()

    elif kind in ("camera", "camera_off"):
        # Video camera body plus lens, like Meet/Discord's camera button.
        p.drawRoundedRect(QRectF(3, 6.5, 13, 11), 2.5, 2.5)
        lens = QPainterPath()
        lens.moveTo(16, 10.5)
        lens.lineTo(21, 7.5)
        lens.lineTo(21, 16.5)
        lens.lineTo(16, 13.5)
        lens.closeSubpath()
        p.drawPath(lens)
        if kind == "camera_off":
            p.drawLine(QPointF(4, 4), QPointF(20, 20))

    elif kind == "present":
        # Screen with an upward arrow, like Meet's "Present now".
        p.drawRoundedRect(QRectF(3, 4.5, 18, 13), 2, 2)
        p.drawLine(QPointF(12, 14), QPointF(12, 8))
        path = QPainterPath()
        path.moveTo(9, 11)
        path.lineTo(12, 8)
        path.lineTo(15, 11)
        p.drawPath(path)

    elif kind == "hand":
        # Raised hand: thumb, four fingers and a rounded palm.
        p.save()
        thumb_pen = QPen(QColor(color))
        thumb_pen.setWidthF(2.6)
        thumb_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(thumb_pen)
        p.drawLine(QPointF(8.4, 15.0), QPointF(5.4, 11.3))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(7.7, 3.8, 2.6, 9.2), 1.3, 1.3)
        p.drawRoundedRect(QRectF(10.7, 2.2, 2.6, 10.6), 1.3, 1.3)
        p.drawRoundedRect(QRectF(13.7, 3.4, 2.6, 9.4), 1.3, 1.3)
        p.drawRoundedRect(QRectF(16.4, 5.3, 2.3, 8.0), 1.15, 1.15)
        p.drawRoundedRect(QRectF(7.2, 10.2, 11.5, 10.2), 4.2, 4.2)
        p.restore()

    p.end()
    return pm


def _icon(kind, color):
    key = (kind, color)
    if key not in _ICON_CACHE:
        _ICON_CACHE[key] = QIcon(_icon_pixmap(kind, color))
    return _ICON_CACHE[key]


class ControlBar(QWidget):
    def __init__(self, server_page):
        super().__init__()
        self.server_page = server_page
        self.setFixedHeight(64)
        self.setAccessibleName(tr(self.server_page.main_window.settings_store, "Voice Controls"))
        self.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Microphone, deafen, record, share screen, and raise hand controls"))
        self.setStyleSheet(f"background: {BG_SECONDARY}; border-top: 1px solid {BORDER};")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 0, 24, 0)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Mic (TX)
        self.mic_btn = self._make_button("mic", tr(self.server_page.main_window.settings_store, "Mute (TX)"))
        self.mic_btn.setCheckable(True)
        self.mic_btn.setChecked(False)
        self.mic_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Microphone Toggle"))
        self.mic_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Toggle microphone transmission on or off. Currently off."))
        self.mic_btn.clicked.connect(self._toggle_mic)
        layout.addWidget(self.mic_btn)

        # Camera (webcam video)
        self.camera_btn = self._make_button("camera_off", tr(self.server_page.main_window.settings_store, "Camera"))
        self.camera_btn.setCheckable(True)
        self.camera_btn.setChecked(False)
        self.camera_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Camera Toggle"))
        self.camera_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Turn your camera on or off. Currently off."))
        self.camera_btn.clicked.connect(self._toggle_camera)
        layout.addWidget(self.camera_btn)

        # Deafen (master mute local)
        self.deafen_btn = self._make_button("headphones", tr(self.server_page.main_window.settings_store, "Deafen (mute audio and microphone)"))
        self.deafen_btn.setCheckable(True)
        self.deafen_btn.setChecked(False)
        self.deafen_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Deafen Toggle"))
        self.deafen_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Mute all audio locally and mute your microphone. Currently not deafened."))
        self.deafen_btn.clicked.connect(self._toggle_deafen)
        layout.addWidget(self.deafen_btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFixedHeight(32)
        sep.setStyleSheet(f"background: {BORDER};")
        layout.addWidget(sep)

        # Record
        self.record_btn = self._make_button("record", tr(self.server_page.main_window.settings_store, "Record"))
        self.record_btn.setCheckable(True)
        self.record_btn.setChecked(False)
        self.record_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Record Toggle"))
        self.record_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Record channel audio to a WAV file. Currently not recording."))
        self.record_btn.clicked.connect(self._toggle_record)
        layout.addWidget(self.record_btn)

        # Share Screen (desktop sharing)
        self.share_btn = self._make_button("present", tr(self.server_page.main_window.settings_store, "Share Screen"))
        self.share_btn.setCheckable(True)
        self.share_btn.setChecked(False)
        self.share_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Screen Share Toggle"))
        self.share_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Enable or disable desktop sharing. Currently off."))
        self.share_btn.clicked.connect(self._toggle_share)
        layout.addWidget(self.share_btn)

        # Raise Hand
        self.hand_btn = self._make_button("hand", tr(self.server_page.main_window.settings_store, "Raise Hand"))
        self.hand_btn.setCheckable(True)
        self.hand_btn.setChecked(False)
        self.hand_btn.setAccessibleName(tr(self.server_page.main_window.settings_store, "Raise Hand Toggle"))
        self.hand_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Signal that you want to speak. Currently hand is lowered."))
        self.hand_btn.clicked.connect(self._toggle_hand)
        layout.addWidget(self.hand_btn)

        self.sync_from_settings()

    def _make_button(self, icon_kind, tooltip):
        btn = QPushButton()
        btn.setFixedSize(48, 48)
        btn.setIconSize(QSize(24, 24))
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setAccessibleName(tooltip)
        btn.setAccessibleDescription(tooltip)
        self._apply_button_style(btn, icon_kind, MEET_BUTTON, MEET_BUTTON_HOVER, MEET_ICON)
        return btn

    def _apply_button_style(self, btn, icon_kind, background, hover, icon_color):
        """Set a Meet-style round button: icon first, flat circle, visible focus."""
        btn.setIcon(_icon(icon_kind, icon_color))
        btn.setStyleSheet(f"""
            QPushButton {{
                background: {background};
                border: 2px solid transparent;
                border-radius: 24px;
                padding: 0px;
            }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton:pressed {{ background: {hover}; }}
            QPushButton:focus {{ border: 2px solid {FOCUS_BLUE}; }}
        """)

    def _toggle_mic(self):
        enabled = self.mic_btn.isChecked()
        if enabled and self.deafen_btn.isChecked():
            # Like Discord: using the microphone again also turns deafen off.
            self.deafen_btn.setChecked(False)
            self._apply_deafen(False)
        if self.server_page.main_window.client:
            self.server_page.main_window.client.set_mic_enabled(enabled)
        self.server_page.main_window.settings_store.set("mic_enabled", enabled)
        sounds.play_event("mic_tx_on" if enabled else "mic_tx_off")
        self.mic_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Toggle microphone transmission on or off. Currently on." if enabled else "Toggle microphone transmission on or off. Currently off."))
        self._style_mic()

    def _style_mic(self):
        if self.mic_btn.isChecked():
            self._apply_button_style(self.mic_btn, "mic", MEET_GREEN, MEET_GREEN_HOVER, MEET_DARK_ICON)
        else:
            self._apply_button_style(self.mic_btn, "mic_off", RED, MEET_RED_HOVER, MEET_ICON)

    def _toggle_camera(self):
        camera_on = self.camera_btn.isChecked()
        mw = self.server_page.main_window
        client = mw.client
        store = mw.settings_store
        if camera_on:
            if not client:
                self._camera_failed(tr(store, "Connect to a server and join a channel before turning on the camera."))
                return
            try:
                if not client.my_channel():
                    self._camera_failed(tr(store, "Join a voice channel before turning on the camera."))
                    return
            except Exception:
                pass
            try:
                devices = client.get_video_capture_devices()
            except Exception:
                devices = []
            if not devices:
                self._camera_failed(tr(store, "No camera was found. Check that your webcam is connected."))
                return
            chosen = None
            wanted = str(store.get("camera_device", "") or "")
            if wanted:
                for d in devices:
                    if wanted in (d.get("device_id"), d.get("name")):
                        chosen = d
                        break
            if chosen is None:
                chosen = devices[0]
            device = chosen.get("device_id") or chosen.get("name") or ""
            ok = False
            try:
                ok = bool(client.start_camera(device))
            except Exception:
                ok = False
            if not ok:
                self._camera_failed(tr(store, "Could not turn on the camera. Check that no other app is using it."))
                return
            store.set("camera_device", device)
            self.camera_btn.setAccessibleDescription(tr(store, "Turn your camera on or off. Currently on."))
            self._style_camera()
            try:
                self.server_page.voice_grid.refresh()
            except Exception:
                pass
            try:
                mw._announce(tr(store, "Camera on"))
            except Exception:
                pass
        else:
            if client:
                try:
                    client.stop_camera()
                except Exception:
                    pass
            self.camera_btn.setAccessibleDescription(tr(store, "Turn your camera on or off. Currently off."))
            self._style_camera()
            try:
                self.server_page.voice_grid.refresh()
            except Exception:
                pass
            try:
                mw._announce(tr(store, "Camera off"))
            except Exception:
                pass

    def _camera_failed(self, message):
        store = self.server_page.main_window.settings_store
        self.camera_btn.setChecked(False)
        self.camera_btn.setAccessibleDescription(tr(store, "Turn your camera on or off. Currently off."))
        self._style_camera()
        QMessageBox.warning(self, tr(store, "Camera"), message)

    def _style_camera(self):
        if self.camera_btn.isChecked():
            self._apply_button_style(self.camera_btn, "camera", MEET_GREEN, MEET_GREEN_HOVER, MEET_DARK_ICON)
        else:
            self._apply_button_style(self.camera_btn, "camera_off", RED, MEET_RED_HOVER, MEET_ICON)

    def stop_camera(self):
        """Turn the camera off when leaving the server or closing."""
        if not self.camera_btn.isChecked():
            return
        client = self.server_page.main_window.client
        if client:
            try:
                client.stop_camera()
            except Exception:
                pass
        store = self.server_page.main_window.settings_store
        self.camera_btn.setChecked(False)
        self.camera_btn.setAccessibleDescription(tr(store, "Turn your camera on or off. Currently off."))
        self._style_camera()

    def _toggle_deafen(self):
        self._apply_deafen(self.deafen_btn.isChecked())

    def _apply_deafen(self, enabled):
        """Mute all audio and the microphone while deafened (like Discord)."""
        mw = self.server_page.main_window
        store = mw.settings_store
        if mw.client:
            mw.client.set_output_muted(enabled)
        store.set("deafen", enabled)
        # The microphone setting in the store stays as the user chose it.
        # Deafen only silences the microphone for as long as it is on.
        if enabled:
            if mw.client:
                mw.client.set_mic_enabled(False)
            self.set_mic_state(False)
        else:
            mic_enabled = bool(store.get("mic_enabled", True))
            if mw.client:
                mw.client.set_mic_enabled(mic_enabled)
            self.set_mic_state(mic_enabled)
        if store.sound_event("mute_all"):
            sounds.play_event("mute_all" if enabled else "unmute_all")
        self.deafen_btn.setAccessibleDescription(tr(store, "Mute all audio locally and mute your microphone. Currently deafened." if enabled else "Mute all audio locally and mute your microphone. Currently not deafened."))
        self._style_deafen()

    def _style_deafen(self):
        if self.deafen_btn.isChecked():
            self._apply_button_style(self.deafen_btn, "headphones_off", RED, MEET_RED_HOVER, MEET_ICON)
        else:
            self._apply_button_style(self.deafen_btn, "headphones", MEET_GREEN, MEET_GREEN_HOVER, MEET_DARK_ICON)

    def _style_record(self):
        if self.record_btn.isChecked():
            self._apply_button_style(self.record_btn, "stop", MEET_GREEN, MEET_GREEN_HOVER, MEET_DARK_ICON)
        else:
            self._apply_button_style(self.record_btn, "record", MEET_BUTTON, MEET_BUTTON_HOVER, MEET_ICON)

    def _toggle_record(self):
        recording = self.record_btn.isChecked()
        if recording:
            path, _ = QFileDialog.getSaveFileName(
                self, tr(self.server_page.main_window.settings_store, "Save Recording"), "", tr(self.server_page.main_window.settings_store, "WAV Files (*.wav)"))
            if path:
                self.server_page.main_window.client.start_recording(path)
                self.record_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Record channel audio to a WAV file. Currently recording."))
                self._style_record()
            else:
                self.record_btn.setChecked(False)
                self._style_record()
        else:
            self.server_page.main_window.client.stop_recording()
            self.record_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Record channel audio to a WAV file. Currently not recording."))
            self._style_record()

    def _toggle_share(self):
        sharing = self.share_btn.isChecked()
        mw = self.server_page.main_window
        client = mw.client
        if sharing:
            joined = False
            try:
                joined = bool(client and client.my_channel())
            except Exception:
                joined = False
            audio_options = None
            if joined and bool(mw.settings_store.get("share_desktop_audio", True)):
                from .desktop_audio_dialog import DesktopAudioShareDialog
                dialog = DesktopAudioShareDialog(mw.settings_store, mw)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    self.share_btn.setChecked(False)
                    self._style_share(False)
                    self.share_btn.setAccessibleDescription(
                        tr(mw.settings_store, "Enable or disable desktop sharing. Currently {state}.", state="off"))
                    return
                audio_options = dialog.options()
            started = bool(client and client.start_desktop_share())
            if not started:
                self.share_btn.setChecked(False)
                QMessageBox.warning(
                    self,
                    tr(mw.settings_store, "Share Screen"),
                    tr(mw.settings_store, "Could not start desktop sharing. Connect to a server and join a channel first."),
                )
                self._style_share(False)
                return
            self.server_page.on_own_share_changed(True)
            # Share Desktop Audio (ported from TeamTalk X): captured audio is
            # streamed as media-file audio so Media File Volume controls it.
            if client and audio_options is not None:
                try:
                    vol = float(mw.settings_store.get("desktop_audio_volume", 100) or 100) / 100.0
                    client.start_desktop_audio_share(
                        volume=vol,
                        mode=audio_options.get("mode", "desktop"),
                        target_pid=audio_options.get("target_pid"),
                        exclude_screen_reader=bool(audio_options.get("exclude_screen_reader", False)),
                    )
                except Exception:
                    pass
        else:
            if client:
                try:
                    client.stop_desktop_audio_share()
                except Exception:
                    pass
                client.stop_desktop_share()
            self.server_page.on_own_share_changed(False)
        state = "on" if sharing else "off"
        self.share_btn.setAccessibleDescription(tr(mw.settings_store, "Enable or disable desktop sharing. Currently {state}.", state=state))
        self._style_share(sharing)

    def _style_share(self, sharing):
        if sharing:
            self._apply_button_style(self.share_btn, "present", MEET_GREEN, MEET_GREEN_HOVER, MEET_DARK_ICON)
        else:
            self._apply_button_style(self.share_btn, "present", MEET_BUTTON, MEET_BUTTON_HOVER, MEET_ICON)

    def _toggle_hand(self):
        raised = self.hand_btn.isChecked()
        state = "raised" if raised else "lowered"
        self.hand_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Signal that you want to speak. Currently hand is {state}.", state=state))
        self._style_hand()

    def _style_hand(self):
        if self.hand_btn.isChecked():
            self._apply_button_style(self.hand_btn, "hand", MEET_GREEN, MEET_GREEN_HOVER, MEET_DARK_ICON)
        else:
            self._apply_button_style(self.hand_btn, "hand", MEET_BUTTON, MEET_BUTTON_HOVER, MEET_ICON)

    def set_mic_state(self, enabled):
        self.mic_btn.setChecked(bool(enabled))
        self.mic_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Toggle microphone transmission on or off. Currently on." if enabled else "Toggle microphone transmission on or off. Currently off."))
        self._style_mic()

    def set_deafen_state(self, enabled):
        self.deafen_btn.setChecked(bool(enabled))
        self.deafen_btn.setAccessibleDescription(tr(self.server_page.main_window.settings_store, "Mute all audio locally and mute your microphone. Currently deafened." if enabled else "Mute all audio locally and mute your microphone. Currently not deafened."))
        self._style_deafen()

    def sync_from_settings(self):
        settings = self.server_page.main_window.settings_store
        self.set_mic_state(bool(settings.get("mic_enabled", True)))
        self.set_deafen_state(bool(settings.get("deafen", False)))
        self.camera_btn.setChecked(False)
        self._style_camera()
