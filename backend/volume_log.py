"""Audio diagnostics shared by the UI and the native client."""

import os
import time


def volume_debug_log(msg):
    """Temporary diagnostics: append volume events to a temp-file log.

    Never raises - logging failures must not affect the app.
    """
    try:
        path = os.path.join(os.environ.get("TEMP", os.getcwd()),
                            "collider_volume_debug.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + str(msg) + "\n")
    except Exception:
        pass
