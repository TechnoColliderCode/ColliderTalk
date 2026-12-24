"""Transient credentials for a foreground BearWare.dk connection."""
from queue import SimpleQueue
from threading import Event, Thread

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

import bearware_store
from bearware_login import WebLogin, WebLoginError


class BearWareDialog(QDialog):
    def __init__(self, parent, entry):
        super().__init__(parent)
        self.setWindowTitle("Sign in with BearWare.dk")
        self.setMinimumWidth(440)
        form = QFormLayout(self)
        if entry is None:
            self.setWindowTitle("Sign in and remember BearWare.dk")
            prompt = ("Your password goes to BearWare.dk over HTTPS. Windows protects your saved "
                      "username and token for this Windows user. Your password is never saved.")
        else:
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


def _validate_account(account, cancelled, result):
    try:
        if account.authenticate(cancelled):
            result.put("")
    except WebLoginError as exc:
        result.put(str(exc))
    except Exception:
        result.put("Could not validate the BearWare.dk account.")
    finally:
        if cancelled.is_set():
            account.clear()


class BearWareSettings(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        title = QLabel("BearWare.dk WebLogin")
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(title)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        info = QLabel("Remember one account for WebLogin servers across restarts. "
                      "Choose WebLogin when adding or editing a server. If no account is remembered, connecting prompts for a one-time sign-in. "
                      "Ordinary server accounts and background monitors stay separate.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.sign_in = QPushButton("Sign in and &remember this account")
        self.sign_in.clicked.connect(self.setup_account)
        self.forget = QPushButton("Sign &out and forget this account")
        self.forget.clicked.connect(self.logout)
        layout.addWidget(self.sign_in)
        layout.addWidget(self.forget)
        layout.addStretch()
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self):
        try:
            saved = bearware_store.load()
            status = "No account remembered."
            if saved:
                status = f"Remembered BearWare.dk account: {saved.username}"
                saved.clear()
            self.forget.setEnabled(saved is not None)
        except WebLoginError as exc:
            status = str(exc)
            self.forget.setEnabled(True)
        self.status.setText(status)
        self.sign_in.setAccessibleDescription(status)

    def setup_account(self):
        account = BearWareDialog.prompt(self, None)
        if not account:
            return
        progress = QDialog(self)
        progress.setWindowTitle("Signing in to BearWare.dk")
        layout = QVBoxLayout(progress)
        layout.addWidget(QLabel("Checking your account with BearWare.dk…"))
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(progress.reject)
        layout.addWidget(cancel)
        result, cancelled = SimpleQueue(), Event()
        timer = QTimer(progress)
        timer.timeout.connect(lambda: progress.accept() if not result.empty() else None)
        Thread(target=_validate_account, args=(account, cancelled, result), daemon=True).start()
        timer.start(50)
        try:
            if progress.exec() != QDialog.DialogCode.Accepted or result.empty():
                return
            error = result.get()
            if error:
                raise WebLoginError(error)
            bearware_store.save(account)
            self.refresh()
            QMessageBox.information(self, "BearWare.dk", "Account validated and remembered for future connections.")
        except WebLoginError as exc:
            QMessageBox.warning(self, "BearWare.dk sign-in failed", str(exc))
        finally:
            cancelled.set()
            timer.stop()
            progress.deleteLater()
            account.clear()
            self.sign_in.setFocus()

    def logout(self):
        active = getattr(self.window._web_login, "remembered", False)
        message = "Remove the saved BearWare.dk sign-in from this Windows profile?"
        if active:
            message += " This also disconnects the current WebLogin session."
        if QMessageBox.question(self, "Sign out of BearWare.dk", message,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            bearware_store.forget()
        except WebLoginError as exc:
            QMessageBox.warning(self, "Sign out failed", str(exc))
            return
        self.refresh()
        if active:
            self.window.navigate_home()
        else:
            self.sign_in.setFocus()
        self.window._announce("BearWare.dk account forgotten.")
