"""PulseAudio/PipeWire-Pulse playback monitoring without changing system routes."""
import json
import os
import shutil
import subprocess
import time

from .pcm_capture import ProcessAudioCapture
from .linux_reader_audio import playback_identity


def available():
    return bool(shutil.which("pactl") and shutil.which("parec"))


def _server_info(timeout=1):
    if not available():
        return {}
    try:
        info = json.loads(subprocess.check_output(["pactl", "--format=json", "info"],
                                                  stderr=subprocess.DEVNULL, timeout=timeout))
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def application_available(timeout=1):
    name = str(_server_info(timeout).get("server_name", "")).casefold()
    return name == "pulseaudio" or name.startswith("pulseaudio (on pipewire ")


def exclusion_available(timeout=1):
    info = _server_info(timeout)
    name = str(info.get("server_name", "")).casefold()
    local = info.get("is_local")
    return (name == "pulseaudio" or name.startswith("pulseaudio (on pipewire ")) and (
        local is True or str(local).casefold() == "yes" or
        str(info.get("server_string", "")).startswith(("/", "unix:")))


def _list(kind, timeout=1):
    raw = subprocess.check_output(["pactl", "--format=json", "list", kind],
                                  stderr=subprocess.DEVNULL, timeout=timeout)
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


class PlaybackStreamPending(RuntimeError):
    """The audio server has advertised a stream but has not linked its output."""


def _stream_command(stream, sinks, sources):
    sink = next((item for item in sinks if str(item.get("index")) == str(stream.get("sink"))), None)
    if sink is None or stream.get("index") is None:
        raise PlaybackStreamPending("The selected application playback stream is not linked to an output.")
    base = ["parec", "--raw", "--format=s16le", "--rate=48000", "--channels=2", "--latency-msec=40"]
    return base + [f"--device={_monitor(sink, sources)}", f"--monitor-stream={int(stream['index'])}"]


def protected_commands():
    """Only attach to attributable, non-reader streams on a local sound server."""
    if not exclusion_available(timeout=3):
        raise RuntimeError("Screen-reader exclusion requires a supported local audio server.")
    streams = _list("sink-inputs", timeout=3)
    sinks, sources = _list("sinks", timeout=3), _list("sources", timeout=3)
    commands = {}
    for stream in streams:
        identity = playback_identity(stream)
        if identity is None:
            continue
        try:
            command = _stream_command(stream, sinks, sources)
        except PlaybackStreamPending:
            # PipeWire may publish streams before their graph links exist.
            # Omit the unlinked stream until the next verified inventory.
            continue
        key = identity, int(stream["index"]), str(stream.get("client")), tuple(command)
        commands[key] = command
    if len(commands) > 32:
        raise RuntimeError("Too many playback streams to isolate safely.")
    return commands


def capture_commands(mode, target_pid, exclude_screen_reader):
    if not available():
        raise RuntimeError("Install the PulseAudio playback monitoring tools.")
    if mode == "desktop" and exclude_screen_reader:
        return list(protected_commands().values())
    base = ["parec", "--raw", "--format=s16le", "--rate=48000", "--channels=2", "--latency-msec=40"]
    if mode == "desktop":
        sinks, sources = _list("sinks", timeout=3), _list("sources", timeout=3)
        default = subprocess.check_output(["pactl", "get-default-sink"], stderr=subprocess.DEVNULL,
                                          timeout=3).decode().strip()
        sink = next((item for item in sinks if item.get("name") == default), None)
        if not sink:
            raise RuntimeError("The default playback output disappeared.")
        return [base + [f"--device={_monitor(sink, sources)}"]]
    if mode != "application" or not target_pid or target_pid == os.getpid():
        raise RuntimeError("Select an application with an active playback stream.")
    if not application_available(timeout=3):
        raise RuntimeError("This audio service has not been verified for isolated application monitoring.")
    deadline = time.monotonic() + 2
    while True:
        selected = [stream for stream in _list("sink-inputs", timeout=3)
                    if str(stream.get("properties", {}).get("application.process.id")) == str(target_pid)]
        if not selected or len(selected) > 16:
            raise RuntimeError("No supported playback streams remain for the selected application.")
        sinks, sources = _list("sinks", timeout=3), _list("sources", timeout=3)
        try:
            return [_stream_command(stream, sinks, sources) for stream in selected]
        except PlaybackStreamPending:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.1)


class LinuxAudioCapture(ProcessAudioCapture):
    def __init__(self, mode, target_pid, exclude_screen_reader):
        if mode == "desktop" and exclude_screen_reader:
            super().__init__(protected_commands, refresh_seconds=.5)
        else:
            super().__init__(lambda: capture_commands(mode, target_pid, exclude_screen_reader))
