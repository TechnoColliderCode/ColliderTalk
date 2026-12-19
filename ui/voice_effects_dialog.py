"""Voice Effects dialog — ported from TeamTalk X.

Contains the 25 TeamTalk X effects and the Echo & Reverb settings dialog.
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton,
    QCheckBox, QSlider, QGroupBox, QWidget,
)
from PySide6.QtCore import Qt

from .style import BG_SECONDARY, BG_TERTIARY, ACCENT, TEXT, TEXT_DIM, BORDER
from .i18n import tr

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
from voice_changer import VOICE_EFFECTS, DEFAULT_ECHO_REVERB


def _echo_reverb_from_store(store):
    cfg = dict(DEFAULT_ECHO_REVERB)
    for key in cfg:
        val = store.get(key, cfg[key])
        if isinstance(cfg[key], bool):
            cfg[key] = bool(val)
        else:
            try:
                cfg[key] = int(val)
            except Exception:
                cfg[key] = cfg[key]
    return cfg


class EchoReverbDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._store = parent.main_window.settings_store if parent is not None and hasattr(parent, "main_window") else None
        self.setWindowTitle("Echo & Reverb Settings")
        self.setStyleSheet(f"background: {BG_SECONDARY}; color: {TEXT};")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.echo_cb = QCheckBox("Enable Echo")
        self.reverb_cb = QCheckBox("Enable Reverb")
        for cb in (self.echo_cb, self.reverb_cb):
            cb.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
            layout.addWidget(cb)

        self.sliders = {}
        for key, label_text in (
            ("voice_echo_level", "Echo Level"),
            ("voice_reverb_level", "Reverb Level"),
            ("voice_reverb_room_size", "Room Size"),
        ):
            row = QHBoxLayout()
            lbl = QLabel(label_text)
            lbl.setFixedWidth(110)
            lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
            row.addWidget(lbl)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            row.addWidget(slider, 1)
            val_lbl = QLabel("100%")
            val_lbl.setFixedWidth(44)
            val_lbl.setStyleSheet(f"color: {TEXT}; font-size: 12px;")
            row.addWidget(val_lbl)
            slider.valueChanged.connect(lambda v, l=val_lbl: l.setText(f"{v}%"))
            slider.valueChanged.connect(self._apply)
            layout.addLayout(row)
            self.sliders[key] = slider

        self.echo_cb.toggled.connect(self._apply)
        self.reverb_cb.toggled.connect(self._apply)

        close_btn = QPushButton("Close")
        close_btn.setStyleSheet(
            f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)

        self.reload()

    def reload(self):
        cfg = _echo_reverb_from_store(self._store) if self._store is not None else dict(DEFAULT_ECHO_REVERB)
        self.echo_cb.blockSignals(True)
        self.reverb_cb.blockSignals(True)
        self.echo_cb.setChecked(bool(cfg["voice_echo_enabled"]))
        self.reverb_cb.setChecked(bool(cfg["voice_reverb_enabled"]))
        self.echo_cb.blockSignals(False)
        self.reverb_cb.blockSignals(False)
        for key, slider in self.sliders.items():
            slider.blockSignals(True)
            slider.setValue(max(0, min(100, int(cfg.get(key, 100)))))
            slider.blockSignals(False)

    def current_config(self):
        return {
            "voice_echo_enabled": self.echo_cb.isChecked(),
            "voice_reverb_enabled": self.reverb_cb.isChecked(),
            "voice_echo_level": int(self.sliders["voice_echo_level"].value()),
            "voice_reverb_level": int(self.sliders["voice_reverb_level"].value()),
            "voice_reverb_room_size": int(self.sliders["voice_reverb_room_size"].value()),
        }

    def _apply(self, *_args):
        cfg = self.current_config()
        if self._store is not None:
            for k, v in cfg.items():
                self._store.set(k, v)
        mw = getattr(getattr(self, "parent", lambda: None)(), "main_window", None)
        if mw is not None and getattr(mw, "client", None):
            try:
                mw.client.set_voice_echo_reverb(cfg)
            except Exception:
                pass


class VoiceEffectsDialog(QDialog):
    def __init__(self, main_window):
        super().__init__(main_window)
        self.main_window = main_window
        self._echo_dialog = None
        self.setWindowTitle("Voice Effects")
        self.setStyleSheet(f"background: {BG_SECONDARY}; color: {TEXT};")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        row = QHBoxLayout()
        lbl = QLabel("Voice Effect")
        lbl.setFixedWidth(100)
        lbl.setStyleSheet(f"color: {TEXT_DIM}; font-size: 13px;")
        row.addWidget(lbl)
        self.combo = QComboBox()
        self.combo.setAccessibleName("voiceEffectSelector")
        self.combo.setStyleSheet(
            f"background: {BG_TERTIARY}; color: {TEXT}; border: 1px solid #333; "
            "border-radius: 6px; padding: 6px 10px;")
        for key, label in VOICE_EFFECTS:
            self.combo.addItem(tr(main_window.settings_store, label), key)
        row.addWidget(self.combo, 1)
        layout.addLayout(row)
        self.combo.currentIndexChanged.connect(self._on_changed)

        self.status = QLabel("")
        self.status.setAccessibleName("voiceEffectStatus")
        self.status.setStyleSheet(f"color: {ACCENT}; font-size: 12px;")
        layout.addWidget(self.status)

        self.echo_btn = QPushButton("Echo && Reverb Settings...")
        self.echo_btn.setAccessibleName("echoReverbSettingsButton")
        self.echo_btn.setStyleSheet(
            f"background: {BG_TERTIARY}; color: {TEXT}; padding: 7px 12px; "
            f"border: 1px solid {BORDER}; border-radius: 6px;")
        self.echo_btn.clicked.connect(self._open_echo_reverb)
        layout.addWidget(self.echo_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        close_btn = QPushButton("Close")
        close_btn.setStyleSheet(
            f"background: {ACCENT}; color: #000; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)
        self.reload()

    def reload(self):
        store = self.main_window.settings_store
        key = store.get("voice_effect", "normal")
        from voice_changer import normalize_effect
        key = normalize_effect(key)
        idx = self.combo.findData(key)
        if idx >= 0:
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(idx)
            self.combo.blockSignals(False)
        self._update_status()

    def _update_status(self):
        label = self.combo.currentText()
        self.status.setText(f"Active voice effect: {label}")

    def _echo_config(self):
        return _echo_reverb_from_store(self.main_window.settings_store)

    def _on_changed(self, *_args):
        key = self.combo.currentData()
        store = self.main_window.settings_store
        store.set("voice_effect", key)
        client = getattr(self.main_window, "client", None)
        if client:
            try:
                client.set_voice_effect(key, self._echo_config())
            except Exception:
                pass
        self._update_status()

    def _open_echo_reverb(self):
        if self._echo_dialog is None:
            self._echo_dialog = EchoReverbDialog(self)
        self._echo_dialog.reload()
        self._echo_dialog.exec()
