"""Portable naming and location conventions; no UI or device access here."""
import os
from pathlib import Path
import sys


def target(platform=None):
    value = sys.platform if platform is None else platform
    if value == "android" or (platform is None and hasattr(sys, "getandroidapilevel")):
        return "android"
    if value == "win32":
        return "windows"
    if value == "darwin":
        return "macos"
    if value.startswith("linux"):
        return "linux"
    raise RuntimeError(f"Unsupported ColliderTalk platform: {value}")


def shared_library_name(stem, system=None):
    system = system or target()
    if system == "windows":
        return f"{stem}.dll"
    if system == "macos":
        return f"lib{stem}.dylib"
    if system in ("linux", "android"):
        return f"lib{stem}.so"
    raise ValueError(f"Unknown library target: {system}")


def native_library_path(stem, project_root, frozen_root=None, system=None):
    system = system or target()
    filename = shared_library_name(stem, system)
    if frozen_root is not None:
        return Path(frozen_root) / filename
    if system == "android":
        raise ValueError("Use the native bridge build with an explicit Android ABI library.")
    root = Path(project_root)
    if stem == "collider_transport":
        return root / "native/collider_transport/target/release" / filename
    if stem == "collider_dsp":
        directory = root / "build/dsp"
        if system == "windows":
            directory /= "Release"
        return directory / filename
    raise ValueError(f"Unknown native component: {stem}")


def profile_directory(name, *, system=None, environ=None, home=None):
    system = system or target()
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    # Explicit, process-scoped root used by developers and isolated tests.
    root = environ.get("COLLIDERTALK_PROFILE_ROOT")
    if root:
        return Path(root) / name
    if system == "windows":
        base = Path(environ.get("APPDATA") or home)
    elif system == "macos":
        base = home / "Library/Application Support"
    elif system == "linux":
        xdg = Path(environ.get("XDG_CONFIG_HOME") or home / ".config")
        base = xdg if xdg.is_absolute() else home / ".config"
    elif system == "android":
        raise RuntimeError("Android must supply the application's private files directory.")
    else:
        raise ValueError(f"Unknown profile target: {system}")
    return base / name


def reader_backend(system=None):
    return {
        "windows": ("NVDA", "NVDA"),
        "macos": ("VOICE_OVER", "VoiceOver"),
        "linux": ("ORCA", "Orca"),
        "android": ("ANDROID_SCREEN_READER", "Android screen reader"),
    }[system or target()]


def server_os_name(system=None):
    return {"windows": "Windows", "macos": "Mac", "linux": "Linux",
            "android": "Android"}[system or target()]
