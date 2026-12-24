"""Bounded PCM capture from explicitly selected playback providers."""
from collections import deque
import subprocess
import threading
import time

import numpy as np


class ProcessAudioCapture:
    def __init__(self, commands):
        self.commands = commands
        self.ready = threading.Event()
        self._stop = threading.Event()
        self.error = None
        self.thread = None
        self.volume = 1.0

    def start(self, consume, volume=1.0):
        if self.is_running():
            return True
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
        children = []
        queues = []
        size = 960 * 4

        def read(process, queue):
            try:
                while not self._stop.is_set():
                    block = process.stdout.read(size)
                    if len(block) != size:
                        if not self._stop.is_set():
                            self.error = "The selected playback stream ended."
                        return
                    queue.append(block)
            except (OSError, ValueError):
                if not self._stop.is_set():
                    self.error = "The selected playback stream ended."

        try:
            for command in self.commands():
                if self._stop.is_set():
                    return
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                           stdin=subprocess.DEVNULL)
                children.append(process)
                queue = deque(maxlen=5)
                queues.append(queue)
                threading.Thread(target=read, args=(process, queue), daemon=True).start()
            while not self._stop.wait(.02) and not self.error:
                blocks = []
                for queue in queues:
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
            for process in children:
                if process.poll() is None:
                    process.terminate()
            for process in children:
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stdout.close()
