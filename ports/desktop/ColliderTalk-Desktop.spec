"""Local macOS/Linux evaluation bundle; release dependency audit remains separate."""
from pathlib import Path
import sys

root = Path(SPECPATH).parents[1]
sys.path.insert(0, str(root))
from backend.platforms.runtime import native_library_path, target

system = target()
if system not in ("macos", "linux"):
    raise ValueError("Use the Windows independent installer build for Windows.")

name = "ColliderTalk-Independent"
backend = root / "backend"
binaries = [(str(native_library_path(stem, root)), ".") for stem in ("collider_transport", "collider_dsp")]
if system == "macos":
    binaries.append((str(root / "build/macos_audio/collider_macos_audio"), "backend"))
    from PyInstaller.utils.hooks.qt import pyside6_library_info
    permission_plugins = pyside6_library_info.collect_plugins("permissions")
    for device in ("camera", "microphone"):
        matches = [(source, destination) for source, destination in permission_plugins
                   if device in Path(source).name.lower()]
        if not matches:
            raise RuntimeError(f"Missing Qt macOS {device} permission plugin")
        binaries.extend(matches)

datas = [(str(backend / "sounds"), "backend/sounds"),
         (str(backend / "sound_schemes"), "backend/sound_schemes")]
hidden = ["keyring.backends.macOS"] if system == "macos" else ["keyring.backends.SecretService"]
a = Analysis([str(root / "independent.py")], pathex=[str(root), str(backend)],
             binaries=binaries, datas=datas, hiddenimports=hidden,
             hookspath=[str(root / "installer/hooks")],
             excludes=["imageio_ffmpeg", "tkinter", "PIL.ImageTk", "TeamTalk5", "backend.TeamTalk5",
                       "teamtalk_client", "backend.teamtalk_client", "media_bot.runtime", "media_bot.client"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name=name, upx=False)
if system == "macos":
    app = BUNDLE(coll, name=name + ".app", bundle_identifier="org.collidertalk.desktop.development",
        info_plist={"NSMicrophoneUsageDescription": "Transmit voice after you unmute in a TeamTalk channel.",
                    "NSCameraUsageDescription": "Share video after you explicitly enable the camera.",
                    "NSAudioCaptureUsageDescription": "Share the playback audio source you selected.",
                    "NSHighResolutionCapable": True})
