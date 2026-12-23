import os
import sys

APP_NAME = "ColliderTalk"
APP_VERSION = "1.2.0"

# The TeamTalk5 SDK is loaded via TeamTalk5.py (official BearWare bindings).
# The DLL is located next to TeamTalk5.py, in the working directory, or in the
# project parent directory (TeamTalk5.py adds all of those to the DLL search path).

# Supply a complete BearWare registration pair through the environment
# or a per-user key file. Never include registration data in the build.
SDK_STATUS = "SDK registration has not been checked."

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IS_WINDOWS = sys.platform == "win32"

def get_data_dir():
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    profile = "ColliderTalk-Independent" if os.environ.get("COLLIDERTALK_INDEPENDENT") == "1" else APP_NAME
    data_dir = os.path.join(base, profile)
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
        with open(path, "r", encoding="utf-8-sig") as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    except (OSError, UnicodeError):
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


def register_sdk(sdk):
    """Run once before creating any client. Never log credentials or SDK errors."""
    global SDK_STATUS
    version = sdk.getVersion()
    name = os.environ.get("TT_REG_NAME", "").strip()
    key = os.environ.get("TT_REG_KEY", "").strip()
    source = "environment"
    if not (name and key):
        name, key = read_license_file()
        source = "local key file"
    if not (name and key):
        SDK_STATUS = f"TeamTalk SDK {version}. No complete registration found."
        return None
    try:
        accepted = bool(sdk.setLicense(name, key))
    except Exception:
        SDK_STATUS = f"TeamTalk SDK {version}. Could not apply registration from the {source}."
        return False
    result = "accepted" if accepted else "rejected"
    SDK_STATUS = f"TeamTalk SDK {version}. Registration from the {source} was {result}."
    return accepted
