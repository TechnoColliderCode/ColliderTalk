"""Qt screen capture adapter. Wayland opens the system ScreenCast chooser."""
from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QMediaCaptureSession, QScreenCapture, QVideoSink


class ScreenSource(QObject):
    def __init__(self):
        super().__init__()
        self.session = QMediaCaptureSession(self)
        self.capture = QScreenCapture(self)
        self.sink = QVideoSink(self)
        self.session.setScreenCapture(self.capture)
        self.session.setVideoSink(self.sink)
        self.capture.setMaximumFrameRate(10)
        self.capture.errorOccurred.connect(self._error)
        self.capture.activeChanged.connect(self._active)
        self.sink.videoFrameChanged.connect(self._frame)
        self.image = None
        self.error = None
        self.started = False
        self.closed = False

    def start(self):
        self.capture.start()

    def _active(self, active):
        if active:
            self.started = True
        elif self.started and not self.closed:
            self.error = "The operating system ended screen capture."
            self.image = None

    def _error(self, _code, message):
        if not self.closed:
            self.error = message or "Screen capture permission was denied or capture is unavailable."
            self.image = None

    def _frame(self, frame):
        if self.closed or self.error:
            return
        image = frame.toImage()
        if not image.isNull():
            self.image = image.scaled(612, 340, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB32)

    def stop(self):
        self.closed = True
        self.image = None
        self.capture.stop()
        self.session.setScreenCapture(None)
        self.session.setVideoSink(None)
        self.deleteLater()
