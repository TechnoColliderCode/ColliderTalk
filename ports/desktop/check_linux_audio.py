"""Qualify isolated playback and reader exclusion with disposable null sinks."""
from pathlib import Path
import argparse
from collections import deque
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.platforms.linux_audio import LinuxAudioCapture, list_audio_apps, exclusion_available


def protected_capture_child():
    """Capture in a separate process, as ColliderTalk does relative to players."""
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    capture = LinuxAudioCapture("desktop", None, True)
    def output(pcm, *_):
        sys.stdout.buffer.write(pcm)
        sys.stdout.buffer.flush()
    capture.start(output)
    try:
        while capture.is_running() and not stopped.wait(.05):
            pass
        if capture.error and not stopped.is_set():
            raise RuntimeError(capture.error)
    finally:
        capture.stop()


class FixtureProtectedCapture:
    def __init__(self, blocks):
        self.process = subprocess.Popen([sys.executable, __file__, "--protected-capture"], stdout=subprocess.PIPE)
        self.reader = threading.Thread(target=self._read, args=(blocks,), daemon=True)
        self.reader.start()

    def _read(self, blocks):
        while True:
            data = self.process.stdout.read(3840)
            if len(data) != 3840:
                return
            blocks.append(data)

    @property
    def error(self):
        return "Protected capture fixture ended unexpectedly" if self.process.poll() is not None else None

    def is_running(self):
        return self.process.poll() is None

    def stop(self):
        if self.is_running():
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
                raise RuntimeError("Protected capture fixture did not shut down cleanly")
        self.reader.join(1)
        self.process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipewire", action="store_true")
    parser.add_argument("--protected-capture", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.protected_capture:
        protected_capture_child()
        return
    if sys.platform != "linux":
        raise SystemExit("This fixture requires Linux PulseAudio tools.")
    with tempfile.TemporaryDirectory(prefix="collider-pulse-") as folder:
        # No hardware modules, host audio routing, or shared server socket.
        runtime = Path(folder)
        socket = runtime / ("pulse/native" if args.pipewire else "native")
        os.environ["PULSE_RUNTIME_PATH"] = folder
        os.environ["PULSE_STATE_PATH"] = folder
        os.environ["PULSE_SERVER"] = "unix:" + str(socket)
        servers = []
        players = []
        capture = None
        stop = threading.Event()
        try:
            def launch(command, **kwargs):
                return subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
            if args.pipewire:
                os.environ["XDG_RUNTIME_DIR"] = folder
                os.environ["PIPEWIRE_RUNTIME_DIR"] = folder
                os.environ["PIPEWIRE_REMOTE"] = "pipewire-0"
                os.environ["PULSE_RUNTIME_PATH"] = str(runtime / "pulse")
                servers.append(launch(["pipewire"]))
                servers.append(launch(["pipewire-pulse"]))
                servers.append(launch(["dbus-run-session", "--", "wireplumber"]))
            else:
                servers.append(launch(["pulseaudio", "-n", "--daemonize=no", "--use-pid-file=no",
                    "--exit-idle-time=-1", "--log-level=error",
                    "-L", f"module-native-protocol-unix socket={socket} auth-anonymous=1",
                    "-L", "module-null-sink sink_name=collider_fixture"]))
            end = time.monotonic() + 10
            while not socket.exists() and time.monotonic() < end:
                if any(server.poll() is not None for server in servers):
                    raise RuntimeError("Disposable audio server failed to start")
                time.sleep(.05)
            assert socket.exists()
            if args.pipewire:
                subprocess.run(["pactl", "load-module", "module-null-sink", "sink_name=collider_fixture"],
                               check=True, timeout=10, stdout=subprocess.DEVNULL)
            assert exclusion_available(), "Isolated local server did not establish protected capture capability"

            def play(process, value):
                block = np.full(1920, value, dtype="<i2").tobytes()
                try:
                    while not stop.is_set():
                        process.stdin.write(block)
                        process.stdin.flush()
                        stop.wait(.02)
                except (BrokenPipeError, OSError, ValueError):
                    pass

            def player(value, name):
                process = launch(["pacat", "--playback", "--raw", "--rate=48000", "--channels=2",
                    "--format=s16le", "--device=collider_fixture", "--latency-msec=40", f"--client-name={name}"],
                    stdin=subprocess.PIPE)
                players.append(process)
                threading.Thread(target=play, args=(process, value), daemon=True).start()
                return process

            def wait_players(*selected):
                end = time.monotonic() + 8
                while time.monotonic() < end:
                    try:
                        if {p.pid for p in selected} <= {app["pid"] for app in list_audio_apps()}:
                            return
                    except subprocess.TimeoutExpired:
                        pass
                    time.sleep(.1)
                raise RuntimeError("Synthetic players did not appear in the isolated audio inventory")

            blocks = deque(maxlen=200)

            def values_for(seconds):
                values = []
                end = time.monotonic() + seconds
                while time.monotonic() < end:
                    if capture.error:
                        raise RuntimeError(capture.error)
                    try:
                        block = blocks.popleft()
                    except IndexError:
                        time.sleep(.02)
                        continue
                    values.append(float(np.frombuffer(block, "<i2").mean()))
                return values

            speech = player(-6000, "Orca Speech Dispatcher fixture")
            music = player(5000, "ColliderTalk normal playback fixture")
            wait_players(speech, music)
            capture = LinuxAudioCapture("application", music.pid, False)
            capture.start(lambda pcm, *_: blocks.append(pcm))
            values = values_for(4)
            assert len(values) >= 10 and np.median(values[-10:]) > 3000, values
            capture.stop()
            assert not capture.is_running()
            music.terminate()
            music.wait(timeout=3)
            blocks.clear()
            capture = FixtureProtectedCapture(blocks)
            assert not values_for(2), "A reader-only desktop must remain silent"
            music = player(5000, "ColliderTalk normal playback fixture restarted")
            wait_players(music)
            values = values_for(4)
            assert len(values) >= 10 and np.median(values[-10:]) > 3000, values
            late_reader = player(-10000, "Speech Dispatcher restarted fixture")
            late_music = player(2000, "ColliderTalk late normal playback fixture")
            wait_players(late_reader, late_music)
            values = values_for(5)
            assert len(values) >= 10 and np.median(values[-10:]) > 5500 and min(values) >= 0, values
            music.terminate()
            music.wait(timeout=3)
            values = values_for(3)
            assert len(values) >= 10 and 1000 < np.median(values[-10:]) < 3000, values
            capture.stop()
            assert not capture.is_running()
            print("Isolated playback passed selected-app capture, reader exclusion, new streams and stream removal.")
        finally:
            if capture is not None:
                capture.stop()
            stop.set()
            for process in [*players, *reversed(servers)]:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    main()
