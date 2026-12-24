import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from ui.channel_codec import CodecPicker, CodecDialog, PRESETS


class CodecEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_transport_profiles_round_trip(self):
        for profile in [p for _, p in PRESETS] + [
                [3,16000,1,2048,8,0,0,24000,0,0,320,3],
                [3,48000,2,2049,10,1,0,64000,1,1,960,2],
                [2,0,4,8000,16000,1,2,0], [1,2,8,3,1]]:
            dialog = CodecDialog(None, str(profile))
            self.assertEqual(dialog.profile(), profile)
            dialog.close()

    def test_limits_and_frame_counts(self):
        d = CodecDialog(None, None)
        self.addCleanup(d.close)
        d.bits.setValue(510000)
        with self.assertRaises(ValueError):
            d.profile()
        d.frame.setCurrentIndex(d.frame.findData(60))
        self.assertEqual([d.interval.itemData(i) for i in range(d.interval.count())], [60, 120])
        d.kind.setCurrentIndex(2)
        d.target.setValue(16000)
        d.maximum.setValue(8000)
        with self.assertRaises(ValueError):
            d.profile()
        d.kind.setCurrentIndex(1)
        self.assertFalse(d.target.isEnabled())
        self.assertEqual(d.profile(), [1,1,6,2,0])

    def test_keyboard_cancel_and_focus(self):
        picker = CodecPicker("[1,1,6,2,0]")
        self.addCleanup(picker.close)
        picker.show()
        self.app.processEvents()
        self.assertIn("codec", picker.combo.accessibleName())
        with patch.object(CodecDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            QTest.keyClick(picker.custom, Qt.Key.Key_Space)
        self.assertTrue(picker.combo.hasFocus())
        self.assertIsNone(picker.combo.currentData())
        with patch.object(CodecDialog, "exec", return_value=QDialog.DialogCode.Accepted):
            QTest.keyClick(picker.custom, Qt.Key.Key_Space)
        self.assertEqual(picker.combo.currentData(), [1,1,6,2,0])
