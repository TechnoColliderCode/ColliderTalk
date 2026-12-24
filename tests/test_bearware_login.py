"""Local WebLogin fixtures. Never send any credentials to an external service."""
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox, QPushButton
import bearware_login as bw
import bearware_store as vault
from store import ServerEntry
from ui.bearware_dialog import BearWareDialog, BearWareSettings
from ui.home_page import AddServerDialog
from ui.main_window import MainWindow


class BearWareLoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.profile = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(vault.config, "DATA_DIR", self.profile))
        for setting, filename in (("SERVERS_FILE", "servers.json"), ("SETTINGS_FILE", "settings.json"),
                                  ("MONITORS_FILE", "monitors.json"), ("AUTH_FILE", "auth.json")):
            self.enterContext(patch.object(vault.config, setting, str(Path(self.profile) / filename)))
        self.https = self.enterContext(patch("bearware_login.http.client.HTTPSConnection"))
        self.response = self.https.return_value.getresponse.return_value
        self.response.status = 200
        self.secret = secrets.token_hex(12) + " +&?#é"
        self.token = secrets.token_hex(16)
        self.auth = (f"<teamtalk><bearware><username>sample</username><token>{self.token}</token>"
                     "</bearware></teamtalk>").encode()
        self.authorized = b"<teamtalk><bearware><username>sample@bearware.dk</username></bearware></teamtalk>"
        self.account = bw.WebLogin("sample", self.secret)
        self.cancel = threading.Event()

    def remember(self):
        self.response.read.return_value = self.auth
        self.account.authenticate(self.cancel)
        vault.save(self.account)

    def test_protected_restart_and_expired_token(self):
        self.remember()
        raw = vault._path().read_bytes()
        self.assertFalse(any(value.encode() in raw for value in ("sample", self.secret, self.token)))
        # A new Python process must be able to read the same DPAPI record offline.
        script = ("import sys; sys.path.insert(0, 'backend'); import bearware_store as v; v.config.DATA_DIR=sys.argv[1]; "
                  "a=v.load(); assert a.remembered and a.username=='sample' and a._token and a._password is None")
        subprocess.run([sys.executable, "-c", script, self.profile], cwd=Path(vault.__file__).resolve().parents[1],
                       check=True, timeout=10)
        self.response.read.return_value = self.authorized
        saved = vault.load()
        self.assertEqual(saved.authorize(secrets.token_hex(32), self.cancel), "sample@bearware.dk")
        self.assertEqual(self.https.call_count, 2)
        self.response.status = 503
        with self.assertRaises(bw.WebLoginError):
            saved.authorize(secrets.token_hex(32), self.cancel)
        self.assertIsNotNone(vault.load())
        self.response.status = 401
        with self.assertRaises(bw.TokenRejected):
            saved.authorize(secrets.token_hex(32), self.cancel)
        self.assertIsNone(vault.load())
        self.assertIsNone(saved._token)

    def test_failed_replacement_and_corrupt_record(self):
        self.remember()
        with patch.object(vault, "_dpapi", side_effect=OSError()):
            with self.assertRaises(bw.WebLoginError):
                vault.save(self.account)
        self.assertTrue(vault.load()._token == self.token)
        vault._path().write_bytes(b"damaged")
        with self.assertRaises(bw.WebLoginError):
            vault.load()
        vault.forget()
        self.assertIsNone(vault.load())

    def test_settings_remember_and_logout(self):
        window = Mock(_web_login=None)
        page = BearWareSettings(window)
        self.addCleanup(page.close)
        page.show()
        self.assertFalse(page.forget.isEnabled())
        self.response.read.return_value = self.auth
        with patch.object(BearWareDialog, "prompt", return_value=self.account), patch.object(
                QMessageBox, "information") as success:
            QTest.keyClick(page.sign_in, Qt.Key.Key_Space)
            success.assert_called_once()
        self.assertTrue(page.forget.isEnabled())
        self.assertIn("sample", page.sign_in.accessibleDescription())
        window._web_login = vault.load()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            page.forget.click()
        self.assertIsNotNone(vault.load())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            page.forget.click()
        self.assertIsNone(vault.load())
        window.navigate_home.assert_called_once()

    def test_cancel_slow_validation_does_not_save(self):
        wait = threading.Event()
        finished = threading.Event()
        def slow(size):
            wait.wait(3)
            finished.set()
            return self.auth
        self.response.read.side_effect = slow
        page = BearWareSettings(Mock())
        self.addCleanup(page.close)
        with patch.object(BearWareDialog, "prompt", return_value=self.account):
            QTimer.singleShot(60, lambda: QApplication.activeModalWidget().reject())
            page.sign_in.click()
        wait.set()
        self.assertTrue(finished.wait(2))
        self.assertIsNone(vault.load())
        self.assertIsNone(self.account._password)

    def test_reconnect_uses_fresh_server_challenge(self):
        first, second = secrets.token_hex(32), secrets.token_hex(32)
        self.response.read.side_effect = [self.auth, self.authorized, self.authorized]
        for access in (first, second):
            self.assertEqual(self.account.authorize(access, self.cancel), "sample@bearware.dk")
            self.assertIsNone(self.account._password)
        calls = self.https.return_value.request.call_args_list
        fields = [parse_qs(urlsplit(call.args[1]).query) for call in calls]
        self.assertEqual([p["action"][0] for p in fields], ["auth", "clientauth", "clientauth"])
        self.assertTrue(fields[0]["password"][0] == self.secret)
        for params, expected in zip(fields[1:], (first, second)):
            self.assertNotIn("password", params)
            self.assertTrue(params["token"][0] == self.token and params["accesstoken"][0] == expected)
        for call in self.https.call_args_list:
            self.assertEqual(call.args[0], "www.bearware.dk")
            self.assertTrue(call.kwargs["context"].check_hostname)
            self.assertEqual(call.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
        self.account.clear()
        self.assertIsNone(self.account._token)

    def test_bad_challenge_no_web_requests(self):
        for access in ("", "not a token", "proserver"):
            with self.assertRaises(bw.WebLoginError):
                self.account.authorize(access, self.cancel)
        self.https.assert_not_called()

    def test_redirect_errors_and_invalid_xml(self):
        self.response.status = 302
        with self.assertRaises(bw.WebLoginError):
            self.account.authorize(secrets.token_hex(32), self.cancel)
        self.assertEqual(self.https.call_count, 1)
        self.response.status = 200
        for data in (b"bad", b"<teamtalk/>", b"<!DOCTYPE teamtalk><teamtalk/>", b"x"*16385):
            self.response.read.return_value = data
            with self.assertRaises(bw.WebLoginError):
                bw.WebLogin("sample", self.secret).authorize(secrets.token_hex(32), self.cancel)
        self.https.return_value.request.side_effect = ssl.SSLError(self.secret)
        with self.assertRaises(bw.WebLoginError) as result:
            bw.WebLogin("sample", self.secret).authorize(secrets.token_hex(32), self.cancel)
        self.assertFalse(self.secret in str(result.exception))

    def test_cancel_before_clientauth(self):
        def read(size):
            self.cancel.set()
            return self.auth
        self.response.read.side_effect = read
        self.assertIsNone(self.account.authorize(secrets.token_hex(32), self.cancel))
        self.assertEqual(self.https.call_count, 1)
        self.assertIsNone(self.account._token)

    def test_no_fallback_to_local_username(self):
        self.response.read.side_effect = [self.auth, self.auth]
        with self.assertRaises(bw.WebLoginError):
            self.account.authorize(secrets.token_hex(32), self.cancel)

    def test_keyboard_and_saved_profile(self):
        from list_sync import ensure_monitor_for_server
        entry = ServerEntry(host="localhost", username="sample@bearware.dk", password=self.secret)
        self.assertFalse(entry.to_dict()["password"])
        self.assertEqual(ensure_monitor_for_server(Mock(), entry), (None, False))
        dialog = BearWareDialog(None, entry)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Password)
        self.assertIn("BearWare.dk", dialog.password.accessibleName())
        self.assertFalse(dialog.submit.isEnabled())
        dialog.username.setText("sample")
        QTest.keyClick(dialog.username, Qt.Key.Key_Tab)
        self.assertTrue(dialog.password.hasFocus())
        dialog.password.setText(self.secret)
        self.assertTrue(dialog.submit.isEnabled())
        QTest.keyClick(dialog.password, Qt.Key.Key_Escape)
        self.assertEqual(dialog.result(), 0)
        self.https.assert_not_called()

    def test_server_editor_weblogin_mode(self):
        with patch("ui.speech.speak"), patch("monitor.MonitorService.start_service"):
            window = MainWindow(independent=True)
        self.addCleanup(window.close)
        window.show()
        entry = ServerEntry(name="Saved server", host="localhost", username="local", password="fixture")
        editor = AddServerDialog(window.home_page, entry)
        editor.show()
        QTest.qWait(20)
        self.addCleanup(editor.close)
        self.assertEqual(editor.user_input.text(), "local")
        self.assertTrue(editor.manual_layout.isRowVisible(editor.user_input))
        editor.web.setFocus()
        QTest.keyClick(editor.web, Qt.Key.Key_Space)
        self.assertTrue(editor.web.isChecked())
        self.assertFalse(editor.manual_layout.isRowVisible(editor.user_input))
        QTest.keyClick(editor.web, Qt.Key.Key_Tab)
        self.assertTrue(editor.web_manage.hasFocus())
        seen = []
        def close_account_dialog():
            dialog = self.app.activeModalWidget()
            settings = dialog.findChild(BearWareSettings)
            seen.append(settings is not None and settings.sign_in.isEnabled())
            dialog.accept()
        QTimer.singleShot(0, close_account_dialog)
        QTest.keyClick(editor.web_manage, Qt.Key.Key_Space)
        self.assertEqual(seen, [True])
        QTest.qWait(20)
        self.assertTrue(editor.web_manage.hasFocus())
        editor._on_save()
        self.assertEqual(editor.result_data["username"], "bearware")
        self.assertEqual(editor.result_data["password"], "")
        updated = ServerEntry(server_id=entry.id, **editor.result_data)
        reopened = AddServerDialog(window.home_page, updated)
        self.addCleanup(reopened.close)
        self.assertTrue(reopened.web.isChecked())
        reopened.web.setChecked(False)
        self.assertTrue(reopened.manual_layout.isRowVisible(reopened.user_input))
        self.assertEqual(reopened.user_input.text(), "")
        self.assertEqual(reopened.pass_input.text(), "")
        with patch.object(window.server_store, "_servers", [updated]):
            window.home_page.refresh_servers()
            buttons = window.home_page.findChildren(QPushButton)
            self.assertFalse(any(button.text() == "BearWare.dk" for button in buttons))
            self.assertTrue(any(button.accessibleName() == "Edit Saved server" for button in buttons))
            servers = window.home_page.server_list
            servers.setCurrentRow(0)
            self.assertIn("BearWare.dk WebLogin", servers.currentItem().data(Qt.ItemDataRole.AccessibleTextRole))
            with patch.object(window.home_page, "_edit_server") as edit:
                QTest.keyClick(servers, Qt.Key.Key_F2)
                edit.assert_called_once_with(updated)

    def test_edit_keeps_linked_monitor_credentials(self):
        from list_sync import sync_server_and_monitor_lists
        from store import ServerStore
        from monitor_store import MonitorStore, MonitorEntry
        servers = ServerStore(str(Path(self.profile) / "servers.json"))
        monitors = MonitorStore(str(Path(self.profile) / "monitors.json"))
        old = ServerEntry(host="localhost", username="local", password="fixture")
        servers.add(old)
        monitor = MonitorEntry.from_server(old)
        monitors.add(monitor)
        servers.update(ServerEntry(server_id=old.id, host=old.host, username="bearware"))
        self.assertEqual(sync_server_and_monitor_lists(servers, monitors),
                         {"monitors_added": 0, "servers_added": 0})
        self.assertEqual(len(servers.servers), 1)
        self.assertEqual(monitors.monitors[0].username, "local")
        self.assertEqual(monitors.monitors[0].password, "fixture")

    def test_saved_foreground_loopback(self):
        self.remember()
        self.account.clear()
        self._foreground_loopback(True)

    def test_foreground_loopback(self):
        self._foreground_loopback(False)

    def _foreground_loopback(self, remembered):
        self.enterContext(patch("PySide6.QtWidgets.QMessageBox.warning"))
        from independent_session import IndependentSession, TransportError
        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_audio.Audio.play"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        self.enterContext(patch.object(IndependentSession, "open_voice", side_effect=TransportError("simulated")))
        self.response.read.side_effect = [self.authorized] if remembered else [self.auth, self.authorized]
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(5)
        observed = []
        done = threading.Event()
        challenge = secrets.token_hex(32)
        def fixture():
            with listener.accept()[0] as conn:
                conn.settimeout(5)
                conn.sendall(f'teamtalk userid=7 usertimeout=60 accesstoken="{challenge}"\r\n'.encode())
                with conn.makefile("rb") as stream:
                    observed.append(stream.readline(2048))
                    conn.sendall(b'begin id=1\r\naccepted username="sample@bearware.dk" usertype=1\r\nok\r\nend id=1\r\n')
                    done.wait(6)
        worker = threading.Thread(target=fixture, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 6)
        self.addCleanup(done.set)
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        window.show()
        entry = ServerEntry(host="127.0.0.1", tcp_port=listener.getsockname()[1], username="bearware")
        dialog = AddServerDialog(window.home_page)
        dialog.host_input.setText(entry.host)
        dialog.pass_input.setText(self.secret)
        dialog.web.setChecked(True)
        dialog.encrypted.setChecked(True)
        self.assertFalse(dialog.pass_input.isEnabled())
        self.assertFalse(dialog.manual_layout.isRowVisible(dialog.user_input))
        self.assertFalse(dialog.manual_layout.isRowVisible(dialog.pass_input))
        self.assertTrue(dialog.manual_layout.isRowVisible(dialog.web_manage))
        self.assertFalse(dialog.pass_input.text())
        dialog._on_save()
        self.assertEqual(dialog.result_data["username"], "bearware")
        self.assertFalse(dialog.result_data["password"])
        self.assertTrue(dialog.result_data["encrypted"])
        with patch.object(window.server_store, "_servers", [entry]), patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.No), patch.object(
                BearWareDialog, "prompt", return_value=None) as prompt:
            window.home_page._refresh_server_list()
            servers = window.home_page.server_list
            servers.setCurrentRow(0)
            QTest.keyClick(servers, Qt.Key.Key_Return)
            self.assertEqual(prompt.call_count, int(not remembered))
        self.assertIsNone(window.client)
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes), patch.object(
                BearWareDialog, "prompt", return_value=self.account) as prompt:
            window.home_page._connect_to(entry)
            self.assertEqual(prompt.call_count, int(not remembered))
        deadline = time.monotonic() + 4
        while window.client and not window.client.logged_in and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(window.client and window.client.logged_in)
        self.assertFalse(window.client.audio.enabled)
        self.assertEqual(entry.username, "bearware")
        self.assertEqual(len(observed), 1)
        self.assertTrue(b'username="sample@bearware.dk"' in observed[0] and b'password=""' in observed[0])
        for value in (challenge, self.token, self.secret):
            self.assertFalse(value.encode() in observed[0])
            self.assertFalse(value in window.server_page.chat_panel.chat_display.toPlainText())
        window.navigate_home()
        self.assertIsNone(self.account._token)
        self.assertEqual(vault.load() is not None, remembered)
