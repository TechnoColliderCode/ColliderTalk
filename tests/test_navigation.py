"""Keyboard and accessibility checks for the server page, without a connection."""

import os
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ui.server_page import ServerPage


class ServerNavigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        settings = SimpleNamespace(get={}.get, set=lambda *args: None)
        client = SimpleNamespace(
            channels=lambda: [dict(channel_id=1, name="Lobby", user_count=2)],
            server_users=lambda: [
                dict(channel_id=1, user_id=1, nickname="Ada", connection_id="a" * 32),
                dict(channel_id=1, user_id=2, nickname="Sam", connection_id="b" * 32),
            ],
        )
        self.users = client.server_users()
        client.channel_users = lambda channel: self.users
        client.get_user = lambda uid: next((user for user in self.users if user["user_id"] == uid), None)
        client.subscription_mask = lambda uid, requested=False: (client.get_user(uid) or {}).get("local_subscriptions", 511)
        self.page = ServerPage(SimpleNamespace(settings_store=settings, client=client))
        self.addCleanup(self.page.close)
        self.page.resize(1450, 820)
        self.page.show()
        self.page.current_channel_id = 1
        self.page.voice_grid.refresh()
        self.app.processEvents()

    def test_pointer_permission_cancel_and_accessible_names(self):
        from ui.desktop_viewer import PointerPermission
        dialog = PointerPermission(self.page, self.users)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        self.assertFalse(dialog.allow.isEnabled())
        combo = QAccessible.queryAccessibleInterface(dialog.people)
        self.assertEqual(combo.role(), QAccessible.Role.ComboBox)
        self.assertIn("60 seconds", dialog.people.accessibleName())
        self.assertIn("60 seconds", combo.text(QAccessible.Text.Description))
        self.assertIn("Ctrl+Shift+F12", combo.text(QAccessible.Text.Description))
        QTest.keyClick(dialog.people, Qt.Key.Key_Down)
        self.assertEqual(dialog.people.currentData(), 1)
        self.assertFalse(dialog.allow.isEnabled())
        self.assertIn("verification", dialog.code.accessibleName())
        dialog.code.setText("ab12 " * 8)
        self.assertTrue(dialog.allow.isEnabled())
        dialog.people.setCurrentIndex(2)
        self.assertEqual(dialog.code.text(), "")
        self.assertFalse(dialog.allow.isEnabled())
        dialog.legacy.setChecked(True)
        self.assertTrue(dialog.allow.isEnabled())
        QTest.keyClick(dialog.people, Qt.Key.Key_Escape)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), 0)

    def test_pointing_verification_focus_and_code_mismatch(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QPushButton
        from ui.desktop_viewer import PointVerification
        from marker_auth import MarkerSigner, MarkerGrant, unpack
        signer = MarkerSigner()
        grant = MarkerGrant(signer.code, 1, 2, 3, 4)
        ok = QPushButton()
        widget = PointVerification(signer, ok)
        self.addCleanup(widget.close)
        widget.show()
        widget.pin.setFocus()
        self.app.processEvents()
        self.assertTrue(widget.public.isReadOnly())
        self.assertIn("viewer", widget.public.accessibleName())
        self.assertFalse(ok.isEnabled())
        self.assertTrue(signer.challenge(unpack(grant.challenge)[1], 1, 2, 3, 4))
        with patch("ui.accessibility.announce") as announce:
            widget.pin.setText("wrong" * 7)
            self.assertFalse(ok.isEnabled())
            self.assertIn("mismatch", announce.call_args.args[0])
            self.assertFalse(widget.legacy.isEnabled())
            widget.pin.setText(grant.identity.code.upper())
            self.assertTrue(ok.isEnabled())
            self.assertTrue(widget.pin.hasFocus())
            self.assertFalse(signer.verified)
            self.assertTrue(signer.end(unpack(grant.end_notice)[1]))
            widget.refresh()
            self.assertFalse(ok.isEnabled())

    def test_keyboard_verify_without_marking(self):
        from PySide6.QtWidgets import QPushButton, QDialog, QVBoxLayout
        from marker_auth import MarkerSigner, MarkerGrant, unpack
        from ui.desktop_viewer import PointVerification
        signer = MarkerSigner()
        grant = MarkerGrant(signer.code, 1, 2, 3, 4)
        self.assertTrue(signer.challenge(unpack(grant.challenge)[1], 1, 2, 3, 4))
        dialog = QDialog(self.page)
        self.addCleanup(dialog.close)
        button = QPushButton("Send pointer")
        widget = PointVerification(signer, button)
        widget.pin.setText(grant.identity.code)
        layout = QVBoxLayout(dialog)
        layout.addWidget(widget)
        layout.addWidget(button)
        dialog.show()
        widget.verify.setFocus()
        self.app.processEvents()
        self.assertTrue(widget.verify.hasFocus())
        QTest.keyClick(widget.verify, Qt.Key.Key_Space)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertTrue(signer.verified)
        self.assertEqual(signer.counter, 0)

    def test_voice_grid_reference_colors(self):
        from ui.style import MAIN_STYLESHEET

        self.page.setStyleSheet(MAIN_STYLESHEET)
        grid = self.page.voice_grid
        self.page.chat_panel.chat_input.setFocus()
        self.app.processEvents()
        image = grid.grab().toImage()
        scale = image.devicePixelRatio()
        self.assertEqual(image.pixelColor(QPoint(10, 10) * scale).name(), "#0d0d0d")
        self.assertEqual(len(grid._tiles), 2)
        for tile in grid._tiles:
            point = tile.mapTo(grid, QPoint(40, 40))
            self.assertEqual(image.pixelColor(point * scale).name(), "#252525")

    def test_files_table_single_tab_stop(self):
        panel = self.page.chat_panel
        panel._switch_tab("Files")
        table = panel.files_table
        for count in (0, 3):
            with self.subTest(files=count):
                panel._files = [dict(file_id=i, name=f"File {i}", size=100, username="Ada")
                                for i in range(count)]
                panel._refresh_files()
                panel.upload_btn.setFocus()
                self.app.processEvents()
                QTest.keyClick(panel.upload_btn, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
                self.assertTrue(table.hasFocus())
                accessible = QAccessible.queryAccessibleInterface(table)
                self.assertEqual(accessible.role(), QAccessible.Role.Table)
                self.assertEqual(accessible.text(QAccessible.Text.Name), "Channel Files")
                if count:
                    table.setCurrentCell(0, 0)
                    QTest.keyClick(table, Qt.Key.Key_Down)
                    self.assertEqual(table.currentRow(), 1)
                    QTest.keyClick(table, Qt.Key.Key_Right)
                    self.assertEqual(table.currentColumn(), 1)
                    QTest.keyClick(table, Qt.Key.Key_Up)
                    self.assertEqual(table.currentRow(), 0)
                    QTest.keyClick(table, Qt.Key.Key_Left)
                    self.assertEqual(table.currentColumn(), 0)
                QTest.keyClick(table, Qt.Key.Key_Tab)
                self.assertTrue(panel.upload_btn.hasFocus())
                QTest.keyClick(panel.upload_btn, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
                self.assertTrue(table.hasFocus())
                QTest.keyClick(table, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
                previous = self.app.focusWidget()
                self.assertIsNot(previous, table)
                QTest.keyClick(previous, Qt.Key.Key_Tab)
                self.assertTrue(table.hasFocus())

    def test_signed_screen_reassembly_and_tamper(self):
        import numpy as np
        from unittest.mock import patch
        from independent_desktop import Viewer, encode
        from marker_auth import MarkerGrant, unpack
        pixels = np.random.default_rng(19).integers(0, 256, (40, 102, 4), dtype=np.uint8)
        view = Viewer()
        parts = encode(pixels, 9, None)
        view.receive(2, 100, parts[0])
        signer = view.signer
        grant = MarkerGrant(signer.code, 1, 2, 3, 9)
        self.assertTrue(signer.challenge(unpack(grant.challenge)[1], 1, 2, 3, 9))
        self.assertTrue(signer.verify_owner(grant.identity.code))
        def sign(stamp, image):
            return unpack(grant.screen(stamp, 102, 40, image.tobytes()))[1]
        proof = sign(100, pixels)
        self.assertFalse(signer.accept_screen(proof[:-1] + bytes([proof[-1] ^ 1])))
        self.assertTrue(signer.accept_screen(proof))
        self.assertFalse(signer.accept_screen(proof))
        for part in reversed(parts[2:]):
            view.receive(2, 100, part)
        self.assertIn("blocked", view.presentation())
        view.receive(2, 100, parts[1])
        self.assertEqual(view.presentation()["data"], pixels.tobytes())
        changed = pixels.copy()
        changed[0, 0, 0] ^= 1
        for part in encode(changed, 9, pixels):
            view.receive(2, 101, part)
        self.assertIn("blocked", view.presentation())
        self.assertTrue(signer.accept_screen(sign(101, pixels)))
        self.assertIn("failed", view.presentation()["blocked"])
        canvas = self.page.desktop_viewer
        with patch("ui.accessibility.announce") as announce:
            canvas.update_frame(view.presentation())
            self.assertIsNone(canvas.canvas._image)
            self.assertIn("failed", canvas.canvas.accessibleName())
            announce.assert_called_once()
        for part in encode(pixels, 9, changed):
            view.receive(2, 102, part)
        self.assertTrue(signer.accept_screen(sign(102, pixels)))
        self.assertFalse(signer.accept_screen(proof))
        self.assertEqual(view.presentation()["data"], pixels.tobytes())
        self.assertIsNone(view.receive(2, 100, parts[0]))
        self.assertEqual(view.timestamp, 102)
        with patch("independent_desktop.time.monotonic", return_value=signer.deadline - 40):
            self.assertIn("blocked", view.presentation())
        other = MarkerGrant(signer.code, 1, 2, 3, 9)
        self.assertFalse(signer.accept_screen(unpack(other.screen(103, 102, 40, pixels.tobytes()))[1]))
        self.assertTrue(signer.end(unpack(grant.end_notice)[1]))
        self.assertFalse(signer.accept_screen(sign(104, pixels)))
        self.assertIn("blocked", view.presentation())

    def test_dense_screen_progress_and_timeout(self):
        import numpy as np
        from collections import deque
        from unittest.mock import Mock, patch
        from independent_desktop import Desktop, Viewer
        client = Mock(my_channel_id=1, my_user_id=2)
        media = SimpleNamespace(client=client, send=deque(), allowed=lambda *_: True, stop_audio=Mock())
        sender = Desktop(media)
        receiver = Viewer()
        picture = np.random.default_rng(44).integers(0, 256, (340, 612, 4), dtype=np.uint8)
        sender.capture = lambda: picture
        with patch("independent_desktop.target", return_value="windows"):
            self.assertTrue(sender.start())
        for step in range(100):
            now = 100 + step * .2
            with patch("independent_desktop.time.monotonic", return_value=now):
                sender.tick(now)
                _, _, _, stamp, batch = media.send.popleft()
                for packet in batch:
                    ack = receiver.receive(2, stamp, packet)
                    sender.receive(dict(user_id=0, kind=13, timestamp=0, body=ack))
                if not sender.pending:
                    break
        self.assertFalse(sender.pending)
        self.assertTrue(sender.session)
        self.assertEqual(receiver.surface.frame()["data"], picture.tobytes())
        sender.tick(now + 6)
        sender.tick(now + 15)
        self.assertFalse(sender.session)
        media.stop_audio.assert_called_once()
        client.notice.assert_called_once()

    def test_delegated_server_settings(self):
        from unittest.mock import Mock
        page = self.page
        main = page.main_window
        main.independent = True
        client = main.client
        client.my_account_info = lambda: dict(user_type=1, user_rights=2048)
        client.get_server_properties = lambda: dict(szServerName="Local", nMaxUsers=30)
        client.begin_list_user_accounts = Mock()
        client.update_server = Mock()
        page._detect_account_admin()
        self.assertFalse(page.is_admin)
        self.assertFalse(page.manage_btn.isHidden())
        page._show_server_management()
        dialog = page.server_management_page
        self.addCleanup(dialog.close)
        self.assertEqual([i for i in range(6) if not dialog.nav_list.item(i).isHidden()], [3])
        client.begin_list_user_accounts.assert_not_called()
        self.assertFalse(dialog.auto_save.isEnabled())
        dialog.info_name.setText("New name")
        dialog._save_server_info()
        client.update_server.assert_called_once_with({"szServerName": "New name"})

    def test_server_privileges_and_saved_preferences(self):
        from unittest.mock import Mock
        from teamtalk_values import SUBSCRIBE_ALL, SUBSCRIBE_USER_MSG
        page = self.page
        main = page.main_window
        main.independent = True
        client = main.client
        client.my_account_info = lambda: dict(user_type=1, user_rights=16)
        page._detect_account_admin()
        self.assertFalse(page.is_admin)
        self.assertTrue(page.chat_panel.global_input.isEnabled())
        client.get_user = lambda uid: self.users[1]
        client.set_user_muted = Mock()
        client.unsubscribe_user = Mock()
        key = page.user_audio_key(self.users[1])
        main.settings_store.get = dict(user_audio={key: {"muted_voice": True}},
            user_subscriptions={key: SUBSCRIBE_ALL ^ SUBSCRIBE_USER_MSG}).get
        page.apply_user_subscriptions(self.users[1])
        client.set_user_muted.assert_not_called()
        client.unsubscribe_user.assert_not_called()
        self.assertTrue(page.accepts_message(dict(from_user_id=2, msg_type=1)))
        self.users[1]["local_subscriptions"] = SUBSCRIBE_ALL ^ SUBSCRIBE_USER_MSG
        page._dm_parts[2] = "unfinished"
        self.assertFalse(page.accepts_message(dict(from_user_id=2, msg_type=1)))
        self.assertFalse(page._dm_parts)
        self.assertTrue(page.accepts_message(dict(from_user_id=2, msg_type=2)))

    def test_mute_menu_reads_current_stream_state_by_user_id(self):
        from unittest.mock import Mock, patch
        from ui.user_actions import UserActions
        page = self.page
        main = page.main_window
        main.independent = True
        client = main.client
        for user in self.users:
            user.update(username="shared", client_name="same client", is_muted=False, is_media_muted=False)
        client.get_user = lambda uid: next((user for user in self.users if user["user_id"] == uid), None)
        client.set_user_muted = Mock(side_effect=lambda uid, muted, stream="voice":
            client.get_user(uid).update({"is_media_muted" if stream == "media" else "is_muted": muted}) or True)
        key = page.user_audio_key(self.users[0])
        main.settings_store.get = dict(user_audio={key: {"muted_voice": True, "muted_media": True}}).get
        main.settings_store.set = Mock()
        page.on_user_update = Mock()
        selected = UserActions(page, self.users[0], page)
        other = UserActions(page, self.users[1], page)
        with patch("ui.user_actions.announce"):
            self.assertFalse(selected._stream_muted("media"))
            selected._set_stream_mute("media", True)
            self.assertTrue(selected._stream_muted("media"))
            self.assertFalse(other._stream_muted("media"))
            self.assertFalse(selected._stream_muted("voice"))
            selected._set_stream_mute("media", False)
            self.assertFalse(selected._stream_muted("media"))
        main.settings_store.set.assert_not_called()

    def test_shared_account_subscription_menu_reads_selected_client(self):
        from unittest.mock import Mock, patch
        from teamtalk_values import SUBSCRIBE_ALL, SUBSCRIBE_MEDIAFILE
        from ui.user_actions import UserActions
        main = self.page.main_window
        main.independent = True
        client = main.client
        for user in self.users:
            user.update(username="shared", local_subscriptions=SUBSCRIBE_ALL)
        client.unsubscribe_user = Mock(side_effect=lambda uid, bit:
            client.get_user(uid).update(local_subscriptions=client.subscription_mask(uid) & ~bit) or True)
        client.subscribe_user = Mock(side_effect=lambda uid, bit:
            client.get_user(uid).update(local_subscriptions=client.subscription_mask(uid) | bit) or True)
        main.settings_store.set = Mock()
        selected = UserActions(self.page, self.users[0], self.page)
        with patch("ui.user_actions.announce"):
            selected._toggle_subscription(SUBSCRIBE_MEDIAFILE, "Media Files", False)
            self.assertFalse(self.page.user_subscriptions(self.users[0]) & SUBSCRIBE_MEDIAFILE)
            self.assertTrue(self.page.user_subscriptions(self.users[1]) & SUBSCRIBE_MEDIAFILE)
            selected._toggle_subscription(SUBSCRIBE_MEDIAFILE, "Media Files", True)
            self.assertTrue(self.page.user_subscriptions(self.users[0]) & SUBSCRIBE_MEDIAFILE)
        client.unsubscribe_user.assert_called_once_with(1, SUBSCRIBE_MEDIAFILE)
        client.subscribe_user.assert_called_once_with(1, SUBSCRIBE_MEDIAFILE)
        main.settings_store.set.assert_not_called()

    def test_moderation_menu_uses_actual_rights(self):
        from ui.user_actions import UserActions
        from ui.accessibility import AccessibleMenu
        page = self.page
        main = page.main_window
        main.independent = True
        def options(mask, operator=False):
            main.client.my_account_info = lambda: dict(user_type=1, user_rights=mask)
            main.client.is_channel_operator = lambda cid: operator and cid == 1
            menu = AccessibleMenu(page)
            UserActions(page, self.users[1], page).build_menu(menu)
            result = {a.text(): a.isEnabled() for a in menu.actions()}
            kick = next(a.menu() for a in menu.actions() if a.text() == "Kick")
            result.update({a.text(): a.isEnabled() for a in kick.actions()})
            return result
        temporary = options(4)
        self.assertFalse(temporary["Select for Move"])
        self.assertFalse(temporary["Transmission Control"])
        self.assertFalse(temporary["Kick From Channel"])
        self.assertEqual(page.moderation_actions(1), {"create"})
        limited = options(32 | 128)
        self.assertTrue(limited["Kick From Server"])
        self.assertTrue(limited["Select for Move"])
        self.assertFalse(limited["Kick and Ban From Server"])
        operator = options(0, True)
        self.assertTrue(operator["Kick From Channel"])
        self.assertTrue(operator["Transmission Control"])
        self.assertFalse(operator["Kick From Server"])

    def test_edit_account_through_modal_confirmation(self):
        import secrets
        from unittest.mock import Mock
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QLineEdit, QMessageBox, QPushButton
        from ui.server_management import ServerSettingsDialog
        from ui.admin_fields import AccountOptions

        page = self.page
        page.is_admin = page.main_window.independent = True
        client = page.main_window.client
        client.create_user_account = Mock()
        client._user_accounts = [dict(username="temporary", user_type=1, user_rights=4096,
                                      cmdflood=(0, 0), opchannels=())]
        dialog = ServerSettingsDialog(page)
        self.addCleanup(dialog.close)
        dialog.show()
        dialog._fill_accounts(client._user_accounts)
        dialog.accounts_table.selectRow(0)

        def submit():
            widget = self.app.activeModalWidget()
            if isinstance(widget, QMessageBox):
                yes = widget.button(QMessageBox.StandardButton.Yes)
                if yes:
                    yes.click()
                else:
                    widget.reject()
            elif widget and (field := widget.findChild(QLineEdit, "accountPassword")):
                field.setText(secrets.token_hex(16))
                options = widget.findChild(AccountOptions)
                options.rights.item(1).setCheckState(Qt.CheckState.Checked)
                next(b for b in widget.findChildren(QPushButton) if b.accessibleName() == "Edit Account").click()

        timer = QTimer(dialog)
        timer.timeout.connect(submit)
        timer.start(25)
        try:
            dialog._edit_account()
        finally:
            timer.stop()
        self.assertEqual(client.create_user_account.call_count, 1)
        self.assertEqual(client.create_user_account.call_args.kwargs["user_rights"], 4098)

    def test_admin_confirmation_and_selected_ban(self):
        from unittest.mock import Mock, patch
        from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox
        from ui.server_management import ServerSettingsDialog
        from ui.user_actions import UserActions
        main = self.page.main_window
        main.independent = True
        client = main.client
        client._ban_scope = 0
        client._bans = [dict(ip_address="127.0.0.1", username=name, ban_types=3, channel_path="")
                        for name in ("first", "second")]
        client.unban_banned_entry = Mock()
        client.create_user_account = Mock()
        client.get_user = lambda uid: self.users[1]
        client.kick_user = Mock()
        client.ban_user = Mock()
        client.create_channel = Mock(return_value=True)
        client.doRemoveChannel = Mock()
        dialog = ServerSettingsDialog(self.page)
        self.addCleanup(dialog.close)
        dialog._fill_bans(client._bans)
        dialog.bans_table.selectRow(1)
        dialog._unban_selected()
        client.unban_banned_entry.assert_called_once_with(client._bans[1])
        client._bans.pop()
        with patch.object(dialog, "_refresh_bans") as refresh, patch("ui.server_management.announce"):
            dialog._unban_selected()
            refresh.assert_called_once()
            self.assertEqual(client.unban_banned_entry.call_count, 1)
        dialog._fill_accounts([])
        def submit(form):
            form.findChild(QLineEdit, "accountUsername").setText("newuser")
            return QDialog.DialogCode.Accepted
        with patch.object(QDialog, "exec", submit), patch("ui.server_management.announce") as announce:
            dialog._add_account()
            client.create_user_account.assert_called_once()
            self.assertEqual(client.create_user_account.call_args.args, ("newuser", "", 1))
            self.assertEqual(client.create_user_account.call_args.kwargs["user_rights"], 0)
            announce.assert_not_called()
        with patch.object(QMessageBox, "information") as info, \
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            UserActions(self.page, self.users[1], dialog)._kick_and_ban(True)
            client.ban_user.assert_called_once_with(2, 1)
            client.kick_user.assert_called_once_with(2, 1)
            info.assert_not_called()
        stale = UserActions(self.page, self.users[1], dialog)
        with patch.object(client, "get_user", return_value=dict(self.users[1], channel_id=2)), \
                patch("ui.user_actions.announce"):
            stale._kick_and_ban(True)
        self.assertEqual(client.kick_user.call_count, 1)
        self.assertEqual(client.ban_user.call_count, 1)
        with patch("ui.channel_sidebar.QInputDialog.getText", return_value=("Room", True)), \
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch("ui.channel_sidebar.announce") as announce:
            self.page.channel_sidebar._create_subchannel(1)
            self.page.channel_sidebar._delete_channel(2)
            client.create_channel.assert_called_once_with("Room", parent_id=1)
            client.doRemoveChannel.assert_called_once_with(2)
            announce.assert_not_called()

    def test_private_history_scope_and_reused_ids(self):
        import tempfile
        from unittest.mock import patch
        from backend import dm_store
        from ui.dm_window import DMWindow
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(dm_store, "_DM_DIR", folder))
        page = self.page
        page.main_window.independent = True
        page.current_server = SimpleNamespace(host="127.0.0.1", tcp_port=1234, encrypted=True)
        client = page.main_window.client
        client.my_account_info = lambda: {"username": "first"}
        names = {2: "second", 3: "second"}
        tokens = {2: "b" * 32, 3: "c" * 32}
        client.get_user = lambda uid: dict(user_id=uid, username=names[uid], nickname="Guest", connection_id=tokens[uid])
        def conversation(uid):
            window = DMWindow(page, uid, "Guest")
            self.addCleanup(window.close)
            return window
        dm_store.append_dm(2, "Legacy", "Unscoped text")
        first = conversation(2)
        self.assertEqual(first.messages, [])
        first.receive_message(2, "Guest", "Scoped text")
        self.assertEqual(conversation(3).messages, [])
        self.assertEqual(conversation(2).history.toPlainText(), "Guest: Scoped text")
        self.assertEqual(len(dm_store.conversations(first.history_scope)), 1)
        from PySide6.QtWidgets import QDialog, QListWidget, QTextEdit
        def inspect_archive(dialog):
            listing = dialog.findChild(QListWidget)
            history = dialog.findChild(QTextEdit)
            self.assertEqual(listing.accessibleName(), "Saved conversations")
            self.assertEqual(history.accessibleName(), "Archived message history")
            self.assertTrue(history.isReadOnly())
            self.assertIn("Scoped text", history.toPlainText())
            self.assertIn("client 2", listing.currentItem().text())
            return QDialog.DialogCode.Rejected
        with patch.object(QDialog, "exec", inspect_archive):
            first._show_history()
        names[2] = "third"
        tokens[2] = "d" * 32
        self.assertEqual(conversation(2).messages, [])
        with patch.object(client, "my_account_info", return_value={"username": "other"}):
            self.assertEqual(conversation(3).messages, [])
        page.current_server.tcp_port += 1
        self.assertEqual(conversation(3).messages, [])
        self.assertEqual(dm_store.load_dm(2)[0]["message"], "Unscoped text")

    def test_monitor_shared_account_and_recycled_id(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock, patch
        from backend.monitor_client import TTClient
        from backend import ttcom_dm_store
        event = Mock()
        client = TTClient({}, event)
        client.sock = Mock()
        for uid in ("2", "3"):
            client._event_loggedin(dict(userid=uid, username="shared", nickname="Guest"), "")
        first, second = (client.users[uid]["connection_id"] for uid in ("2", "3"))
        self.assertNotEqual(first, second)
        client._event_messagedeliver(dict(srcuserid="2", type="1", content="One"), "")
        received = event.call_args.args[1]
        self.assertEqual(received["sender_connection_id"], first)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(ttcom_dm_store, "_FILE", str(Path(folder) / "history.json")))
        ttcom_dm_store.append_message("server", "shared", "Guest", "Old")
        for token, uid, message in ((first, "2", "One"), (second, "3", "Two")):
            ttcom_dm_store.append_message("server", "shared", "Guest", message, connection_id=token, user_id=uid)
        self.assertEqual([m["message"] for m in ttcom_dm_store.load_conversation("server", "shared", first)], ["One"])
        self.assertEqual([m["message"] for m in ttcom_dm_store.load_conversation("server", "shared", second)], ["Two"])
        self.assertEqual(len(ttcom_dm_store.conversations("server", "shared")), 3)
        client._event_loggedout(dict(userid="2"), "")
        client._event_loggedin(dict(userid="2", username="shared", nickname="Guest"), "")
        self.assertFalse(client.send_private_message("2", "Stale", first))
        client.sock.sendall.assert_not_called()
        self.assertTrue(client.send_private_message("3", "Only second", second))
        self.assertIn(b"destuserid=3", client.sock.sendall.call_args.args[0])
        self.assertEqual(received["sender_connection_id"], first)

        from ui.main_window import MainWindow
        self.enterContext(patch("monitor.MonitorService.start_service"))
        window = MainWindow(independent=True)
        self.addCleanup(window.close)
        home = window.home_page
        contacts = [dict(monitor_id="server", monitor_name="Fixture", user_id=uid,
                         username="shared", display_name="Guest", connection_id=token)
                    for uid, token in (("2", first), ("3", second))]
        service = Mock()
        service.has_online_monitor.return_value = True
        service.online_users.side_effect = lambda: list(contacts)
        self.enterContext(patch.object(home, "_monitor_service", return_value=service))
        self.enterContext(patch.object(home, "_announce"))
        home.refresh_ttcom_users()
        home._open_conversation(contacts[0])
        home.chat_input.setText("Draft for first")
        contacts.pop(0)
        home.refresh_ttcom_users()
        self.assertEqual(home._active_conversation["connection_id"], first)
        self.assertFalse(home.chat_input.isEnabled())
        home._send_chat_message()
        service.send_ttcom_dm.assert_not_called()
        home._open_conversation(contacts[0])
        self.assertEqual(home.chat_input.text(), "")
        self.assertTrue(home.chat_input.isEnabled())
        home.chat_input.setText("Only second")
        home._send_chat_message()
        service.send_ttcom_dm.assert_called_once_with("server", "3", "shared", "Guest", "Only second", second)

    def test_shared_account_avatar_and_stale_participant_actions(self):
        import tempfile
        from io import BytesIO
        from PIL import Image
        from unittest.mock import Mock, patch
        from backend import profile
        from ui.user_actions import UserActions
        page = self.page
        page.main_window.independent = True
        client = page.main_window.client
        first, second = self.users
        first.update(username="shared", nickname="Guest")
        second.update(username="shared", nickname="Guest")
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(profile, "AVATARS_DIR", folder))
        paths = []
        for user, color in ((first, "red"), (second, "blue")):
            buffer = BytesIO()
            Image.new("RGB", (192, 192), color).save(buffer, "JPEG")
            self.assertTrue(profile.save_avatar(profile.participant_avatar_key(user), buffer.getvalue()))
            paths.append(profile.avatar_path_for_user(user, True))
        self.assertNotEqual(*paths)
        with Image.open(paths[0]) as red, Image.open(paths[1]) as blue:
            self.assertGreater(red.getpixel((10, 10))[0], 240)
            self.assertGreater(blue.getpixel((10, 10))[2], 240)
        actions = UserActions(page, first, page)
        client.kick_user_from_server = Mock()
        first["connection_id"] = "d" * 32
        self.assertIsNone(profile.avatar_path_for_user(first, True))
        with patch("ui.user_actions.announce"), patch.object(page, "open_dm") as open_dm:
            actions._open_dm()
            actions._kick_from_server()
            open_dm.assert_not_called()
        client.kick_user_from_server.assert_not_called()

    def test_unidentified_private_message_has_no_reply_target(self):
        from unittest.mock import patch
        page = self.page
        page.main_window.independent = True
        page.my_user_id = 1
        with patch("ui.accessibility.speak_event"):
            page._on_dm(dict(from_user_id=99, to_user_id=1, from_username="Guest", message="Private fragment"))
        self.assertNotIn(99, page._dm_windows)
        self.assertEqual(len(page._unidentified_dms), 1)
        window = next(iter(page._unidentified_dms))
        self.addCleanup(window.close)
        self.assertIn("Private fragment", window.history.toPlainText())
        self.assertFalse(window.msg_input.isEnabled())
        self.assertNotIn("Private fragment", page.chat_panel.chat_display.toPlainText())

    def test_synthetic_video_and_desktop_keep_chat_focus(self):
        import subprocess
        import zlib
        from external_media import find_ffmpeg
        from backend.independent_frames import DesktopSurface, vp8_keyframe
        self.users[0]["is_camera_on"] = True
        self.page.voice_grid.refresh()
        self.page.focus_chat_history()
        view = self.page.chat_panel.chat_display
        self.assertIs(self.app.focusWidget(), view)
        red = bytes([0, 0, 255, 255])
        blue = bytes([255, 0, 0, 255])
        pixels = red * 1024 + blue * 1024
        ffmpeg = find_ffmpeg()
        self.assertIsNotNone(ffmpeg)
        video = subprocess.run([ffmpeg, "-v", "error", "-f", "rawvideo",
            "-pix_fmt", "bgra", "-s", "64x32", "-i", "pipe:0", "-frames:v", "1",
            "-c:v", "libvpx", "-pix_fmt", "yuv420p", "-f", "ivf", "pipe:1"],
            input=pixels, capture_output=True, timeout=5, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        tile = self.page.voice_grid._tiles[0]
        tile.set_video_frame(vp8_keyframe(video.stdout[44:]))
        self.assertGreater(tile.video_view._image.pixelColor(10, 3).red(), 230)
        self.assertGreater(tile.video_view._image.pixelColor(10, 27).blue(), 230)
        surface = DesktopSurface(64, 32)
        surface.update(0, 0, 64, 32, zlib.compress(pixels))
        surface.update(5, 5, 3, 3, zlib.compress(blue*9))
        for bad in (zlib.compress(red*10), zlib.compress(red*8), b"truncated"):
            with self.assertRaises(ValueError):
                surface.update(5, 5, 3, 3, bad)
        self.assertEqual(surface.sequence, 2)
        viewer = self.page.desktop_viewer
        viewer.update_frame(surface.frame())
        self.assertEqual(viewer.canvas._image.pixelColor(6, 6).blue(), 255)
        self.assertEqual(viewer.canvas._image.pixelColor(9, 6).red(), 255)
        self.assertIs(self.app.focusWidget(), view)

    def test_people_inside_group_before_controls_and_chat(self):
        sidebar = self.page.channel_sidebar
        sidebar.refresh()
        tree = sidebar.tree
        tree.setFocus()
        channel = tree.topLevelItem(0)
        tree.setCurrentItem(channel)
        for name in ("Ada", "Sam"):
            QTest.keyClick(tree, Qt.Key_Down)
            self.assertIs(tree.currentItem().parent(), channel)
            self.assertIn(name, tree.currentItem().data(0, Qt.AccessibleTextRole))
        sidebar.refresh()
        self.assertIs(tree.currentItem(), channel.child(1))
        grid = self.page.voice_grid
        chat = self.page.chat_panel
        self.assertLess(grid.mapTo(self.page, grid.rect().topRight()).x(),
                        chat.mapTo(self.page, chat.rect().topLeft()).x())
        self.page.leave_btn.setFocus()
        for tile in grid._tiles:
            QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
            self.assertIs(self.app.focusWidget(), tile)
            group = QAccessible.queryAccessibleInterface(tile).parent()
            self.assertEqual(group.role(), QAccessible.Role.Grouping)
            self.assertEqual(group.text(QAccessible.Text.Name), "Voice Channel Grid")
        QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), self.page.control_bar.mic_btn)
        QTest.keyClick(self.app.focusWidget(), Qt.Key_Backtab)
        self.assertIs(self.app.focusWidget(), grid._tiles[-1])
        for _ in range(12):
            QTest.keyClick(self.app.focusWidget(), Qt.Key_Tab)
            if self.app.focusWidget() is chat.tab_buttons["Chat"]:
                break
        self.assertIs(self.app.focusWidget(), chat.tab_buttons["Chat"])

    def test_channel_tree_accessible_items_survive_expand_and_collapse(self):
        client = self.page.main_window.client
        client.channels = lambda: [dict(channel_id=1, name="Lobby", parent_id=0),
                                  dict(channel_id=2, name="Friends", parent_id=1),
                                  dict(channel_id=3, name="Radio", parent_id=1),
                                  dict(channel_id=4, name="Nested", parent_id=2)]
        self.users[:] = [dict(channel_id=2, user_id=1, nickname="Ada"),
                         dict(channel_id=4, user_id=2, nickname="Sam")]
        client.server_users = lambda: self.users
        previous = QAccessible.isActive()
        QAccessible.setActive(True)
        self.addCleanup(QAccessible.setActive, previous)
        sidebar = self.page.channel_sidebar
        sidebar.refresh()
        tree = sidebar.tree
        root = tree.topLevelItem(0)
        friends, radio = root.child(0), root.child(1)
        nested = friends.child(1)
        tree.setFocus()
        tree.setCurrentItem(friends)
        self.app.processEvents()

        def names():
            interface = QAccessible.queryAccessibleInterface(tree)
            visible = []
            for i in range(interface.childCount()):
                child = interface.child(i)
                if child is not None and child.role() == QAccessible.Role.TreeItem:
                    self.assertFalse(child.state().invisible, child.text(QAccessible.Text.Name))
                    self.assertEqual(interface.indexOfChild(child), i)
                    visible.append(child.text(QAccessible.Text.Name).split(",")[0])
            return visible

        def expected(*items):
            return [item.data(0, Qt.ItemDataRole.AccessibleTextRole).split(",")[0] for item in items]

        self.assertEqual(names(), expected(root, friends, radio))
        # Cache the children first, as NVDA does when navigating the branch.
        QTest.keyClick(tree, Qt.Key.Key_Right)
        self.app.processEvents()
        self.assertEqual(names(), expected(root, friends, friends.child(0), nested, radio))
        QTest.keyClick(tree, Qt.Key.Key_Left)
        self.app.processEvents()
        self.assertEqual(names(), expected(root, friends, radio))
        focused = QAccessible.queryAccessibleInterface(tree).focusChild()
        self.assertTrue(focused.state().expandable)
        self.assertFalse(focused.state().expanded)
        del focused
        QTest.keyClick(tree, Qt.Key.Key_Down)
        self.assertIs(tree.currentItem(), radio)
        QTest.keyClick(tree, Qt.Key.Key_Up)
        self.assertIs(tree.currentItem(), friends)
        for _ in range(3):
            QTest.keyClick(tree, Qt.Key.Key_Right)
            self.app.processEvents()
            self.assertEqual(names(), expected(root, friends, friends.child(0), nested, radio))
            QTest.keyClick(tree, Qt.Key.Key_Down)
            self.assertIs(tree.currentItem(), friends.child(0))
            QTest.keyClick(tree, Qt.Key.Key_Down)
            self.assertIs(tree.currentItem(), nested)
            QTest.keyClick(tree, Qt.Key.Key_Right)
            self.app.processEvents()
            self.assertEqual(names(), expected(root, friends, friends.child(0), nested, nested.child(0), radio))
            QTest.keyClick(tree, Qt.Key.Key_Down)
            self.assertIs(tree.currentItem(), nested.child(0))
            # Mouse/programmatic collapse can hide the selected descendant.
            tree.collapseItem(friends)
            self.app.processEvents()
            self.assertEqual(names(), expected(root, friends, radio))
            self.assertIs(tree.currentItem(), friends)
            self.assertEqual(QAccessible.queryAccessibleInterface(tree).focusChild().text(QAccessible.Text.Name),
                             friends.data(0, Qt.ItemDataRole.AccessibleTextRole))
            QTest.keyClick(tree, Qt.Key.Key_Down)
            self.assertIs(tree.currentItem(), radio)
            self.assertEqual(QAccessible.queryAccessibleInterface(tree).focusChild().text(QAccessible.Text.Name),
                             radio.data(0, Qt.ItemDataRole.AccessibleTextRole))
            QTest.keyClick(tree, Qt.Key.Key_Up)
            self.assertIs(tree.currentItem(), friends)
            tree.collapseItem(nested)
            self.app.processEvents()
            sidebar.refresh()
            self.assertIs(tree.currentItem(), friends)

    def test_tiles_keep_focus_when_members_change(self):
        grid = self.page.voice_grid
        first, second = grid._tiles
        first.setFocus()
        QTest.keyClick(first, Qt.Key_Right)
        self.assertIs(self.app.focusWidget(), second)
        self.users[1]["is_talking"] = True
        grid.refresh_talking()
        self.assertIs(self.app.focusWidget(), second)
        self.users.insert(0, dict(user_id=3, nickname="Aaron", is_camera_on=True))
        grid.refresh()
        self.assertEqual(self.app.focusWidget().user["user_id"], 2)
        QTest.keyClick(self.app.focusWidget(), Qt.Key_Backtab)
        self.assertEqual(self.app.focusWidget().user["user_id"], 1)
        self.users.clear()
        grid.refresh()
        self.assertIs(self.app.focusWidget(), self.page.channel_sidebar.tree)
        self.page.leave_btn.setFocus()
        QTest.keyClick(self.page.leave_btn, Qt.Key_Tab)
        self.assertIs(self.app.focusWidget(), self.page.control_bar.mic_btn)

    def test_chat_caret_and_selection_survive_incoming_messages(self):
        panel = self.page.chat_panel
        view = panel.chat_display

        def append(text):
            panel._append_entry_to_display(view, dict(kind="system", text=text))

        append("abc")
        append("def")
        panel._switch_tab("Logs")
        panel.hide()
        self.page.focus_chat_history()
        self.assertIs(self.app.focusWidget(), view)
        interface = QAccessible.queryAccessibleInterface(view)
        self.assertTrue(interface.state().readOnly)
        text = interface.textInterface()
        self.assertEqual(text.cursorPosition(), 7)
        append("ghi")
        self.assertEqual(text.cursorPosition(), 7)
        for key, position in [(Qt.Key_Left, 6), (Qt.Key_Up, 2),
                              (Qt.Key_Right, 3), (Qt.Key_Down, 7)]:
            QTest.keyClick(view, key)
            self.assertEqual(text.cursorPosition(), position)
        QTest.keyClick(view, Qt.Key_Left, Qt.ShiftModifier)
        scroll = view.verticalScrollBar().value()
        for _ in range(80):
            append("another event")
        self.assertEqual(view.textCursor().selectedText(), "f")
        self.assertEqual(view.verticalScrollBar().value(), scroll)
        QTest.keyClick(view, Qt.Key_Tab)
        self.assertFalse(view.hasFocus())
