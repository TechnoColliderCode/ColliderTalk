"""Desktop-sharing confirmation and audio source selection without physical capture."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from ui.control_bar import ControlBar
from ui.desktop_audio_dialog import DesktopAudioShareDialog


class DesktopShareFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.addCleanup(self.window.close)
        self.window.independent = True
        self.settings = {}
        self.window.settings_store = SimpleNamespace(get=self.settings.get, set=self.settings.__setitem__)
        self.client = self.window.client = Mock()
        self.client.my_channel.return_value = 7
        self.client.start_desktop_share.return_value = True
        self.client.start_desktop_audio_share.return_value = True
        self.page = SimpleNamespace(main_window=self.window, on_own_share_changed=Mock())
        self.bar = ControlBar(self.page)
        self.addCleanup(self.bar.close)
        self.bar.show()
        self.app.processEvents()
        self.apps = self.enterContext(patch("ui.desktop_audio_dialog.list_audio_apps",
            return_value=[{"pid": 42, "title": "Player"}, {"pid": 43, "title": "Browser"}]))
        self.enterContext(patch("ui.desktop_audio_dialog.target", return_value="windows"))

    def test_portal_screen_waits_for_permission_and_stops_on_revocation(self):
        from collections import deque
        import time
        from PySide6.QtGui import QImage
        from independent_desktop import Desktop

        source = Mock(image=None, error=None)
        media = Mock()
        media.allowed.return_value = True
        media.send = deque()
        desktop = Desktop(media)
        with patch("independent_desktop.target", return_value="linux"), \
                patch("backend.platforms.qt_screen.ScreenSource", return_value=source):
            self.assertTrue(desktop.start())
            source.start.assert_called_once()
            desktop.tick(time.monotonic())
            self.assertFalse(media.send)
            source.image = QImage(102, 40, QImage.Format.Format_RGB32)
            source.image.fill(0xFF123456)
            desktop.tick(time.monotonic())
            self.assertTrue(desktop.pending)
            self.assertEqual(media.send[-1][2], 11)
            source.error = "Permission revoked"
            desktop.tick(time.monotonic() + 1)
            self.assertFalse(desktop.session)
            self.assertFalse(desktop.pending)
            source.stop.assert_called_once()
            self.assertEqual(media.send[-1][2], 15)

    def test_portal_does_not_start_audio_before_first_approved_frame(self):
        from independent_media import Media
        import time
        client = Mock(my_channel_id=7)
        client.audio.mixer.samples = 960
        media = Media(client)
        media.allowed = Mock(return_value=True)
        media.desktop.session = 1
        media.desktop.source = Mock(image=None, error=None)
        with patch("independent_media.target", return_value="linux"), \
                patch("backend.platforms.linux_audio.LinuxAudioCapture") as factory:
            factory.return_value.error = None
            factory.return_value.is_running.return_value = True
            factory.return_value.ready.is_set.return_value = False
            self.assertTrue(media.start_audio(1, "application", 42, False))
            media.expire(time.monotonic())
            factory.assert_not_called()
            media.desktop.source.image = object()
            media.expire(time.monotonic())
            factory.assert_called_once_with("application", 42, False)
            self.assertIsNone(media.pending_desktop_audio)
            media.stop_audio()
            factory.return_value.stop.assert_called_once()

    def share(self, choose):
        observed = []
        errors = []
        def interact():
            dialog = self.app.activeModalWidget()
            try:
                if not isinstance(dialog, DesktopAudioShareDialog):
                    if dialog:
                        dialog.reject()
                    observed.append("wrong dialog")
                    return
                observed.append(dialog)
                choose(dialog)
            except BaseException as exc:
                errors.append(exc)
            finally:
                if dialog and dialog.isVisible():
                    dialog.reject()
        QTimer.singleShot(0, interact)
        QTest.keyClick(self.bar.share_btn, Qt.Key.Key_Space)
        if errors:
            raise errors[0]
        self.assertEqual(len(observed), 1)
        self.assertIsInstance(observed[0], DesktopAudioShareDialog)

    def test_default_entire_desktop_and_exclusion(self):
        options = []
        def choose(dialog):
            options.append(dialog.options())
            options.append(QAccessible.queryAccessibleInterface(dialog.exclude_cb).state().checked)
            options.append(dialog.ok_btn.accessibleName())
            QTest.qWait(20)
            self.assertTrue(dialog.entire_radio.hasFocus())
            QTest.keyClick(dialog.entire_radio, Qt.Key.Key_Tab)
            self.assertTrue(dialog.exclude_cb.hasFocus())
            QTest.keyClick(dialog.exclude_cb, Qt.Key.Key_Space)
            self.assertFalse(dialog.exclude_cb.isChecked())
            QTest.keyClick(dialog.exclude_cb, Qt.Key.Key_Space)
            self.assertTrue(dialog.exclude_cb.isChecked())
            dialog.accept()
        self.share(choose)
        self.assertEqual(options, [{"mode": "desktop", "target_pid": None, "exclude_screen_reader": True},
                                   True, "Share screen and selected audio"])
        self.client.start_desktop_share.assert_called_once_with()
        self.client.start_desktop_audio_share.assert_called_once_with(volume=1.0, mode="desktop",
                                                target_pid=None, exclude_screen_reader=True)
        self.page.on_own_share_changed.assert_called_once_with(True)
        self.assertTrue(self.bar.share_btn.isChecked())

    def test_single_application_and_screen_only(self):
        def choose(dialog):
            dialog.single_radio.setFocus()
            QTest.keyClick(dialog.single_radio, Qt.Key.Key_Space)
            self.assertTrue(dialog.app_combo.isEnabled())
            dialog.app_combo.setCurrentIndex(1)
            self.assertFalse(dialog.exclude_cb.isEnabled())
            dialog.accept()
        self.share(choose)
        self.client.start_desktop_audio_share.assert_called_once_with(volume=1.0, mode="application",
                                                target_pid=43, exclude_screen_reader=False)
        QTest.keyClick(self.bar.share_btn, Qt.Key.Key_Space)
        self.client.stop_desktop_audio_share.assert_called_once_with()
        self.client.stop_desktop_share.assert_called_once_with()
        self.client.start_desktop_audio_share.reset_mock()
        self.settings["independent_desktop_audio_default"] = False
        def screen_only(dialog):
            self.assertTrue(dialog.silent.isChecked())
            dialog.accept()
        self.share(screen_only)
        self.client.start_desktop_audio_share.assert_not_called()
        self.assertTrue(self.bar.share_btn.isChecked())

    def test_cancel_and_changed_channel_never_capture(self):
        self.share(lambda dialog: dialog.reject())
        self.client.start_desktop_share.assert_not_called()
        self.assertFalse(self.bar.share_btn.isChecked())
        def different_channel(dialog):
            self.client.my_channel.return_value = 8
            dialog.accept()
        self.share(different_channel)
        self.client.start_desktop_share.assert_not_called()
        self.client.start_desktop_audio_share.assert_not_called()
        self.assertFalse(self.bar.share_btn.isChecked())

    def test_disappearing_application_does_not_switch_sources(self):
        results = []
        def choose(dialog):
            dialog.single_radio.setChecked(True)
            dialog.app_combo.setCurrentIndex(1)
            self.apps.return_value = [{"pid": 42, "title": "Player"}]
            dialog.accept()
            results.append(dialog.isVisible())
            results.append(dialog.app_combo.currentData())
        self.share(choose)
        self.assertEqual(results, [True, None])
        self.client.start_desktop_share.assert_not_called()
        self.client.start_desktop_audio_share.assert_not_called()


    def test_unavailable_platform_offers_screen_only(self):
        with patch("ui.desktop_audio_dialog.target", return_value="macos"), \
                patch("backend.platforms.macos_audio.available", return_value=False):
            def choose(dialog):
                self.assertTrue(dialog.silent.isChecked())
                self.assertFalse(dialog.entire_radio.isEnabled())
                self.assertFalse(dialog.single_radio.isEnabled())
                dialog.accept()
            self.share(choose)
        self.client.start_desktop_share.assert_called_once_with()
        self.client.start_desktop_audio_share.assert_not_called()

    def test_linux_requires_explicit_consent_to_unfiltered_audio(self):
        with patch("ui.desktop_audio_dialog.target", return_value="linux"), \
                patch("backend.platforms.linux_audio.available", return_value=True), \
                patch("backend.platforms.linux_audio.exclusion_available", return_value=False), \
                patch("backend.platforms.linux_audio.application_available", return_value=False):
            def choose(dialog):
                self.assertTrue(dialog.silent.isChecked())
                self.assertTrue(dialog.exclude_cb.isChecked())
                dialog.entire_radio.setChecked(True)
                self.assertFalse(dialog.ok_btn.isEnabled())
                dialog.exclude_cb.setChecked(False)
                self.assertTrue(dialog.ok_btn.isEnabled())
                dialog.accept()
            self.share(choose)
        self.client.start_desktop_audio_share.assert_called_once_with(volume=1.0, mode="desktop",
                target_pid=None, exclude_screen_reader=False)

    def test_protected_desktop_audio_is_default_on_supported_unix(self):
        for system in ("linux", "macos"):
            with self.subTest(system=system), patch("ui.desktop_audio_dialog.target", return_value=system), \
                    patch(f"backend.platforms.{system}_audio.available", return_value=True), \
                    patch(f"backend.platforms.{system}_audio.exclusion_available", return_value=True), \
                    patch(f"backend.platforms.{system}_audio.list_audio_apps", return_value=[]):
                if self.bar.share_btn.isChecked():
                    QTest.keyClick(self.bar.share_btn, Qt.Key.Key_Space)
                self.client.start_desktop_audio_share.reset_mock()
                def choose(dialog):
                    self.assertTrue(dialog.entire_radio.isChecked())
                    self.assertTrue(dialog.exclude_cb.isChecked())
                    self.assertTrue(dialog.ok_btn.isEnabled())
                    dialog.accept()
                self.share(choose)
                self.client.start_desktop_audio_share.assert_called_once_with(volume=1.0, mode="desktop",
                        target_pid=None, exclude_screen_reader=True)
