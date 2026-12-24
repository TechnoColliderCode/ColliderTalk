"""PulseAudio/PipeWire-Pulse playback monitoring without changing system routes."""
import json
import os
import shutil
import subprocess

from .pcm_capture import ProcessAudioCapture


def available():
    return bool(shutil.which("pactl") and shutil.which("parec"))


def application_available():
    if not available():
        return False
    try:
        info = json.loads(subprocess.check_output(["pactl", "--format=json", "info"],
                                                  stderr=subprocess.DEVNULL, timeout=1))
        return str(info.get("server_name", "")).casefold() == "pulseaudio"
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _list(kind):
    raw = subprocess.check_output(["pactl", "--format=json", "list", kind],
                                  stderr=subprocess.DEVNULL, timeout=1)
    result = json.loads(raw)
    if not isinstance(result, list):
        raise ValueError("Invalid playback source inventory")
    return result


def list_audio_apps():
    if not application_available():
        return []
    found = {}
    for stream in _list("sink-inputs"):
        properties = stream.get("properties", {})
        try:
            pid = int(properties.get("application.process.id", 0))
        except (ValueError, TypeError):
            continue
        if pid > 0 and pid != os.getpid():
            found[pid] = {"pid": pid, "title": properties.get("application.name") or
                          properties.get("application.process.binary") or f"Process {pid}"}
    return list(found.values())


def _monitor(sink, sources):
    # Only a source explicitly named as this sink's monitor is accepted.
    index = sink.get("monitor_source")
    name = sink.get("monitor_source_name")
    for source in sources:
        if ((index is not None and (str(source.get("index")) == str(index) or source.get("name") == index)) or
                (name and source.get("name") == name)):
            if source.get("name") and (str(source.get("monitor_of_sink")) in (str(sink.get("index")), sink.get("name")) or
                                       source["name"] == sink.get("name", "") + ".monitor"):
                return source["name"]
    raise RuntimeError("No verified playback monitor is available for the selected output.")


def capture_commands(mode, target_pid, exclude_screen_reader):
    if not available():
        raise RuntimeError("Install the PulseAudio playback monitoring tools.")
    if mode == "desktop" and exclude_screen_reader:
        raise RuntimeError("This audio service cannot reliably exclude the screen reader. Choose an application.")
    sinks = _list("sinks")
    sources = _list("sources")
    base = ["parec", "--raw", "--format=s16le", "--rate=48000", "--channels=2", "--latency-msec=40"]
    if mode == "desktop":
        default = subprocess.check_output(["pactl", "get-default-sink"], stderr=subprocess.DEVNULL,
                                          timeout=1).decode().strip()
        sink = next((item for item in sinks if item.get("name") == default), None)
        if not sink:
            raise RuntimeError("The default playback output disappeared.")
        return [base + [f"--device={_monitor(sink, sources)}"]]
    if mode != "application" or not target_pid or target_pid == os.getpid():
        raise RuntimeError("Select an application with an active playback stream.")
    if not application_available():
        raise RuntimeError("This audio service has not been verified for isolated application monitoring.")
    commands = []
    for stream in _list("sink-inputs"):
        if str(stream.get("properties", {}).get("application.process.id")) != str(target_pid):
            continue
        sink = next((item for item in sinks if str(item.get("index")) == str(stream.get("sink"))), None)
        if sink is None or stream.get("index") is None:
            raise RuntimeError("The selected application playback stream disappeared.")
        commands.append(base + [f"--device={_monitor(sink, sources)}", f"--monitor-stream={int(stream['index'])}"])
    if not commands or len(commands) > 16:
        raise RuntimeError("No supported playback streams remain for the selected application.")
    return commands


class LinuxAudioCapture(ProcessAudioCapture):
    def __init__(self, mode, target_pid, exclude_screen_reader):
        super().__init__(lambda: capture_commands(mode, target_pid, exclude_screen_reader))
