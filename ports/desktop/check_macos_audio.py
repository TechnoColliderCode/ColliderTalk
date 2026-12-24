"""Opt-in macOS audio isolation test using only two synthetic fixture processes."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import threading
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.platforms.macos_audio import executable, exclusion_available


class Unavailable(RuntimeError):
    pass


def terminate(process, *, group=False):
    if process.poll() is None:
        if group:
            os.killpg(process.pid, signal.SIGTERM)
        else:
            process.terminate()
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            if group:
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
            process.wait()
    if group:
        # The proxy owns a private process session. A helper waiting on an OS
        # permission prompt must not retain its pipe after the proxy exits.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def proxy(pids, inventory=False):
    # The two fixture players are siblings of this process, so the capture
    # helper's own-parent exclusion still works exactly as in the application.
    child = subprocess.Popen([str(executable()), "fixture-inventory" if inventory else "fixture-capture", *pids])
    signal.signal(signal.SIGTERM, lambda *_: child.terminate())
    sys.exit(child.wait())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy", nargs="+", help=argparse.SUPPRESS)
    parser.add_argument("--inventory-proxy", nargs="+", help=argparse.SUPPRESS)
    parser.add_argument("--allow-unavailable", action="store_true", help="Report a skipped hardware/permission check on a hosted runner")
    args = parser.parse_args()
    if args.proxy:
        proxy(args.proxy)
        return
    if args.inventory_proxy:
        proxy(args.inventory_proxy, inventory=True)
        return
    if sys.platform != "darwin":
        raise SystemExit("This fixture requires macOS.")
    if not exclusion_available():
        raise SystemExit("The macOS protected playback helper is not available.")
    folder = ROOT / "build/macos_audio"
    normal, reader = folder / "collider-fixture-player", folder / "speechsynthesisd-fixture"
    subprocess.run(["swiftc", "-O", str(ROOT / "native/macos_audio/fixture.swift"), "-o", str(normal)], check=True)
    shutil.copy2(normal, reader)
    players = []
    pipe = None
    blocks = deque(maxlen=400)
    try:
        for program, hz in ((normal, "997"), (reader, "1733")):
            process = subprocess.Popen([str(program), hz], stdout=subprocess.PIPE, text=True)
            players.append(process)
        time.sleep(2)
        if any(process.poll() is not None for process in players):
            raise Unavailable("The runner has no usable playback device.")
        expected = {process.pid for process in players}
        inventory = json.loads(subprocess.check_output([sys.executable, __file__, "--inventory-proxy",
                                                        *(str(pid) for pid in expected)], timeout=5))
        if set(inventory["seen"]) != expected:
            raise Unavailable("Both synthetic playback processes could not be enumerated by Core Audio.")
        assert set(inventory["allowed"]) == {players[0].pid}, inventory
        print("Core Audio process inventory includes the player and excludes the synthetic speech service.")
        pipe = subprocess.Popen([sys.executable, __file__, "--proxy", *(str(p.pid) for p in players)],
                                stdout=subprocess.PIPE, start_new_session=True)
        def read():
            while True:
                pcm = pipe.stdout.read(3840)
                if len(pcm) != 3840:
                    return
                blocks.append(pcm)
        worker = threading.Thread(target=read, daemon=True)
        worker.start()
        end = time.monotonic() + 12
        while time.monotonic() < end and pipe.poll() is None:
            if len(blocks) >= 150:
                break
            time.sleep(.1)
        if pipe.poll() is not None or len(blocks) < 100:
            raise Unavailable("Core Audio tap did not deliver a recording; check system audio recording permission.")
        captured = np.frombuffer(b"".join(blocks), dtype="<i2").reshape(-1, 2).mean(axis=1)
        samples = captured[-48_000:] / 32768.0
        spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
        normal_level = float(spectrum[997-2:997+3].max())
        reader_level = float(spectrum[1733-2:1733+3].max())
        if max(normal_level, reader_level) < 1:
            raise Unavailable("The tap delivered silence; the hosted environment did not provide usable audio.")
        assert normal_level > 1 and reader_level <= normal_level * .01, (normal_level, reader_level)
        print("Core Audio protected capture isolated the synthetic application from the synthetic speech service.")
    except Unavailable as error:
        if not args.allow_unavailable:
            raise
        print(f"SKIPPED actual macOS PCM isolation: {error}")
    finally:
        if pipe is not None:
            terminate(pipe, group=True)
            pipe.stdout.close()
        for process in players:
            terminate(process)
            process.stdout.close()


if __name__ == "__main__":
    main()
