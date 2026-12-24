"""ScreenCaptureKit audio adapter for macOS development builds."""
import json
import os
from pathlib import Path
import subprocess
import sys

from .pcm_capture import ProcessAudioCapture


def executable():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return root / ("backend/collider_macos_audio" if getattr(sys, "frozen", False)
                   else "build/macos_audio/collider_macos_audio")


def available():
    path = executable()
    return path.is_file() and os.access(path, os.X_OK)


def exclusion_available():
    if not available():
        return False
    try:
        capabilities = json.loads(subprocess.check_output([str(executable()), "capabilities"],
                                                          stderr=subprocess.DEVNULL, timeout=2))
        return isinstance(capabilities, dict) and capabilities.get("exclusion") is True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def list_audio_apps():
    if not available():
        return []
    result = json.loads(subprocess.check_output([str(executable()), "list"],
                                               stderr=subprocess.DEVNULL, timeout=2))
    return result if isinstance(result, list) else []


def capture_commands(mode, target_pid, exclude_screen_reader):
    if not available():
        raise RuntimeError("Build the macOS ScreenCaptureKit audio helper first.")
    if mode == "desktop" and not exclude_screen_reader:
        return [[str(executable()), "capture", "default"]]
    if mode == "desktop" and exclude_screen_reader:
        if not exclusion_available():
            raise RuntimeError("Screen-reader exclusion requires macOS 14.2 or later and process audio capture support.")
        return [[str(executable()), "capture", "protected"]]
    if mode == "application" and target_pid and int(target_pid) in {int(app["pid"]) for app in list_audio_apps()}:
        return [[str(executable()), "application", str(int(target_pid))]]
    raise RuntimeError("Choose an available application or explicitly allow unfiltered playback audio.")


class MacAudioCapture(ProcessAudioCapture):
    def __init__(self, mode, target_pid, exclude_screen_reader):
        super().__init__(lambda: capture_commands(mode, target_pid, exclude_screen_reader),
                         ended_message="macOS could not continue the selected audio capture. Check screen or system audio recording permission.")
