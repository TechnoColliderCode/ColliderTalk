import os
import sys

APP_NAME = "ColliderTalk"
APP_VERSION = "1.2.0"

# The TeamTalk5 SDK is loaded via TeamTalk5.py (official BearWare bindings).
# The DLL is located next to TeamTalk5.py, in the working directory, or in the
# project parent directory (TeamTalk5.py adds all of those to the DLL search path).

# BearWare TeamTalk5 SDK license – must be set before the DLL is initialised
# (i.e. before any TeamTalk / Client instance is created).
# Obtain a key by emailing contact@bearware.dk (free for open-source projects).
# The key can be provided in two ways, highest priority first:
#   1. environment variables TT_REG_NAME / TT_REG_KEY
#   2. the key file written by Settings > About > SDK License (LICENSE_FILE)
# With neither set, the SDK runs in its 30-day trial mode, which eventually
# expires and blocks logging in.

TEAMTALK_REG_NAME = os.environ.get("TT_REG_NAME", "")
TEAMTALK_REG_KEY  = os.environ.get("TT_REG_KEY", "")

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IS_WINDOWS = sys.platform == "win32"

def get_data_dir():
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    data_dir = os.path.join(base, APP_NAME)
    os.makedirs(data_dir, exist_ok=True)
    return data_dir

DATA_DIR = get_data_dir()
AUTH_FILE = os.path.join(DATA_DIR, "auth.json")
SERVERS_FILE = os.path.join(DATA_DIR, "servers.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
MONITORS_FILE = os.path.join(DATA_DIR, "monitors.json")
LICENSE_FILE = os.path.join(DATA_DIR, "bearware.key")
RECORDING_DIR = os.path.join(DATA_DIR, "recordings")
PROJECT_SOUND_SCHEMES_DIR = os.path.join(APP_DIR, "backend", "sound_schemes")

os.makedirs(RECORDING_DIR, exist_ok=True)
os.makedirs(PROJECT_SOUND_SCHEMES_DIR, exist_ok=True)


def read_license_file(path=None):
    """Return (name, key) from the local key file, or ("", "") if absent.

    Accepted layouts: "name" and "key" on two lines, or "name=key" /
    "name key" on a single line.
    """
    path = path or LICENSE_FILE
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        return "", ""
    if not lines:
        return "", ""
    if len(lines) >= 2:
        return lines[0], lines[1]
    sep = "=" if "=" in lines[0] else None
    parts = lines[0].split("=", 1) if sep else lines[0].split(None, 1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return "", ""


def save_license(name, key, path=None):
    """Write the BearWare name/key to the local key file."""
    path = path or LICENSE_FILE
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"{(name or '').strip()}\n{(key or '').strip()}\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def clear_license(path=None):
    path = path or LICENSE_FILE
    try:
        os.remove(path)
    except OSError:
        pass


def apply_stored_license():
    """Load the key file if the environment did not provide a license.

    Returns True when a stored license was applied. Must run before any
    TeamTalk client is created.
    """
    global TEAMTALK_REG_NAME, TEAMTALK_REG_KEY
    if TEAMTALK_REG_NAME and TEAMTALK_REG_KEY:
        return True
    name, key = read_license_file()
    if name and key:
        TEAMTALK_REG_NAME = name
        TEAMTALK_REG_KEY = key
        return True
    return False


def has_license():
    return bool(TEAMTALK_REG_NAME and TEAMTALK_REG_KEY)


apply_stored_license()
