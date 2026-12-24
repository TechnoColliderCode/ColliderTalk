"""Desktop share viewer — shows a received TeamTalk desktop stream."""

import time

from PySide6.QtWidgets import (
    QPushButton, QDialog, QDialogButtonBox, QSpinBox, QFormLayout, QMessageBox,
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QComboBox, QLineEdit, QCheckBox
)
from PySide6.QtCore import Qt, QRectF, QEvent, QTimer
from PySide6.QtGui import QImage, QPainter, QColor, QKeySequence, QShortcut

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER
from .i18n import tr

BMP_RGB8_PALETTE = 1
BMP_RGB16_555 = 2
BMP_RGB24 = 3
BMP_RGB32 = 4


class _DesktopCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self.marker = None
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
            if self.marker:
                px = x + self.marker[0] * scaled.width() // self._image.width()
                py = y + self.marker[1] * scaled.height() // self._image.height()
                painter.setPen(QColor("black"))
                painter.setBrush(QColor("yellow"))
                painter.drawEllipse(px - 7, py - 7, 14, 14)
        elif self._placeholder:
            painter.setPen(QColor(TEXT_DIM))
            painter.drawText(
                QRectF(self.rect()),
                Qt.AlignmentFlag.AlignCenter,
                self._placeholder,
            )
        painter.end()


def public_code(code, role):
    field = QLineEdit(" ".join(code[i:i+4] for i in range(0, len(code), 4)))
    field.setReadOnly(True)
    field.setAccessibleName(f"Your {role} verification code")
    field.setAccessibleDescription("Read with the arrow keys. Verify the full code with the other person through a trusted route.")
    return field


