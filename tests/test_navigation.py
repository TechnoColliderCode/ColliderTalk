"""Keyboard and accessibility checks for the server page, without a connection."""

import os
from types import SimpleNamespace
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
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
                dict(channel_id=1, user_id=1, nickname="Ada"),
                dict(channel_id=1, user_id=2, nickname="Sam"),
            ],
        )
        self.users = client.server_users()
        client.channel_users = lambda channel: self.users
        self.page = ServerPage(SimpleNamespace(settings_store=settings, client=client))
        self.addCleanup(self.page.close)
        self.page.resize(1450, 820)
        self.page.show()
        self.page.current_channel_id = 1
        self.page.voice_grid.refresh()
        self.app.processEvents()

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
