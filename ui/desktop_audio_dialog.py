"""Choose the desktop audio source before starting screen sharing."""

import os
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from desktop_audio import list_audio_apps
from backend.platforms.runtime import target

from .style import ACCENT, BG_SECONDARY, BG_TERTIARY, BORDER, TEXT, TEXT_DIM
from .i18n import tr


class DesktopAudioShareDialog(QDialog):
    """Choose what audio to share: Entire Desktop or Single Application."""

    def __init__(self, settings_store=None, parent=None):
        super().__init__(parent)
        self.settings_store = settings_store
        self.independent = bool(getattr(parent, "independent", False))
        self.system = target()
        self.audio_available = self.exclusion_available = self.application_available = self.system == "windows"
        if self.independent and self.system == "linux":
            from backend.platforms import linux_audio
            self.audio_available = linux_audio.available()
            self.application_available = linux_audio.application_available()
            self.exclusion_available = linux_audio.exclusion_available()
        elif self.independent and self.system == "macos":
            from backend.platforms import macos_audio
            self.audio_available = self.application_available = macos_audio.available()
            self.exclusion_available = macos_audio.exclusion_available()
        self._apps = []
        self._valid_app_count = 0
        self.setObjectName("DesktopAudioShareDlg")
        self.setWindowTitle(tr(settings_store, "Desktop Audio Sharing"))
        self.setModal(True)
        self.setMinimumWidth(560)
        self.setAccessibleName(tr(settings_store, "Desktop Audio Sharing"))
        self.setAccessibleDescription(
            tr(settings_store, "Select audio sharing mode and options."))
        self.setStyleSheet(f"""
            QDialog {{
                background: {BG_SECONDARY};
                color: {TEXT};
            }}
            QLabel {{
                color: {TEXT};
                font-size: 13px;
            }}
            QLabel:disabled {{
                color: {TEXT_DIM};
            }}
            QRadioButton, QCheckBox {{
                color: {TEXT};
                font-size: 13px;
                spacing: 8px;
            }}
            QRadioButton:disabled, QCheckBox:disabled {{
                color: {TEXT_DIM};
            }}
            QComboBox {{
                background: {BG_TERTIARY};
                color: {TEXT};
                border: 1px solid {BORDER};
                border-radius: 4px;
                padding: 5px 8px;
                min-height: 22px;
            }}
            QComboBox:disabled {{
                color: {TEXT_DIM};
                background: {BG_SECONDARY};
            }}
            QComboBox QAbstractItemView {{
                background: {BG_TERTIARY};
                color: {TEXT};
                selection-background-color: {ACCENT};
                selection-color: #000000;
            }}
            QPushButton {{
                background: {BG_TERTIARY};
                color: {TEXT};
                border: 1px solid {BORDER};
                border-radius: 4px;
                padding: 6px 18px;
                min-width: 76px;
            }}
            QPushButton:hover {{
                border-color: {ACCENT};
            }}
            QPushButton:default {{
                border: 1px solid {ACCENT};
            }}
            QPushButton:disabled {{
                color: {TEXT_DIM};
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 12)
        layout.setSpacing(10)

        self.entire_radio = QRadioButton(tr(settings_store, "&Entire Desktop"))
        self.entire_radio.setObjectName("entireDesktopRadio")
        self.entire_radio.setChecked(True)
        self.entire_radio.setAccessibleName(tr(settings_store, "Entire Desktop"))
        self.entire_radio.setAccessibleDescription(
            tr(settings_store, "Capture audio from all applications."))
        self.entire_radio.toggled.connect(self._update_controls)
        layout.addWidget(self.entire_radio)

        self.exclude_cb = QCheckBox(tr(settings_store, "Exclude &screen reader"))
        self.exclude_cb.setObjectName("excludeScreenReaderCheck")
        self.exclude_cb.setChecked(True)
        self.exclude_cb.toggled.connect(self._update_controls)
        self.exclude_cb.setAccessibleName(tr(settings_store, "Exclude screen reader"))
        self.exclude_cb.setAccessibleDescription(
            tr(settings_store, "Excludes screen reader speech output from stream."))
        self.exclude_cb.setToolTip(
            tr(settings_store, "Excludes screen reader speech output."))
        sr_row = QHBoxLayout()
        sr_row.setContentsMargins(24, 0, 0, 0)
        sr_row.addWidget(self.exclude_cb)
        layout.addLayout(sr_row)

        self.single_radio = QRadioButton(tr(settings_store, "Single &Application"))
        self.single_radio.setObjectName("singleAppRadio")
        self.single_radio.setAccessibleName(tr(settings_store, "Single Application"))
        self.single_radio.setAccessibleDescription(
            tr(settings_store, "Capture audio from a single application only."))
        self.single_radio.toggled.connect(self._update_controls)
        layout.addWidget(self.single_radio)

        app_row = QHBoxLayout()
        app_row.setContentsMargins(24, 0, 0, 0)
        app_row.setSpacing(8)
        self.app_label = QLabel(tr(settings_store, "&Application:"))
        self.app_label.setObjectName("appLabel")
        self.app_label.setAccessibleName(tr(settings_store, "Application"))
        self.app_label.setMinimumWidth(78)
        app_row.addWidget(self.app_label)
        self.app_combo = QComboBox()
        self.app_combo.setObjectName("appComboBox")
        self.app_combo.setAccessibleName(tr(settings_store, "Application"))
        self.app_combo.setAccessibleDescription(
            tr(settings_store, "Select application to capture audio."))
        self.app_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.app_combo.setMinimumContentsLength(24)
        self.app_label.setBuddy(self.app_combo)
        self.app_combo.currentIndexChanged.connect(self._update_controls)
        app_row.addWidget(self.app_combo, 1)
        layout.addLayout(app_row)

        layout.addSpacing(24)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.button_box.setObjectName("buttonBox")
        self.ok_btn = self.button_box.button(QDialogButtonBox.StandardButton.Ok)
        self.cancel_btn = self.button_box.button(QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn.setText(tr(settings_store, "OK"))
        self.cancel_btn.setText(tr(settings_store, "Cancel"))
        self.ok_btn.setDefault(True)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self.silent = None
        if self.independent:
            self.setWindowTitle("Share screen and audio")
            self.setAccessibleName("Share screen and audio")
            screen = "the entire primary screen" if self.system == "windows" else "a screen approved by your operating system"
            prompt = (f"Share {screen} with this channel. Choose the audio to include. "
                      "Remote operating-system control stays off.")
            if self.exclusion_available and self.system == "windows":
                prompt += (" Entire desktop audio can include notifications and calls. Screen-reader "
                           "exclusion applies to one detected reader process tree.")
            elif self.exclusion_available:
                prompt += (" Screen-reader exclusion shares identified application output while filtering "
                           "the reader and its speech services. Unidentified playback is skipped.")
            elif self.audio_available:
                prompt += (" Automatic screen-reader exclusion is unavailable. Select an isolated application "
                           "when supported, or explicitly uncheck exclusion to share unfiltered playback audio.")
            else:
                prompt += " Desktop audio capture is unavailable on this platform."
            warning = QLabel(prompt)
            warning.setWordWrap(True)
            self.setAccessibleDescription(prompt)
            layout.insertWidget(0, warning)
            self.entire_radio.setText("&Entire desktop audio")
            self.entire_radio.setAccessibleName("Entire desktop audio")
            self.entire_radio.setAccessibleDescription("Share audio from the desktop using the screen-reader exclusion option.")
            if self.system == "linux" and self.audio_available and not self.exclusion_available:
                self.entire_radio.setText("Default playback &output audio")
                self.entire_radio.setAccessibleName("Default playback output audio")
                self.entire_radio.setAccessibleDescription("Share the default playback output, including screen reader speech if exclusion is unchecked.")
            self.single_radio.setText("Single &application audio")
            self.single_radio.setAccessibleName("Single application audio")
            self.single_radio.setAccessibleDescription("Share audio only from the selected application along with the approved screen.")
            self.exclude_cb.setText("Exclude &screen reader output")
            self.exclude_cb.setAccessibleName("Exclude screen reader output")
            if self.exclusion_available and self.system != "windows":
                self.exclude_cb.setAccessibleDescription("Exclude screen-reader and speech service playback. Unidentified audio sources are skipped.")
            self.silent = QRadioButton("Screen only, &no audio")
            self.silent.setAccessibleDescription("Share the approved screen without desktop audio.")
            layout.insertWidget(layout.indexOf(self.button_box), self.silent)
            self.silent.toggled.connect(self._update_controls)
            self.entire_radio.setEnabled(self.audio_available)
            self.single_radio.setEnabled(self.application_available)
            default_audio = settings_store.get("independent_desktop_audio_default", True) if settings_store else True
            if not self.audio_available or not self.exclusion_available or not default_audio:
                self.silent.setChecked(True)
                self.silent.setFocus()
            else:
                self.entire_radio.setChecked(True)
                self.entire_radio.setFocus()
            self.ok_btn.setText("&Share")
            self.ok_btn.setAccessibleName("Share screen and selected audio")
            order = [self.entire_radio, self.exclude_cb, self.single_radio, self.app_combo,
                     self.silent, self.ok_btn, self.cancel_btn]
            for first, second in zip(order, order[1:]):
                self.setTabOrder(first, second)
        self._refresh_apps()
        self._update_controls()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(1000)
        self._refresh_timer.timeout.connect(self._refresh_apps)
        self._refresh_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        if self.independent:
            source = self.silent if self.silent.isChecked() else self.entire_radio
            if self.single_radio.isChecked():
                source = self.single_radio
            source.setFocus(Qt.FocusReason.OtherFocusReason)

    def accept(self):
        if self.single_radio.isChecked():
            self._refresh_apps()
            if self._selected_pid_value() is None:
                self.app_combo.setAccessibleDescription("Select an application that is still available before sharing.")
                (self.app_combo if self.app_combo.isEnabled() else self.entire_radio).setFocus()
                return
        if not self.ok_btn.isEnabled():
            return
        super().accept()

    def done(self, result):
        try:
            self._refresh_timer.stop()
        except Exception:
            pass
        super().done(result)

    def _selected_pid_value(self):
        data = self.app_combo.currentData()
        try:
            return int(data) if data is not None else None
        except Exception:
            return None

    def _refresh_apps(self):
        try:
            if self.system == "linux" and self.application_available:
                from backend.platforms.linux_audio import list_audio_apps as list_linux_apps
                fresh = list_linux_apps()
            elif self.system == "macos" and self.application_available:
                from backend.platforms.macos_audio import list_audio_apps as list_mac_apps
                fresh = list_mac_apps()
            else:
                fresh = list_audio_apps() if self.application_available else []
        except Exception:
            fresh = []
        selected_pid = self._selected_pid_value() if self._apps else None
        merged = []
        seen = set()
        for app in fresh or []:
            try:
                pid = int(app.get("pid") or 0)
            except Exception:
                continue
            if not pid or pid in seen:
                continue
            seen.add(pid)
            merged.append({
                "pid": pid,
                "label": str(app.get("title") or app.get("name") or f"PID {pid}"),
            })
        # Require a new choice when the selected application disappears.
        if selected_pid is not None and selected_pid not in seen:
            self._selection_lost = True
        elif selected_pid:
            self._selection_lost = False

        if merged == self._apps and self.app_combo.count() > 0:
            self._valid_app_count = len([a for a in merged if a.get("pid")])
            self._update_controls()
            return

        self._apps = merged
        self.app_combo.blockSignals(True)
        self.app_combo.clear()
        if merged:
            for app in merged:
                self.app_combo.addItem(app["label"], int(app["pid"]))
            if getattr(self, "_selection_lost", False):
                self.app_combo.setCurrentIndex(-1)
            elif selected_pid is not None:
                idx = self.app_combo.findData(selected_pid)
                if idx >= 0:
                    self.app_combo.setCurrentIndex(idx)
            elif self.app_combo.count() > 0:
                self.app_combo.setCurrentIndex(0)
            self._valid_app_count = len(merged)
        else:
            self.app_combo.addItem(
                tr(self.settings_store, "No applications found"), None)
            self._valid_app_count = 0
        self.app_combo.blockSignals(False)
        self._update_controls()

    def _update_controls(self, *_args):
        single = bool(self.single_radio.isChecked())
        has_app = bool(self._valid_app_count > 0)
        if self.independent and self.system == "linux" and self.audio_available:
            protected = self.exclude_cb.isChecked() and self.exclusion_available
            label = "Entire desktop audio" if protected else "Default playback output audio"
            text = "&Entire desktop audio" if protected else "Default playback &output audio"
            if self.entire_radio.text() != text:
                self.entire_radio.setText(text)
                self.entire_radio.setAccessibleName(label)
                self.entire_radio.setAccessibleDescription(
                    "Share identified playback streams with screen-reader and speech service audio excluded."
                    if protected else "Share the default playback output, including reader speech if exclusion is unchecked.")
        self.exclude_cb.setEnabled(self.audio_available and self.entire_radio.isChecked())
        self.app_label.setEnabled(single and has_app)
        self.app_combo.setEnabled(single and has_app)
        exclusion_blocked = self.entire_radio.isChecked() and self.exclude_cb.isChecked() and not self.exclusion_available
        self.ok_btn.setEnabled(not exclusion_blocked and ((not single) or (has_app and self._selected_pid_value() is not None)))

    def selected_mode(self):
        return "application" if self.single_radio.isChecked() else "desktop"

    def selected_pid(self):
        if not self.single_radio.isChecked():
            return None
        return self._selected_pid_value()

    def exclude_screen_reader(self):
        return bool(self.exclude_cb.isChecked())

    def options(self):
        if self.silent and self.silent.isChecked():
            return None
        mode = self.selected_mode()
        return {
            "mode": mode,
            "target_pid": self.selected_pid() if mode == "application" else None,
            "exclude_screen_reader": bool(self.exclude_cb.isChecked()) if mode == "desktop" else False,
        }
