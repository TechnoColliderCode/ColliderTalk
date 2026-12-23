"""Media bot manager: saved servers, running bots, logs and shared library.

The manager keeps one MediaBotRuntime per running saved server, the same
way PareKoy Music Bot keeps one bot per saved server.
"""

import os
import queue
import threading
import time

import config
from media_bot.store import MediaBotStore, MediaBotLibrary, DEFAULT_STATUS


class MediaBotManager:
    def __init__(self, store=None, library=None, independent=False):
        self.independent = independent
        self._closing = threading.Event()
        self.store = store or MediaBotStore()
        self.library = library or MediaBotLibrary()
        self._log_lock = threading.Lock()
        self._pending_logs = []
        self._jobs = queue.Queue()
        self._worker = threading.Thread(target=self._worker_loop, daemon=True, name="MediaBotWorker")
        self._worker.start()
        self.runtimes = {}

    # ------------------------------------------------------------------ logs
    def _log(self, text):
        line = time.strftime("[%H:%M:%S] ") + str(text)
        with self._log_lock:
            self._pending_logs.append(line)
            if len(self._pending_logs) > 400:
                del self._pending_logs[:len(self._pending_logs) - 400]
        try:
            path = os.path.join(config.DATA_DIR, "media_bot.log")
            if os.path.isfile(path) and os.path.getsize(path) > 1_000_000:
                os.replace(path, path + ".old")
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def drain_logs(self):
        with self._log_lock:
            out = list(self._pending_logs)
            self._pending_logs.clear()
        return out

    # ------------------------------------------------------------------ jobs
    def _enqueue(self, fn, *args):
        try:
            self._jobs.put_nowait((fn, args))
        except Exception:
            pass

    def _worker_loop(self):
        while True:
            try:
                fn, args = self._jobs.get()
            except Exception:
                continue
            if fn is None:
                return
            try:
                fn(*args)
            except Exception as exc:
                self._log(f"Error: {exc}")

    # ------------------------------------------------------------------ servers
    def servers(self):
        return self.store.servers

    def default_status(self):
        return self.store.get("default_status") or DEFAULT_STATUS

    def runtime(self, server_id):
        return self.runtimes.get(str(server_id))

    def state_of(self, server_id):
        rt = self.runtime(server_id)
        return rt.state if rt is not None else "stopped"

    def is_running(self, server_id):
        return self.state_of(server_id) in ("connecting", "connected")

    def status_of(self, server_id):
        rt = self.runtime(server_id)
        if rt is None:
            return {"state": "stopped", "error": "", "current": None}
        return rt.status()

    def add_server(self, data):
        return self.store.add_server(data)

    def update_server(self, server_id, data):
        entry = self.store.update_server(server_id, data)
        rt = self.runtime(server_id)
        if rt is not None and entry is not None:
            self._enqueue(rt.apply_config, dict(data or {}))
        return entry

    def remove_server(self, server_id):
        self.stop_server(server_id)
        return self.store.remove_server(server_id)

    # ------------------------------------------------------------------ control
    def start_server(self, server_id):
        self._enqueue(self._do_start, str(server_id))

    def _do_start(self, server_id):
        if self._closing.is_set():
            return
        existing = self.runtime(server_id)
        if existing is not None and existing.state in ("connecting", "connected"):
            return
        cfg = self.store.get_server(server_id)
        if cfg is None:
            self._log("Server not found.")
            return
        if self.independent:
            from media_bot.independent_bot import IndependentBot as MediaBotRuntime
        else:
            from media_bot.runtime import MediaBotRuntime
        runtime = MediaBotRuntime(cfg, self.store, self.library, self)
        self.runtimes[str(server_id)] = runtime
        ok = not self._closing.is_set() and runtime.start_bot()
        if not ok:
            self.runtimes.pop(str(server_id), None)
            try:
                runtime.stop_bot()
            except Exception:
                pass

    def stop_server(self, server_id):
        self._enqueue(self._do_stop, str(server_id))

    def _do_stop(self, server_id):
        runtime = self.runtimes.pop(str(server_id), None)
        if runtime is not None:
            runtime.stop_bot()

    def toggle_server(self, server_id):
        if self.is_running(server_id) or self.runtime(server_id) is not None:
            self.stop_server(server_id)
        else:
            self.start_server(server_id)

    def shutdown(self):
        self._closing.set()
        for server_id in list(self.runtimes):
            self._do_stop(server_id)
        self._enqueue(None)

    def stop_all(self):
        for server_id in list(self.runtimes.keys()):
            self.stop_server(server_id)

    def _restart_runtime(self, runtime):
        server_id = runtime.server_id
        runtime.stop_bot()
        self._do_start(server_id)

    def _on_runtime_stopped(self, runtime):
        if self.runtimes.get(str(runtime.server_id)) is runtime:
            self.runtimes.pop(str(runtime.server_id), None)
