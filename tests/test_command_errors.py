"""Simulated server errors and keyboard-accessible error dialog tests."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from PySide6.QtCore import Qt
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from command_errors import describe
from independent_session import IndependentSession
from independent_client import IndependentClient
from ui.main_window import MainWindow


class ServerErrors(unittest.TestCase):
    def test_known_and_unknown_codes(self):
        self.assertIn("disk quota", describe("2008", upload=True))
        self.assertIn("TeamTalk error 2008", describe(2008))
        self.assertIn("permission", describe(2006))
        self.assertIn("file sharing", describe(3013).lower())
        self.assertIn("server detail", describe(9999, "server detail"))
        self.assertNotIn("quota", describe(9999))
        self.assertNotIn("quota", describe(None))
        self.assertIn("Retry upload", describe(3009, upload=True))
        self.assertNotIn("Retry upload", describe(3009, upload=False))

    def test_registration_errors_keep_context_and_do_not_repeat(self):
        for code, upload in ((2008, True), (2006, False), (3009, True), (9999, False)):
            with self.subTest(code=code, upload=upload):
                session = IndependentSession.__new__(IndependentSession)
                session._transfer = None
                session._pending = {7: {"upload": upload, "remote": "example.dat"}}
                session._block_id = None
                session._request = Mock(side_effect=[
                    {"event": "begin", "fields": {"id": "7"}},
                    {"event": "error", "fields": {"number": str(code), "message": "Server detail"}},
                    {"event": "end", "fields": {"id": "7"}},
                ])
                session.poll()
                event, data = session.poll()
                self.assertEqual(event, "transfer_failed")
                self.assertEqual(data["inbound"], not upload)
                self.assertEqual(data["remote_name"], "example.dat")
                self.assertIn(str(code), data["reason"])
                self.assertIn("Server detail", data["reason"])
                self.assertEqual(data["retry_upload"], code == 3009 and upload)
                self.assertEqual(session.poll()[0], "end")

    def test_ordinary_server_message_is_retained(self):
        session = IndependentSession.__new__(IndependentSession)
        session._transfer = None
        session._pending = {}
        session._block_id = 4
        session._request = Mock(return_value={"event": "error", "fields": {
            "number": "2006", "message": "Permission denied"}})
        event, data = session.poll()
        self.assertEqual(event, "error")
        self.assertEqual(data["command_id"], 4)
        self.assertEqual(data["message"], "Permission denied")

    def test_transfer_failure_dispatches_one_dialog_event(self):
        client = IndependentClient.__new__(IndependentClient)
        panel = SimpleNamespace(update_transfer=Mock())
        client.window = SimpleNamespace(server_page=SimpleNamespace(chat_panel=panel))
        client.handle = Mock()
        client.notice = Mock()
        error = dict(command_id=7, reason=describe(2008), inbound=False,
                     remote_name="example.dat", number=2008)
        client._dispatch("transfer_failed", error)
        panel.update_transfer.assert_called_once_with("transfer_failed", error)
        client.handle.assert_called_once()
        event = client.handle.call_args.args[0]
        self.assertEqual(event["_name"], "server_command_error")
        self.assertEqual(event["title"], "Upload failed")
        self.assertIn("disk quota", event["reason"])
        self.assertIn("example.dat", event["reason"])
        client.notice.assert_not_called()


class ErrorDialogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_quota_dialog_is_modal_and_deduplicated(self):
        class Host(QWidget):
            _queue_server_error = MainWindow._queue_server_error
            _show_next_server_error = MainWindow._show_next_server_error

            def __init__(self):
                super().__init__()
                self._server_error_dialog = None
                self._server_error_key = None
                self._server_errors = []
                self._log_event = Mock()

        host = Host()
        self.addCleanup(host.close)
        host.show()
        error = {"title": "Upload failed", "reason": describe(2008), "command_id": 7}
        host._queue_server_error(error)
        dialog = host._server_error_dialog
        self.app.processEvents()
        self.assertTrue(dialog.isModal())
        self.assertEqual(dialog.accessibleName(), "Upload failed")
        self.assertIn("disk quota", dialog.accessibleDescription())
        self.assertIn("2008", dialog.text())
        self.assertEqual(dialog.focusWidget(), dialog.button(QMessageBox.StandardButton.Ok))
        host._queue_server_error(error)
        self.assertFalse(host._server_errors)
        self.assertEqual(host._log_event.call_count, 1)
        QTest.keyClick(dialog.button(QMessageBox.StandardButton.Ok), Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertIsNone(host._server_error_dialog)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
