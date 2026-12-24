"""Local WebLogin fixtures. Never send any credentials to an external service."""
import os
from pathlib import Path
import secrets
import socket
import ssl
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit
import bearware_login as bw
from store import ServerEntry
from ui.bearware_dialog import BearWareDialog
from ui.home_page import AddServerDialog
from ui.main_window import MainWindow


class BearWareLoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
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

    def test_foreground_loopback(self):
        self.enterContext(patch("PySide6.QtWidgets.QMessageBox.warning"))
        from independent_session import IndependentSession, TransportError
        self.enterContext(patch("ui.speech.speak"))
        self.enterContext(patch("sounds.play_event"))
        self.enterContext(patch("independent_audio.Audio.play"))
        self.enterContext(patch("independent_client.sound_devices", return_value=([], 0, 0)))
        self.enterContext(patch("monitor.MonitorService.start_service"))
        self.enterContext(patch.object(IndependentSession, "open_voice", side_effect=TransportError("simulated")))
        self.response.read.side_effect = [self.auth, self.authorized]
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
        entry = ServerEntry(host="127.0.0.1", tcp_port=listener.getsockname()[1], username="local")
        dialog = AddServerDialog(window.home_page)
        dialog.host_input.setText(entry.host)
        dialog.pass_input.setText(self.secret)
        dialog.web.setChecked(True)
        dialog.encrypted.setChecked(True)
        self.assertFalse(dialog.pass_input.isEnabled())
        self.assertFalse(dialog.pass_input.text())
        dialog._on_save()
        self.assertEqual(dialog.result_data["username"], "bearware")
        self.assertFalse(dialog.result_data["password"])
        self.assertTrue(dialog.result_data["encrypted"])
        with patch.object(window.server_store, "_servers", [entry]), patch.object(
                BearWareDialog, "prompt", return_value=None) as prompt:
            window.home_page._refresh_server_list()
            servers = window.home_page.server_list
            servers.setCurrentRow(0)
            QTest.keyClick(servers, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
            prompt.assert_called_once()
        self.assertIsNone(window.client)
        with patch.object(BearWareDialog, "prompt", return_value=self.account):
            window.home_page._connect_web(entry)
        deadline = time.monotonic() + 4
        while window.client and not window.client.logged_in and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(window.client and window.client.logged_in)
        self.assertFalse(window.client.audio.enabled)
        self.assertEqual(entry.username, "local")
        self.assertEqual(len(observed), 1)
        self.assertTrue(b'username="sample@bearware.dk"' in observed[0] and b'password=""' in observed[0])
        for value in (challenge, self.token, self.secret):
            self.assertFalse(value.encode() in observed[0])
            self.assertFalse(value in window.server_page.chat_panel.chat_display.toPlainText())
        window.navigate_home()
        self.assertIsNone(self.account._token)
