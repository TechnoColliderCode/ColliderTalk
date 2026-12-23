"""Accessible controls for the independent server settings dialogs."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QListWidget, QListWidgetItem, QScrollArea, QWidget,
                               QFormLayout, QLineEdit, QSpinBox)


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

class AccountOptions(QWidget):
    def __init__(self, account, client):
        super().__init__()
        form = QFormLayout(self)
        self.rights = FlagList("Account permissions", RIGHTS, account.get("user_rights", 0))
        form.addRow("Permissions", self.rights)
        self.inputs = {}
        for key, label in (("note", "Account note"), ("initchan", "Initial channel path")):
            field = QLineEdit(account.get(key, ""))
            field.setAccessibleName(label)
            form.addRow(label, field)
            self.inputs[key] = field
        limits = account.get("cmdflood") or (0, 0)
        for key, label, value in (
            ("userdata", "User data", account.get("userdata", 0)),
            ("audiocodeclimit", "Codec limit (bits/s)", account.get("audiocodeclimit", 0)),
            ("commands", "Maximum commands", limits[0]),
            ("interval", "Command interval (ms)", limits[1]),
        ):
            field = QSpinBox()
            field.setRange(-2147483648 if key == "userdata" else 0, 2147483647)
            field.setAccessibleName(label)
            field.setValue(value)
            form.addRow(label, field)
            self.inputs[key] = field
        selected = account.get("opchannels", ())
        rooms = {room["channel_id"]: client.channel_path(room["channel_id"])
                 for room in client.channels() if room.get("permanent")}
        for cid in selected:
            rooms.setdefault(cid, f"Channel {cid} (unavailable)")
        self.ids = list(rooms)
        self.rooms = FlagList("Automatic operator channels", rooms.values(),
                              sum(1 << i for i, cid in enumerate(self.ids) if cid in selected))
        form.addRow("Automatic operator", self.rooms)

    def values(self):
        options = {k: field.text() if isinstance(field, QLineEdit) else field.value()
                   for k, field in self.inputs.items()}
        count, interval = options.pop("commands"), options.pop("interval")
        if bool(count) != bool(interval):
            raise ValueError("Set both command limits or leave both at zero.")
        mask = self.rooms.value()
        channels = [cid for i, cid in enumerate(self.ids) if mask & (1 << i)]
        if len(channels) > 16:
            raise ValueError("Select at most 16 automatic operator channels.")
        return dict(options, user_rights=self.rights.value(), cmdflood=[count, interval], opchannels=channels)

def request_ban(parent, page, channel_id=0):
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    client = page.main_window.client
    scope = client.channel_path(channel_id) if channel_id else "entire server"
    if not scope:
        return False
    title = f"Add ban ({scope})"
    mode, ok = QInputDialog.getItem(parent, title, "Ban by", ["Username", "IP address"], 0, False)
    if not ok:
        return False
    value, ok = QInputDialog.getText(parent, title, mode)
    if not ok or not value.strip():
        return False
    answer = QMessageBox.question(parent, title, f"Ban {mode.lower()} {value.strip()} from {scope}?",
                                  QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                  QMessageBox.StandardButton.No)
    if answer != QMessageBox.StandardButton.Yes or client is not page.main_window.client:
        return False
    if channel_id and client.channel_path(channel_id) != scope:
        QMessageBox.warning(parent, title, "Channel changed. Reopen the ban list.")
        return False
    try:
        key = "username" if mode == "Username" else "ip_address"
        return client.add_ban(channel_id=channel_id, **{key: value})
    except ValueError as exc:
        QMessageBox.warning(parent, title, str(exc))
        return False
