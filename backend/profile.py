"""Profile picture utilities: load, save, circular crop, remove."""

import os
import io

from PIL import Image, ImageDraw

import config

_PROFILE_FILE = os.path.join(config.DATA_DIR, "profile.png")
AVATARS_DIR = os.path.join(config.DATA_DIR, "avatars")
_TK_IMAGE_CACHE = {}


def _ensure_dir():
    os.makedirs(config.DATA_DIR, exist_ok=True)


# ---- Remote-user avatar cache (synced over custom text messages) ----

def _safe_name(name):
    name = str(name or "user").strip().lower() or "user"
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)[:64]


def avatar_path(username):
    path = os.path.join(AVATARS_DIR, _safe_name(username) + ".jpg")
    return path if os.path.isfile(path) else None


def participant_avatar_key(user):
    token = user.get("connection_id")
    return "session-" + token if token else None


def avatar_path_for_user(user, independent=False):
    if independent:
        key = participant_avatar_key(user)
        return avatar_path(key) if key else None
    return avatar_path(user.get("username") or "") or avatar_path(user.get("nickname") or "")


def remove_session_avatar(key):
    if key.startswith("session-") and len(key) == 40 and all(c in "0123456789abcdef" for c in key[8:]):
        try:
            os.remove(os.path.join(AVATARS_DIR, key + ".jpg"))
        except OSError:
            pass


def save_avatar(username, data):
    try:
        os.makedirs(AVATARS_DIR, exist_ok=True)
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.save(os.path.join(AVATARS_DIR, _safe_name(username) + ".jpg"), "JPEG", quality=92)
        return True
    except Exception:
        return False


def get_wire_bytes():
    """Encoded 192x192 JPEG of the local profile picture for transmission."""
    if not has_profile_image():
        return None
    try:
        img = Image.open(_PROFILE_FILE).convert("RGB").resize((192, 192), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88)
        return buf.getvalue()
    except Exception:
        return None


def has_profile_image():
    return os.path.isfile(_PROFILE_FILE)


def get_profile_path():
    return _PROFILE_FILE if has_profile_image() else None


def load_photoimage(size=48):
    key = ("profile", size)
    from PIL import ImageTk
    if key in _TK_IMAGE_CACHE:
        return _TK_IMAGE_CACHE[key]
    path = get_profile_path()
    if not path:
        return None
    try:
        img = Image.open(path).convert("RGBA")
        img = _circular_crop(img, size)
        tk_img = ImageTk.PhotoImage(img)
        _TK_IMAGE_CACHE[key] = tk_img
        return tk_img
    except Exception:
        return None


def save_profile_image(source_path):
    _ensure_dir()
    try:
        img = Image.open(source_path).convert("RGBA")
        img = img.resize((256, 256), Image.LANCZOS)
        img.save(_PROFILE_FILE, "PNG")
        _TK_IMAGE_CACHE.clear()
        return True
    except Exception:
        return False


def remove_profile_image():
    try:
        os.remove(_PROFILE_FILE)
    except OSError:
        pass
    _TK_IMAGE_CACHE.clear()


def _circular_crop(img, size):
    img = img.resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, size - 1, size - 1), fill=255)
    result = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    result.paste(img, (0, 0), mask)
    return result


def default_avatar(size=48, letter="?", bg_color="#00d4aa"):
    key = ("default", size, letter, bg_color)
    from PIL import ImageTk
    if key in _TK_IMAGE_CACHE:
        return _TK_IMAGE_CACHE[key]
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, size - 1, size - 1), fill=bg_color)
    try:
        from PIL import ImageFont
        font = ImageFont.truetype("segoeui.ttf", size // 2)
    except Exception:
        font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), letter.upper(), font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (size - tw) // 2
    y = (size - th) // 2 - bbox[1]
    draw.text((x, y), letter.upper(), fill="#000000", font=font)
    tk_img = ImageTk.PhotoImage(img)
    _TK_IMAGE_CACHE[key] = tk_img
    return tk_img
