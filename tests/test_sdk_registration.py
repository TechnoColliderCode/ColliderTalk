"""Test registration results against a stub, without connecting to BearWare."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config


class SDKRegistration(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "bearware.key"
        self.enterContext(patch.object(config, "LICENSE_FILE", self.path))
        self.enterContext(patch.object(config, "SDK_STATUS", ""))
        self.enterContext(patch.dict(os.environ, TT_REG_NAME="", TT_REG_KEY=""))
        self.sdk = Mock()
        self.sdk.getVersion.return_value = "test-version"

    def test_missing_registration(self):
        self.assertIsNone(config.register_sdk(self.sdk))
        self.sdk.setLicense.assert_not_called()
        self.assertIn("No complete registration", config.SDK_STATUS)

    def test_key_file_and_environment_precedence(self):
        self.path.write_text("sample-name\nsample-secret\n", encoding="utf-8-sig")
        self.sdk.setLicense.return_value = True
        os.environ["TT_REG_NAME"] = "env-name"
        self.assertTrue(config.register_sdk(self.sdk))
        self.sdk.setLicense.assert_called_once_with("sample-name", "sample-secret")
        self.assertIn("accepted", config.SDK_STATUS)
        self.assertNotIn("sample-", config.SDK_STATUS)

        os.environ["TT_REG_KEY"] = "env-secret"
        self.sdk.setLicense.return_value = False
        self.assertFalse(config.register_sdk(self.sdk))
        self.sdk.setLicense.assert_called_with("env-name", "env-secret")
        self.assertIn("rejected", config.SDK_STATUS)
        self.assertNotIn("env-", config.SDK_STATUS)

    def test_error_does_not_expose_values(self):
        self.path.write_text("sample-name\nsample-secret\n")
        self.sdk.setLicense.side_effect = RuntimeError("sample-secret")
        self.assertFalse(config.register_sdk(self.sdk))
        self.assertIn("Could not apply", config.SDK_STATUS)
        self.assertNotIn("sample-", config.SDK_STATUS)
