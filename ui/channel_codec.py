"""Independent channel settings for formats accepted by the voice transport."""
import json
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QMessageBox, QPushButton,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)


PRESETS = (
    ("Opus mono 32 kbps, 40 ms", [3,48000,1,2048,10,1,0,32000,1,0,1920,1]),
    ("Opus stereo 128 kbps, 20 ms", [3,48000,2,2049,10,1,0,128000,1,0,960,1]),
    ("Speex wideband, 40 ms", [1,1,6,2,0]),
    ("Speex VBR ultra-wideband, 60 ms", [2,2,7,0,0,0,3,1]),
)


def _choices(form, title, items):
    widget = QComboBox()
    widget.setAccessibleName(title)
    for text, value in items:
        widget.addItem(text, value)
    form.addRow(title, widget)
    return widget


def _number(form, title, low, high, value):
    widget = QSpinBox()
    widget.setAccessibleName(title)
    widget.setRange(low, high)
    widget.setValue(value)
    form.addRow(title, widget)
    return widget


class CodecDialog(QDialog):
    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("Channel audio codec")
        layout = QVBoxLayout(self)
        common = QFormLayout()
        layout.addLayout(common)
        self.kind = _choices(common, "Codec", [("Opus", 3), ("Speex", 1), ("Speex VBR", 2)])
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        opus, speex = QWidget(), QWidget()
        self.pages.addWidget(opus)
        self.pages.addWidget(speex)
        op = QFormLayout(opus)
        self.rate = _choices(op, "Sample rate", [(f"{r} Hz", r) for r in (48000,24000,16000,12000,8000)])
        self.channels = _choices(op, "Channels", [("Mono", 1), ("Stereo", 2)])
        self.application = _choices(op, "Optimize for", [("Voice", 2048), ("Music", 2049)])
        self.bits = _number(op, "Bitrate (bits/s)", 6000, 510000, 32000)
        self.frame = _choices(op, "Frame duration", [(f"{n} ms", n) for n in (10,20,40,60)])
        self.interval = _choices(op, "Transmit interval", [])
        self.frame.currentIndexChanged.connect(self.intervals)
        self.complexity = _number(op, "Encoder complexity", 0, 10, 10)
        self.vbr = _choices(op, "Bitrate mode", [("Constant", 0), ("Variable", 1), ("Constrained variable", 2)])
        self.fec = QCheckBox("Forward error correction")
        self.dtx = QCheckBox("Discontinuous transmission")
        op.addRow(self.fec)
        op.addRow(self.dtx)
        sp = QFormLayout(speex)
        self.band = _choices(sp, "Bandwidth", [("Narrowband", 0), ("Wideband", 1), ("Ultra-wideband", 2)])
        self.quality = _number(sp, "Quality", 0, 10, 6)
        self.speex_interval = _choices(sp, "Transmit interval", [(f"{n} ms", n) for n in range(20,121,20)])
        self.stereo = QCheckBox("Simulate stereo playback")
        sp.addRow(self.stereo)
        self.target = _number(sp, "Target bitrate (bits/s)", 0, 128000, 0)
        self.maximum = _number(sp, "Maximum bitrate (bits/s)", 0, 128000, 0)
        for spin in (self.target, self.maximum):
            spin.setSpecialValueText("Automatic")
        self.speex_dtx = QCheckBox("Discontinuous transmission")
        sp.addRow(self.speex_dtx)
        self.kind.currentIndexChanged.connect(self.change_page)
        self.load(current)
        self.change_page()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def intervals(self):
        old = self.interval.currentData()
        self.interval.clear()
        for n in (10,20,40,60,80,100,120):
            if n % self.frame.currentData() == 0:
                self.interval.addItem(f"{n} ms", n)
        self.interval.setCurrentIndex(max(0, self.interval.findData(old)))

    def change_page(self):
        kind = self.kind.currentData()
        self.pages.setCurrentIndex(0 if kind == 3 else 1)
        for control in (self.target, self.maximum, self.speex_dtx):
            control.setEnabled(kind == 2)

    def load(self, current):
        try:
            p = json.loads(current) if isinstance(current, str) else current
        except ValueError:
            p = None
        if (not isinstance(p, list) or not p or not all(type(v) is int and 0 <= v <= 510000 for v in p)
                or len(p) != {3: 12, 1: 5, 2: 8}.get(p[0])):
            p = PRESETS[0][1]
        self.kind.setCurrentIndex(self.kind.findData(p[0]))
        o = p if p[0] == 3 and p[1] in (8000,12000,16000,24000,48000) else PRESETS[0][1]
        s = p if p[0] in (1,2) else PRESETS[2][1]
        ms = o[10] * 1000 // o[1]
        for combo, value in ((self.rate, o[1]), (self.channels, o[2]), (self.application, o[3]),
                             (self.frame, ms), (self.vbr, o[8] + o[9] if o[8] else 0),
                             (self.band, s[1]), (self.speex_interval, s[-2]*20)):
            combo.setCurrentIndex(max(0, combo.findData(value)))
        self.intervals()
        self.interval.setCurrentIndex(max(0, self.interval.findData(ms * o[11])))
        self.bits.setValue(o[7])
        self.complexity.setValue(o[4])
        self.fec.setChecked(bool(o[5]))
        self.dtx.setChecked(bool(o[6]))
        self.quality.setValue(s[2])
        self.stereo.setChecked(bool(s[-1]))
        if s[0] == 2:
            self.target.setValue(s[3])
            self.maximum.setValue(s[4])
            self.speex_dtx.setChecked(bool(s[5]))

    def profile(self):
        kind = self.kind.currentData()
        if kind == 3:
            rate, mode = self.rate.currentData(), self.vbr.currentData()
            frame, interval = self.frame.currentData(), self.interval.currentData()
            if self.bits.value() * interval > 9600000:
                raise ValueError("The bitrate exceeds the packet limit. Lower the bitrate or shorten the transmit interval.")
            return [3, rate, self.channels.currentData(), self.application.currentData(), self.complexity.value(),
                    int(self.fec.isChecked()), int(self.dtx.isChecked()), self.bits.value(), int(mode > 0),
                    int(mode == 2), rate * frame // 1000, interval // frame]
        result = [kind, self.band.currentData(), self.quality.value()]
        if kind == 2:
            if self.maximum.value() and self.target.value() > self.maximum.value():
                raise ValueError("Target bitrate cannot exceed maximum bitrate.")
            result.extend([self.target.value(), self.maximum.value(), int(self.speex_dtx.isChecked())])
        return result + [self.speex_interval.currentData() // 20, int(self.stereo.isChecked())]

    def accept(self):
        try:
            self.profile()
        except ValueError as exc:
            QMessageBox.warning(self, "Channel audio codec", str(exc))
            return
        super().accept()


class CodecPicker(QWidget):
    def __init__(self, current=None):
        super().__init__()
        self.current = current
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.combo = QComboBox()
        self.combo.setAccessibleName("Channel audio codec")
        if current is not None:
            self.combo.addItem("Keep current " + str(current))
        for label, profile in PRESETS:
            self.combo.addItem(label, profile)
        self.combo.addItem("No audio codec (voice disabled)", [0])
        layout.addWidget(self.combo)
        self.custom = QPushButton("Customize audio codec…")
        self.custom.clicked.connect(self.edit)
        layout.addWidget(self.custom)
        self.custom_index = self.combo.count()

    def edit(self):
        dialog = CodecDialog(self, self.combo.currentData() or self.current)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            profile = dialog.profile()
            if self.combo.count() > self.custom_index:
                self.combo.removeItem(self.custom_index)
            duration = dialog.interval if profile[0] == 3 else dialog.speex_interval
            self.combo.addItem(f"Custom {dialog.kind.currentText()}, {duration.currentText()}", profile)
            self.combo.setCurrentIndex(self.custom_index)
        self.combo.setFocus()
        dialog.deleteLater()
