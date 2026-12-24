"""Platform-service contracts exercised without real accounts, audio or devices."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from backend.platforms import runtime, credentials
import bearware_store
from bearware_login import WebLogin, WebLoginError


class PlatformTests(unittest.TestCase):
    def test_library_names_and_locations(self):
        root = Path("checkout")
        frozen = root / "installed"
        expected = {
            "windows": ("collider_transport.dll", "collider_dsp.dll"),
            "macos": ("libcollider_transport.dylib", "libcollider_dsp.dylib"),
            "linux": ("libcollider_transport.so", "libcollider_dsp.so"),
            "android": ("libcollider_transport.so", "libcollider_dsp.so"),
        }
        for system, (transport, dsp) in expected.items():
            with self.subTest(system=system):
                if system == "android":
                    self.assertEqual(runtime.shared_library_name("collider_transport", system), transport)
                    with self.assertRaises(ValueError):
                        runtime.native_library_path("collider_transport", root, system=system)
                    continue
                self.assertEqual(runtime.native_library_path("collider_transport", root, system=system),
                                 root / "native/collider_transport/target/release" / transport)
                self.assertEqual(runtime.native_library_path("collider_transport", root, frozen, system), frozen / transport)
                directory = root / "build/dsp"
                if system == "windows":
                    directory /= "Release"
                self.assertEqual(runtime.native_library_path("collider_dsp", root, system=system), directory / dsp)

    def test_profiles_are_separate_and_native(self):
        home = Path(tempfile.gettempdir()) / "fixture"
        name = "ColliderTalk-Independent"
        self.assertEqual(runtime.profile_directory(name, system="windows", environ={"APPDATA": str(home)}, home=home), home / name)
        self.assertEqual(runtime.profile_directory(name, system="macos", environ={}, home=home),
                         home / "Library/Application Support" / name)
        self.assertEqual(runtime.profile_directory(name, system="linux", environ={}, home=home), home / ".config" / name)
        self.assertEqual(runtime.profile_directory(name, system="linux", environ={"XDG_CONFIG_HOME": "relative"}, home=home),
                         home / ".config" / name)
        with self.assertRaises(RuntimeError):
            runtime.profile_directory(name, system="android", environ={}, home=home)
        for system in ("windows", "macos", "linux", "android"):
            self.assertEqual(runtime.profile_directory(name, system=system,
                             environ={"COLLIDERTALK_PROFILE_ROOT": str(home)}, home=home), home / name)

    def test_platform_reader_selection(self):
        from ui import speech
        import prism
        for system, backend in (("windows", prism.BackendId.NVDA), ("macos", prism.BackendId.VOICE_OVER),
                                ("linux", prism.BackendId.ORCA), ("android", prism.BackendId.ANDROID_SCREEN_READER)):
            with self.subTest(system=system), patch.object(speech, "reader_backend", return_value=runtime.reader_backend(system)), \
                    patch.object(speech, "_state", Mock(reader=None)), patch.object(prism, "Context") as context, \
                    patch.dict(os.environ, QT_QPA_PLATFORM="native"):
                reader = context.return_value.create.return_value
                reader.features.is_supported_at_runtime = True
                self.assertTrue(speech.speak("Fixture"))
                context.return_value.create.assert_called_once_with(backend)
                reader.output.assert_called_once_with("Fixture", interrupt=False)
                context.return_value.create_best.assert_not_called()

    def test_keyring_uses_profile_scoped_service_and_no_file_fallback(self):
        with tempfile.TemporaryDirectory() as profile:
            backend = Mock()
            store = {}
            backend.get_password.side_effect = lambda service, user: store.get((service, user))
            backend.set_password.side_effect = lambda service, user, token: store.update({(service, user): token})
            backend.delete_password.side_effect = lambda service, user: store.pop((service, user), None)
            account = WebLogin("fixture", None)
            account._token = "temporary-test-token"
            with patch.object(bearware_store.config, "DATA_DIR", profile), patch.object(bearware_store, "target", return_value="linux"), \
                    patch.object(credentials, "target", return_value="linux"), patch.object(credentials, "_backend", return_value=backend):
                bearware_store.save(account)
                self.assertEqual(bearware_store.load()._token, account._token)
                self.assertFalse((Path(profile) / "weblogin.dpapi").exists())
                self.assertIsNone(credentials.read(Path(profile) / "different"))
                bearware_store.forget()
                self.assertIsNone(bearware_store.load())
                with patch.object(credentials, "_backend", side_effect=RuntimeError("unavailable")):
                    with self.assertRaises(WebLoginError):
                        bearware_store.save(account)
                    self.assertFalse(list(Path(profile).iterdir()))
