"""Qt audio notification adapter for macOS and Linux desktop clients."""
from PySide6.QtCore import QObject, Qt, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer


class QtNotifications(QObject):
    _play_requested = Signal(str)
    _stop_requested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.output = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.output)
        self._play_requested.connect(self._play, Qt.ConnectionType.QueuedConnection)
        self._stop_requested.connect(self.player.stop, Qt.ConnectionType.QueuedConnection)

    def play(self, path, _name):
        self._play_requested.emit(path)

    def stop_all(self):
        self._stop_requested.emit()

    @Slot(str)
    def _play(self, path):
        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()
