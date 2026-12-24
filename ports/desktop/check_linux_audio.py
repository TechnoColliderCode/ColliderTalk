"""Qualify isolated playback capture against a disposable PulseAudio null sink."""
from pathlib import Path
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.platforms.linux_audio import LinuxAudioCapture, list_audio_apps


def main():
    if sys.platform != "linux":
        raise SystemExit("This fixture requires Linux PulseAudio tools.")
    with tempfile.TemporaryDirectory(prefix="collider-pulse-") as folder:
        # No hardware modules, host audio routing, or shared server socket.
        socket = Path(folder) / "native"
        os.environ["PULSE_RUNTIME_PATH"] = folder
        os.environ["PULSE_STATE_PATH"] = folder
        os.environ["PULSE_SERVER"] = "unix:" + str(socket)
        server = subprocess.Popen(["pulseaudio", "-n", "--daemonize=no", "--use-pid-file=no",
            "--exit-idle-time=-1", "--log-level=error",
            "-L", f"module-native-protocol-unix socket={socket} auth-anonymous=1",
            "-L", "module-null-sink sink_name=collider_fixture"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        players = []
        capture = None
        stop = threading.Event()
        try:
            end = time.monotonic() + 5
            while not socket.exists() and time.monotonic() < end:
                if server.poll() is not None:
                    raise RuntimeError("Disposable PulseAudio server failed to start")
                time.sleep(.05)
            assert socket.exists()

            def play(process, value):
                block = np.full(1920, value, dtype="<i2").tobytes()
                try:
                    while not stop.is_set():
                        process.stdin.write(block)
                        process.stdin.flush()
                        stop.wait(.02)
                except (BrokenPipeError, OSError, ValueError):
                    pass

            for value in (6000, -6000):
                process = subprocess.Popen(["pacat", "--playback", "--raw", "--rate=48000", "--channels=2",
                    "--format=s16le", "--device=collider_fixture", "--latency-msec=40"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                players.append(process)
                threading.Thread(target=play, args=(process, value), daemon=True).start()
            end = time.monotonic() + 5
            while time.monotonic() < end:
                if {p.pid for p in players} <= {app["pid"] for app in list_audio_apps()}:
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("Synthetic players did not appear in the isolated audio inventory")
            blocks = queue.Queue(maxsize=100)
            capture = LinuxAudioCapture("application", players[0].pid, False)
            capture.start(lambda pcm, *_: blocks.put_nowait(pcm))
            values = []
            end = time.monotonic() + 6
            while time.monotonic() < end and len(values) < 20:
                if capture.error:
                    raise RuntimeError(capture.error)
                try:
                    block = blocks.get(timeout=.2)
                except queue.Empty:
                    continue
                values.append(float(np.frombuffer(block, "<i2").mean()))
            assert len(values) >= 10 and np.median(values[-10:]) > 3000, values
            capture.stop()
            assert not capture.is_running()
            print("Isolated PulseAudio capture received the selected synthetic stream without the opposing stream.")
        finally:
            if capture is not None:
                capture.stop()
            stop.set()
            for process in [*players, server]:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    main()
