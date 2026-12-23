"""Optional Windows interoperability test. Never contacts a saved server."""
import math
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from backend.independent_session import IndependentSession, TransportError
from ui.server_page import ServerPage

DLL = Path(__file__).resolve().parents[1] / "native/collider_transport/target/release/collider_transport.dll"
SERVER = os.getenv("COLLIDER_TEST_SERVER")


@unittest.skipUnless(SERVER, "Set COLLIDER_TEST_SERVER to a local tt5srv.exe for loopback tests")
class Interop(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.temp = Path(tmp)
        (self.temp / "files").mkdir()
        self.password = secrets.token_hex(16)
        # Temporary default user with multi-login and text rights. No UPnP.
        Path(tmp, "test.xml").write_text(f"""<teamtalk version="5.3">
          <general><auto-save>false</auto-save><upnp>false</upnp></general>
          <file-storage><files-root>files</files-root><max-diskusage>10000000</max-diskusage>
          <channel-diskquota>5000000</channel-diskquota></file-storage>
          <users><user><username>tester</username><password>{self.password}</password>
          <user-type>1</user-type><user-rights>12842503</user-rights></user></users>
        </teamtalk>""")
        with socket.socket() as tcp:
            tcp.bind(("127.0.0.1", 0))
            self.port = tcp.getsockname()[1]
        self.server = subprocess.Popen(
            [SERVER, "-nd", "-ip", "127.0.0.1", "-c", "test.xml",
             "-tcpport", str(self.port), "-udpport", str(self.port)],
            cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(self.stop_server)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.assertIsNone(self.server.poll())
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.05)
        self.fail("Local server did not start")

    def stop_server(self):
        self.server.terminate()
        self.server.wait(timeout=5)

    def wait(self, client, target):
        deadline = time.monotonic() + 5
        seen = []
        while time.monotonic() < deadline:
            frame = client.poll()
            if frame:
                name, data = frame
                seen.append(name)
                if name == target:
                    return data
                self.assertNotEqual(name, "error", data)
        self.fail(f"Missing {target}, saw {seen[-20:]}")

    def login(self, nickname):
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", self.port, encrypted=False)
        client.open_voice(self.port)
        client.do_login(nickname, "tester", self.password)
        self.wait(client, "end")
        self.assertTrue(client.channels())
        self.assertTrue(client.join_channel_by_path("/"))
        self.wait(client, "joined")
        self.wait(client, "end")
        return client

    def test_no_plaintext_fallback(self):
        client = self.enterContext(IndependentSession(DLL))
        with self.assertRaises(TransportError):
            client.connect("127.0.0.1", self.port, encrypted=True)

    def test_rejected_login(self):
        client = self.enterContext(IndependentSession(DLL))
        client.connect("127.0.0.1", self.port, encrypted=False)
        client.do_login("Ada", "tester", "deliberately-invalid-test-value")
        error = self.wait(client, "error")
        self.assertIn("number", error)
        self.assertFalse(client.channels())
        self.assertFalse(client.my_channel())

    def test_presence_and_multi_part_text(self):
        a = self.login("Alice")
        b = self.login("Bob")
        self.wait(a, "adduser")
        b.change_nickname("Charlie")
        self.wait(a, "updateuser")
        self.assertEqual(a.get_user(b.user_id)["nickname"], "Charlie")
        b.change_status(1, "Back soon")
        self.wait(a, "updateuser")
        self.assertEqual(a.get_user(b.user_id)["status_message"], "Back soon")
        content = "sample " + "\u03bb" * 550
        b.send_channel_message(content)
        pieces = []
        for _ in range(3):
            message = self.wait(a, "text_message")
            pieces.append(message["message"])
            if not message["more"]:
                break
        self.assertEqual("".join(pieces), content)
        self.assertFalse(message["more"])

    def test_file_round_trip(self):
        client = self.login("Ada")
        src = self.temp / "example file.bin"
        dst = self.temp / "download.bin"
        src.write_bytes(bytes(range(256)) * 256)
        cmd = client.send_file(src)
        self.assertEqual(self.wait(client, "file_complete")["command_id"], cmd)
        self.wait(client, "addfile")
        file, = client.channel_files()
        self.assertEqual(file["name"], src.name)
        client.recv_file(file["file_id"], dst)
        self.wait(client, "file_complete")
        self.assertEqual(src.read_bytes(), dst.read_bytes())
        client.delete_file(file["file_id"])
        self.wait(client, "removefile")
        self.assertFalse(client.channel_files())

    def test_two_way_opus_without_devices(self):
        a = self.login("Ada")
        b = self.login("Sam")
        self.wait(a, "adduser")
        for sender, receiver, frequency in [(a, b, 500), (b, a, 750)]:
            tone = [int(8000 * math.sin(math.tau * frequency * i / 48000)) for i in range(1920)]
            for sequence in range(3):
                sender.send_voice(tone)
                deadline = time.monotonic() + 1
                while not (packet := receiver.receive_voice()) and time.monotonic() < deadline:
                    time.sleep(0.002)
                self.assertIsNotNone(packet)
                self.assertEqual(packet["user_id"], sender.user_id)
                self.assertEqual(packet["sequence"], sequence)
                samples = packet["pcm"]
                self.assertEqual(len(samples), 1920)
                self.assertGreater(max(samples), 1000)
                time.sleep(0.04)
            crossings = sum(x < 0 <= y for x, y in zip(samples, samples[1:]))
            self.assertAlmostEqual(crossings / 0.04, frequency, delta=50)
        a.leave_channel()
        self.wait(a, "left")
        with self.assertRaises(TransportError):
            a.send_voice(tone)

    def test_real_server_and_accessible_chat(self):
        self.assertNotIn("TeamTalk5", sys.modules)
        first = self.login("Ada")
        second = self.login("Sam")
        self.wait(first, "adduser")
        self.assertEqual(len(first.channel_users(first.channel_id)), 2)
        settings = SimpleNamespace(get={}.get, set=lambda *args: None)
        page = ServerPage(SimpleNamespace(client=first, settings_store=settings))
        self.addCleanup(page.close)
        page.my_user_id = first.user_id
        page.current_channel_id = first.channel_id
        page.channel_sidebar.refresh()
        page.voice_grid.refresh()
        page.resize(1450, 820)
        page.show()
        self.app.processEvents()
        self.assertEqual(len(page.voice_grid._tiles), 2)
        view = page.chat_panel.chat_display
        with patch("ui.chat_files_panel.speak_event") as announce:
            for message in ('Hello "Ada"', 'other message'):
                second.send_channel_message(message)
                event = self.wait(first, "text_message")
                self.assertEqual(event["message"], message)
                page.on_text_message(event)
            self.assertEqual(announce.call_count, 2)
        page.focus_chat_history()
        self.assertIs(self.app.focusWidget(), view)
        text = QAccessible.queryAccessibleInterface(view).textInterface()
        end = text.cursorPosition()
        QTest.keyClick(view, Qt.Key_Left)
        self.assertEqual(text.cursorPosition(), end-1)
        QTest.keyClick(view, Qt.Key_Up)
        self.assertLessEqual(text.cursorPosition(), view.toPlainText().index("\n"))
        QTest.keyClick(view, Qt.Key_Right, Qt.ShiftModifier)
        position = text.cursorPosition()
        selection = view.textCursor().selectedText()
        self.assertTrue(selection)
        second.send_channel_message("another message")
        with patch("ui.chat_files_panel.speak_event"):
            page.on_text_message(self.wait(first, "text_message"))
        self.assertEqual(position, text.cursorPosition())
        self.assertEqual(selection, view.textCursor().selectedText())
        first.send_user_message("private", second.user_id)
        event = self.wait(second, "text_message")
        while event["msg_type"] == 2:
            event = self.wait(second, "text_message")
        self.assertEqual(event["message"], "private")
        second.leave_channel()
        self.wait(second, "left")
        self.assertFalse(second.channel_id)
        self.assertNotIn("TeamTalk5", sys.modules)