class PointerPermission(QDialog):
    def __init__(self, parent, users):
        super().__init__(parent)
        self.setWindowTitle("Allow pointing for 60 seconds")
        form = QFormLayout(self)
        details = ("One participant can mark your preview for 60 seconds. No clicks or typing. "
                   "Press Ctrl+Shift+F12 in ColliderTalk to revoke pointing.")
        label = QLabel(details)
        label.setWordWrap(True)
        form.addRow(label)
        self.people = QComboBox()
        self.people.setAccessibleName("Participant to allow for 60 seconds")
        self.people.setAccessibleDescription(details)
        self.people.addItem("Choose a participant", None)
        for user in users:
            self.people.addItem(f"{user.get('nickname') or 'User'} (ID {user['user_id']})", user["user_id"])
        form.addRow("&Participant", self.people)
        from marker_auth import MarkerOwner
        self.identity = MarkerOwner()
        self.public = public_code(self.identity.code, "sharer")
        form.addRow("Your &sharer code", self.public)
        self.code = QLineEdit()
        self.code.setMaxLength(64)
        self.code.setAccessibleName("Viewer verification code, 32 hexadecimal characters")
        hint = ("Ask the viewer to open Send pointer. Exchange both codes through a trusted source. "
                "A code from this server alone cannot confirm their identity.")
        self.code.setAccessibleDescription(hint)
        explanation = QLabel(hint)
        explanation.setWordWrap(True)
        form.addRow(explanation)
        form.addRow("Verification &code", self.code)
        self.legacy = QCheckBox("Allow &unverified pointing for older clients")
        form.addRow(self.legacy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.allow = buttons.addButton("Allow &pointing", QDialogButtonBox.ButtonRole.AcceptRole)
        self.allow.setAutoDefault(False)
        self.allow.setEnabled(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        self.people.currentIndexChanged.connect(self._changed_person)
        self.code.textChanged.connect(self._update)
        self.legacy.toggled.connect(self._update)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.people.setFocus()

    def _changed_person(self):
        self.code.clear()
        self.legacy.setChecked(False)
        self._update()

    def verification_code(self):
        if self.legacy.isChecked():
            return None
        return "".join(self.code.text().lower().split())

    def _update(self):
        code = self.verification_code()
        self.code.setEnabled(code is not None)
        self.public.setEnabled(code is not None)
        valid = code is None or (len(code) == 32 and all(c in "0123456789abcdef" for c in code))
        self.allow.setEnabled(self.people.currentIndex() > 0 and valid)


class PointVerification(QWidget):
    """Do not silently switch to an unsigned marker while waiting for a grant."""
    def __init__(self, signer, ok):
        super().__init__()
        self.signer, self.ok = signer, ok
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.public = public_code(signer.code, "viewer")
        form.addRow("Your &viewer code", self.public)
        self.pin = QLineEdit()
        self.pin.setMaxLength(64)
        self.pin.setAccessibleName("Sharer verification code, 32 hexadecimal characters")
        self.pin.setAccessibleDescription("Enter the full code you verified with the sharer through a trusted route.")
        form.addRow("&Sharer code", self.pin)
        self.verify = QPushButton("Verify screen &without pointing")
        self.verify.setAutoDefault(False)
        self.verify.clicked.connect(self.verify_only)
        form.addRow(self.verify)
        self.legacy = QCheckBox("Send an &unverified marker to an older client")
        form.addRow(self.legacy)
        self.status = QLabel()
        form.addRow(self.status)
        self.pin.textChanged.connect(self.refresh)
        self.legacy.toggled.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(200)
        self.refresh()

    def verify_only(self):
        if isinstance(self.window(), QDialog) and self.signer.verify_owner("".join(self.pin.text().lower().split())):
            self.window().reject()

    def refresh(self):
        signer = self.signer
        legacy = not signer.context and self.legacy.isChecked()
        self.legacy.setEnabled(not signer.context)
        self.pin.setEnabled(not legacy and not signer.verified and not signer.ended)
        code = "".join(self.pin.text().lower().split())
        if signer.ended:
            message = "Pointing ended. Ask for a new grant."
        elif legacy:
            message = "Unverified marker only."
        elif not signer.context:
            message = "Waiting for the sharer's invitation."
        elif signer.verified or signer.matches_owner(code):
            message = "Sharer code matches."
        elif len(code) >= 32:
            message = "Code mismatch. Check the sharer's code."
        else:
            message = "Enter the sharer's code."
        if self.status.text() != message:
            self.status.setText(message)
            self.pin.setAccessibleDescription(message)
            if self.isVisible():
                from .accessibility import announce
                announce(message)
        self.ok.setEnabled(legacy or ((signer.verified or signer.matches_owner(code)) and not signer.ended))
        self.verify.setEnabled(not signer.verified and signer.matches_owner(code))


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
        self.title = title
        self._display_uid = None
        self._last_status = ""
        title.setStyleSheet(f"color: {ACCENT}; font-weight: bold; font-size: 12px;")
        header_layout.addWidget(title)

        self.sharer_combo = QComboBox()
        self.sharer_combo.setAccessibleName("Screen to view")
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
        if getattr(server_page.main_window, "independent", False):
            self.grant = QPushButton("Allow pointing")
            self.grant.clicked.connect(self._grant)
            self.revoke_key = QShortcut(QKeySequence("Ctrl+Shift+F12"), server_page.main_window)
            self.revoke_key.setContext(Qt.ShortcutContext.ApplicationShortcut)
            self.revoke_key.setAutoRepeat(False)
            self.revoke_key.activated.connect(self._revoke)
            # Qt blocks shortcuts belonging to the main window during modal dialogs.
            QApplication.instance().installEventFilter(self)
            self.point = QPushButton("Send pointer")
            self.point.clicked.connect(self._point)
            self.resume = QPushButton("View unsigned")
            self.resume.setAccessibleDescription("Stop requiring signed images from this participant after the grant ends.")
            self.resume.clicked.connect(self._resume_unsigned)
            self.resume.hide()
            self.stop_sound = QPushButton("Stop shared audio")
            self.stop_sound.clicked.connect(self._stop_sound)
            for button in (self.grant, self.point, self.resume, self.stop_sound):
                header_layout.addWidget(button)
        layout.addWidget(header)

        self.canvas = _DesktopCanvas()
        self.canvas.set_placeholder(tr(server_page.main_window.settings_store, "Waiting For The Screen To Share..."))
        layout.addWidget(self.canvas, 1)

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.Type.Show and isinstance(obj, QDialog)
                and obj.isModal() and not hasattr(obj, "_pointer_revoke_key")):
            window = self.server_page.main_window
            owner = obj.parent()
            while owner is not None and owner is not window:
                owner = owner.parent()
            if owner is window or obj.parent() is None:
                shortcut = QShortcut(QKeySequence("Ctrl+Shift+F12"), obj)
                shortcut.setAutoRepeat(False)
                shortcut.activated.connect(self._revoke)
                obj._pointer_revoke_key = shortcut
        return False

    def sync_controls(self, client, uid):
        desktop = client.media.desktop
        if uid != self._display_uid:
            self._display_uid = uid
            self._last_status = ""
            self._last_seq.clear()
            self.title.setText("Screen Share")
            self.canvas.setAccessibleName("Screen Share")
            self.canvas.set_placeholder("Waiting for screen")
        self.grant.setVisible(bool(desktop.session))
        self.grant.setText("Revoke pointing" if desktop.controller else "Allow pointing")
        if desktop.controller:
            person = client.get_user(desktop.controller) or {}
            name = person.get("nickname") or "User"
            mode = "signature required" if desktop.auth else "unverified"
            self.grant.setAccessibleName(f"Revoke pointing for {name}, ID {desktop.controller}, {mode}")
            self.grant.setAccessibleDescription("Press Ctrl+Shift+F12 in ColliderTalk to revoke immediately.")
        else:
            self.grant.setAccessibleName("Allow pointing")
            self.grant.setAccessibleDescription("Choose one participant to mark your preview for 60 seconds.")
        self.stop_sound.setVisible(client.is_desktop_audio_sharing())
        self.point.setVisible(uid in desktop.views)
        view = desktop.views.get(uid)
        self.resume.setVisible(bool(view and view.signed_only and view.signer
                                    and (view.signer.ended or not view.signer.context)))
        if view and view.signer:
            if view.signer.ended:
                status = "Signed pointing ended. Open to read your code for a new grant."
            elif view.signer.verified:
                status = self._last_status or "Waiting for signed screen."
            elif view.signer.context:
                status = "Open and verify the sharer's code."
            else:
                status = "Open to read your verification code."
            if self.point.accessibleDescription() != status:
                self.point.setAccessibleDescription(status)
        marker = desktop.marker
        self.canvas.marker = marker if uid == -1 and marker and marker[2] > time.monotonic() else None
        index = self.sharer_combo.findData(uid)
        if index >= 0 and self.sharer_combo.currentIndex() != index:
            self.sharer_combo.blockSignals(True)
            self.sharer_combo.setCurrentIndex(index)
            self.sharer_combo.blockSignals(False)

    def _resume_unsigned(self):
        window = self.server_page.main_window
        client = window.client
        uid = self.server_page.selected_desktop_sharer()
        view = client.media.desktop.views.get(uid) if client else None
        if not view or not view.signed_only:
            return
        signer, context = view.signer, view.signer.context
        if context and not signer.ended:
            return
        answer = QMessageBox.question(self, "View unsigned screen",
            "Show this participant's screen without checking image signatures? This does not grant pointing.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if (answer == QMessageBox.StandardButton.Yes and window.client is client
                and uid == self.server_page.selected_desktop_sharer()
                and client.media.desktop.views.get(uid) is view and view.signer is signer
                and signer.context == context):
            client.media.desktop.signed_views.discard(uid)
            view.signed_only = False
            from marker_auth import MarkerSigner
            view.signer = MarkerSigner()
            client.notice("Unsigned screen viewing enabled.")

    def _stop_sound(self):
        client = self.server_page.main_window.client
        if client:
            client.stop_desktop_audio_share()
            client.notice("Desktop audio stopped. Screen sharing continues.")

    def _revoke(self):
        client = self.server_page.main_window.client
        if client and client.media.desktop.controller:
            client.media.desktop.revoke()
            self.sync_controls(client, self.server_page.selected_desktop_sharer())

    def _grant(self):
        window = self.server_page.main_window
        client = window.client
        desktop = client.media.desktop
        if desktop.controller:
            self._revoke()
            return
        generation = desktop.permission_generation
        choices = [u for u in client.channel_users(client.my_channel_id) if u['user_id'] != client.my_user_id]
        if not choices:
            client.notice("No other participant in this channel.")
            return
        dialog = PointerPermission(self, choices)
        ok = dialog.exec()
        uid, label = dialog.people.currentData(), dialog.people.currentText()
        code, identity = dialog.verification_code(), dialog.identity
        dialog.deleteLater()
        if ok and client is window.client:
            if generation != desktop.permission_generation:
                client.notice("Participants or screen share changed. Pointing was not granted.")
            elif uid and desktop.grant(uid, code, identity):
                self.sync_controls(client, self.server_page.selected_desktop_sharer())
                mode = "Signature required" if code else "Unverified pointing"
                client.notice(f"{mode} for {label} for 60 seconds. Ctrl+Shift+F12 revokes pointing.")
            else:
                client.notice("Cannot allow pointing. Check the participant and desktop input subscription.")

    def _point(self):
        window = self.server_page.main_window
        client = window.client
        uid = self.server_page.selected_desktop_sharer()
        desktop = client.media.desktop
        view = desktop.views.get(uid)
        if not view or not view.surface or not view.signer:
            return
        sid = view.session
        dialog = QDialog(self)
        dialog.setWindowTitle("Send pointer to sharer's preview")
        form = QFormLayout(dialog)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        signer = view.signer
        send = buttons.button(QDialogButtonBox.StandardButton.Ok)
        send.setText("&Send pointer")
        send.setAutoDefault(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        verification = PointVerification(signer, send)
        verification.legacy.setHidden(view.signed_only)
        form.addRow(verification)
        coords = []
        for label in ("Percent &across", "Percent &down"):
            spin = QSpinBox()
            spin.setAccessibleName(label.replace("&", ""))
            spin.setRange(0, 100)
            spin.setValue(50)
            form.addRow(label, spin)
            coords.append(spin)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        verification.public.setFocus()
        if (dialog.exec() and window.client is client and uid == self.server_page.selected_desktop_sharer()
                and view.session == sid and view.signer is signer):
            if view.signer and view.signer.ended:
                client.notice("Signed pointing ended. Ask the sharer for a new grant.")
                dialog.deleteLater()
                return
            if signer.context and not signer.verified and not signer.verify_owner(
                    "".join(verification.pin.text().lower().split())):
                client.notice("Sharer code did not match. No marker sent.")
                dialog.deleteLater()
                return
            x = coords[0].value() * (view.surface.width - 1) // 100
            y = coords[1].value() * (view.surface.height - 1) // 100
            if signer.context and (frame := view.presentation()) and frame.get("blocked"):
                client.notice(frame["blocked"] + " No marker sent.")
            elif not desktop.point(uid, view, x, y, legacy=not signer.context and verification.legacy.isChecked()):
                client.notice("Cannot send pointer. Check desktop input rights and the active share.")
        dialog.deleteLater()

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
        state = frame.get("blocked") or frame.get("verification")
        if state and state != self._last_status:
            self._last_status = state
            self.canvas.setAccessibleName(state)
            if "verification failed" in state:
                from .accessibility import announce
                announce(state)
        if frame.get("blocked"):
            self._last_seq.pop(uid, None)
            self.canvas.set_placeholder(frame["blocked"])
            self.title.setText("Screen hidden")
            return
        if frame.get("verification"):
            status = frame["verification"]
            if self.title.text() != status:
                self.title.setText(status)
                self._last_seq.pop(uid, None)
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
        self._display_uid = None
        self._last_status = ""
        self.title.setText("Screen Share")
        self._last_seq.clear()
        self.sharer_combo.blockSignals(True)
        self.sharer_combo.clear()
        self.sharer_combo.blockSignals(False)
        self.sharer_combo.setVisible(False)
        self.canvas.set_placeholder(tr(self.server_page.main_window.settings_store, "Waiting For The Screen To Share..."))
