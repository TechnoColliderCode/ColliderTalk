"""Accessible controls for the independent server settings dialogs."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QScrollArea


# Bit order follows UserRight and ServerLogEvent in the TeamTalk API.
RIGHTS = (
    "Multiple logins", "View all users", "Create temporary channels", "Modify channels",
    "Broadcast messages", "Kick users", "Ban users", "Move users", "Assign channel operators",
    "Upload files", "Download files", "Update server properties", "Transmit voice",
    "Transmit video", "Share desktop", "Send desktop input", "Stream media audio",
    "Stream media video", "Lock nickname", "Lock status", "Record voice",
    "View hidden channels", "Send private messages", "Send channel messages",
)
LOG_EVENTS = (
    "Connect", "Disconnect", "Log in", "Log out", "Login failure", "Timeout", "Kick", "Ban",
    "Unban", "User update", "Join channel", "Leave channel", "Move user", "Private messages",
    "Custom messages", "Channel messages", "Broadcasts", "Create channel", "Update channel",
    "Remove channel", "Upload file", "Download file", "Delete file", "Update server",
    "Save configuration",
)
LIMITS = {
    "nUserTimeout": "User timeout (seconds)",
    "nMaxLoginAttempts": "Maximum login attempts",
    "nMaxLoginsPerIPAddress": "Maximum logins per IP address",
    "nLoginDelayMSec": "Login delay (ms)",
    "nMaxVoiceTxPerSecond": "Voice (bytes/s)",
    "nMaxVideoCaptureTxPerSecond": "Video (bytes/s)",
    "nMaxMediaFileTxPerSecond": "Media (bytes/s)",
    "nMaxDesktopTxPerSecond": "Desktop (bytes/s)",
    "nMaxTotalTxPerSecond": "Total output (bytes/s)",
}


class FlagList(QListWidget):
    def __init__(self, name, labels, value=0):
        super().__init__()
        self.setAccessibleName(name)
        self.setAccessibleDescription("Use Up and Down to review options and Space to toggle.")
        self.setMinimumHeight(128)
        self.setMaximumHeight(170)
        for label in labels:
            QListWidgetItem(label, self)
        self.load(value)
        self.setCurrentRow(0)

    def load(self, value):
        self.extra = value & ~((1 << self.count()) - 1)
        for i in range(self.count()):
            checked = bool(value & (1 << i))
            self.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def value(self):
        return self.extra | sum(1 << i for i in range(self.count())
                                if self.item(i).checkState() == Qt.CheckState.Checked)


def scrollable(widget):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    area.setWidget(widget)
    return area
