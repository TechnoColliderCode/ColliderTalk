"""Transient credentials for a foreground BearWare.dk connection."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit

from bearware_login import WebLogin


class BearWareDialog(QDialog):
    def __init__(self, parent, entry):
        super().__init__(parent)
        self.setWindowTitle("Sign in with BearWare.dk")
        self.setMinimumWidth(440)
        form = QFormLayout(self)
        target = f"{entry.host}:{entry.tcp_port}"
        prompt = (f"Connect to {target} using BearWare.dk. Your password goes to BearWare.dk over HTTPS. "
                  "ColliderTalk keeps the login token in memory for this connection and reconnects.")
        if not entry.encrypted:
            prompt += " The TeamTalk connection itself is unencrypted."
        info = QLabel()
        info.setTextFormat(Qt.TextFormat.PlainText)
        info.setText(prompt)
        info.setWordWrap(True)
        form.addRow(info)
        self.username = QLineEdit()
        self.username.setAccessibleName("BearWare.dk username")
        self.username.setAccessibleDescription(prompt)
        self.username.setMaxLength(255)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setAccessibleName("BearWare.dk password")
        self.password.setAccessibleDescription("Used for sign-in only. Never saved in a server profile.")
        form.addRow("&Username", self.username)
        form.addRow("&Password", self.password)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.submit = buttons.addButton("&Sign in", QDialogButtonBox.ButtonRole.AcceptRole)
        self.submit.setDefault(True)
        self.submit.setEnabled(False)
        self.username.textChanged.connect(self._validate)
        self.password.textChanged.connect(self._validate)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.username.setFocus()

    def _validate(self):
        self.submit.setEnabled(bool(self.username.text().strip() and self.password.text()))

    @classmethod
    def prompt(cls, window, entry):
        dialog = cls(window, entry)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.submit.isEnabled():
                return WebLogin(dialog.username.text(), dialog.password.text())
        finally:
            dialog.password.clear()
            dialog.deleteLater()
