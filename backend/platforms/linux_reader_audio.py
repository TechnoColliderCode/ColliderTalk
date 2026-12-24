"""Recognize local Orca and speech-dispatcher playback process trees."""
import os
from pathlib import Path
import re
import socket


_READER = re.compile(r"(?:^|[^a-z0-9])(?:orca|fenrir|brltty|yasr|emacspeak|speakup|espeak(?:-ng|up)?|"
                     r"speech[-_ ]?dispatcher(?:d)?|speechd(?:-up)?|spd-say|sd_[a-z0-9_-]+|"
                     r"festival|flite|rhvoice|pico2wave|svox[-_]pico)(?:$|[^a-z0-9])", re.IGNORECASE)


def is_reader_name(value):
    return bool(_READER.search(str(value or "")))


def _process(pid):
    folder = Path("/proc") / str(int(pid))
    owner = folder.stat().st_uid
    stat = (folder / "stat").read_text()
    end = stat.rindex(")")
    fields = stat[end + 2:].split()
    executable = os.readlink(folder / "exe")
    names = [stat[stat.index("(") + 1:end], executable]
    # Orca can run as a Python script. Inspect the program/script names only.
    if Path(executable).name.startswith(("python", "pypy")):
        with (folder / "cmdline").open("rb") as stream:
            arguments = stream.read(4096).split(b"\0", 3)
        names.extend(os.fsdecode(value) for value in arguments[:2])
        if len(arguments) >= 3 and arguments[1] == b"-m":
            names.append(os.fsdecode(arguments[2]))
    return owner, int(fields[1]), int(fields[19]), names


def _owner(pid):
    return (Path("/proc") / str(pid)).stat().st_uid


def playback_identity(stream, own_pid=None):
    """Return a stable identity for a non-reader local process, or None.

    Missing identities never enter the protected desktop mix. Application labels
    help identify reader streams but do not establish a trusted local PID.
    """
    own_pid = os.getpid() if own_pid is None else own_pid
    properties = stream.get("properties", {})
    host = properties.get("application.process.host")
    if host and str(host).casefold() != socket.gethostname().casefold():
        return None
    machine = properties.get("application.process.machine_id")
    if machine:
        try:
            if str(machine).strip() != Path("/etc/machine-id").read_text().strip():
                return None
        except OSError:
            return None
    try:
        pid = int(properties.get("application.process.id", 0))
    except (TypeError, ValueError):
        return None
    if pid <= 1 or any(is_reader_name(properties.get(name)) for name in (
            "application.name", "application.process.binary", "application.id", "media.name")):
        return None
    first = pid
    owner_uid = os.getuid()
    started = None
    visited = set()
    try:
        while pid > 1 and pid not in visited and len(visited) < 32:
            visited.add(pid)
            if pid == own_pid:
                return None
            # A system-owned ancestor cannot be a local same-user playback
            # process. Stop at the session boundary after inspecting our chain.
            owner = _owner(pid)
            if owner != owner_uid:
                return (first, started) if started is not None else None
            _, parent, start, names = _process(pid)
            if any(is_reader_name(value) for value in names):
                return None
            if started is None:
                started = start
            pid = parent
        if pid <= 1 and started is not None:
            return first, started
    except (OSError, ValueError, IndexError):
        pass
    return None
