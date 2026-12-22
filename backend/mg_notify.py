"""Send monitor notifications to phones through MG Notify.

MG Notify (https://notify.mad-gamer.com, source at
https://github.com/mad-gamer26/MG-Notify) delivers a push notification to
every iPhone, Android phone and browser signed in to the user's account.
Sending one is a single HTTP request with the user's API key:

    POST {server}/api/notify   key=...&title=...&msg=...&priority=...

Requests run on one background thread so a slow network never blocks the
UI or the monitor timer, and they are sent in order.
"""

import json
import queue
import threading
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_SERVER = "https://notify.mad-gamer.com"
SIGNUP_URL = "https://notify.mad-gamer.com"

# Priorities as MG Notify numbers them (the same scale as Prowl).
PRIORITY_LOWEST = -2
PRIORITY_LOW = -1
PRIORITY_NORMAL = 0
PRIORITY_TIME_SENSITIVE = 1
PRIORITY_CRITICAL = 2

_TIMEOUT_SECONDS = 15
_MAX_QUEUE = 200
_MAX_TITLE = 120
_MAX_MESSAGE = 2000


def _endpoint(server):
    base = (server or DEFAULT_SERVER).strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        base = "https://" + base
    if base.endswith("/api/notify"):
        return base
    if base.endswith("/api"):
        return base + "/notify"
    return base + "/api/notify"


def _error_text(code, body):
    try:
        detail = json.loads(body or "{}").get("detail") or ""
    except Exception:
        detail = ""
    if code == 401:
        return "MG Notify did not accept the API key. Check the key and try again."
    if code == 422 and detail:
        return f"MG Notify rejected the notification: {detail}"
    if detail:
        return f"MG Notify error {code}: {detail}"
    return f"MG Notify error {code}."


def send(key, title, message, priority=PRIORITY_NORMAL, server=None):
    """Send one notification now. Returns (ok, text). Blocks; use send_async."""
    key = (key or "").strip()
    if not key:
        return False, "No MG Notify API key is set."
    message = (message or "").strip() or " "
    payload = urllib.parse.urlencode({
        "key": key,
        "title": (title or "ColliderTalk").strip()[:_MAX_TITLE],
        "msg": message[:_MAX_MESSAGE],
        "priority": str(int(priority)),
    }).encode("utf-8")
    request = urllib.request.Request(
        _endpoint(server), data=payload, method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "ColliderTalk",
        })
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            response.read()
        return True, "Sent."
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return False, _error_text(exc.code, body)
    except urllib.error.URLError as exc:
        return False, f"Could not reach MG Notify ({exc.reason})."
    except Exception as exc:  # pragma: no cover - defensive
        return False, f"Could not send to MG Notify ({exc})."


_queue = queue.Queue(maxsize=_MAX_QUEUE)
_worker = None
_worker_lock = threading.Lock()


def _run():
    while True:
        job = _queue.get()
        try:
            key, title, message, priority, server, callback = job
            result = send(key, title, message, priority, server)
            if callback is not None:
                try:
                    callback(*result)
                except Exception:
                    pass
        finally:
            _queue.task_done()


def send_async(key, title, message, priority=PRIORITY_NORMAL, server=None,
               callback=None):
    """Queue a notification. `callback(ok, text)` runs on the worker thread."""
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="mg-notify", daemon=True)
            _worker.start()
    try:
        _queue.put_nowait((key, title, message, priority, server, callback))
        return True
    except queue.Full:
        # A flood of events (e.g. a busy channel) must not grow without bound.
        if callback is not None:
            try:
                callback(False, "Too many notifications waiting; this one was dropped.")
            except Exception:
                pass
        return False


# Which monitor events reach the phone, and how loudly. Joins and leaves
# arrive quietly; messages addressed to the user can break through Focus.
EVENT_PRIORITY = {
    "user_login": PRIORITY_LOW,
    "user_logout": PRIORITY_LOW,
    "user_join_channel": PRIORITY_LOW,
    "user_leave_channel": PRIORITY_LOW,
    "channel_message": PRIORITY_NORMAL,
    "broadcast": PRIORITY_NORMAL,
    "private_message": PRIORITY_TIME_SENSITIVE,
    "mention": PRIORITY_TIME_SENSITIVE,
    "connection_lost": PRIORITY_NORMAL,
    "connection_restored": PRIORITY_NORMAL,
    "kicked": PRIORITY_NORMAL,
}


def priority_for_event(kind):
    return EVENT_PRIORITY.get(kind, PRIORITY_NORMAL)
