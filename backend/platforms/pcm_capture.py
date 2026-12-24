"""Bounded PCM capture from explicitly selected playback providers."""
from collections import deque
import subprocess
import threading
import time

import numpy as np


class ProcessAudioCapture:
    def __init__(self, commands, refresh_seconds=None, ended_message="The selected playback stream ended."):
        self.commands = commands
        self.refresh_seconds = refresh_seconds
        self.ended_message = ended_message
        self.ready = threading.Event()
        self._stop = threading.Event()
        self.error = None
        self.thread = None
        self.volume = 1.0

    def start(self, consume, volume=1.0):
        if self.is_running():
            return True
        self._stop.clear()
        self.ready.clear()
        self.error = None
        self.set_volume(volume)
        self.thread = threading.Thread(target=self._run, args=(consume,), daemon=True)
        self.thread.start()
        return True

    def is_running(self):
        return bool(self.thread and self.thread.is_alive())

    def set_volume(self, volume):
        self.volume = max(0.0, min(2.0, float(volume)))

    def stop(self):
        self._stop.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(1.5)

    def _run(self, consume):
        children = {}
        failed = set()
        size = 960 * 4

        def read(process, queue, ended):
            try:
                while not self._stop.is_set():
                    block = process.stdout.read(size)
                    if len(block) != size:
                        return
                    queue.append(block)
            except (OSError, ValueError):
                pass
            finally:
                ended.set()

        def stop_child(child):
            process, _, _, reader = child
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=.5 if self.refresh_seconds is not None else 2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            reader.join(.5)
            process.stdout.close()

        def reconcile(plan):
            for key in list(children):
                if key not in plan or children[key][2].is_set():
                    stop_child(children.pop(key))
                    if key in plan:
                        if key in failed:
                            raise RuntimeError("The selected playback stream could not be monitored safely.")
                        failed.add(key)
            failed.intersection_update(plan)
            for key, command in plan.items():
                if self._stop.is_set():
                    return
                if key in children:
                    continue
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                           stdin=subprocess.DEVNULL)
                queue = deque(maxlen=5)
                ended = threading.Event()
                reader = threading.Thread(target=read, args=(process, queue, ended), daemon=True)
                children[key] = process, queue, ended, reader
                reader.start()

        try:
            dynamic = self.refresh_seconds is not None
            initial = self.commands()
            reconcile(initial if dynamic else dict(enumerate(initial)))
            if dynamic:
                # A verified inventory may initially be silent. Stay available
                # for newly started playback streams instead of timing out.
                self.ready.set()
            next_refresh = time.monotonic() + (self.refresh_seconds or 0)
            while not self._stop.wait(.02) and not self.error:
                if dynamic and (time.monotonic() >= next_refresh or any(c[2].is_set() for c in children.values())):
                    reconcile(self.commands())
                    next_refresh = time.monotonic() + self.refresh_seconds
                elif not dynamic and any(c[2].is_set() for c in children.values()):
                    raise RuntimeError(self.ended_message)
                blocks = []
                for _, queue, ended, _ in children.values():
                    if ended.is_set():
                        continue
                    try:
                        blocks.append(np.frombuffer(queue.popleft(), "<i2").astype(np.float32))
                    except IndexError:
                        pass
                if blocks:
                    self.ready.set()
                    pcm = np.clip(np.sum(blocks, axis=0) * self.volume, -32768, 32767).astype("<i2")
                    consume(pcm.tobytes(), 48000, 2, time.monotonic())
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            self.error = str(exc) or "Playback capture could not start."
        finally:
            self._stop.set()
            for child in children.values():
                stop_child(child)
