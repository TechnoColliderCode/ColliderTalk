"""Use platform-specific secure credential stores, never a plaintext fallback."""
import hashlib
import os
from pathlib import Path

from .runtime import target


def _backend(system):
    # Instantiate only the OS credential service we explicitly support.
    if system == "macos":
        from keyring.backends.macOS import Keyring
    elif system == "linux":
        from keyring.backends.SecretService import Keyring
    else:
        raise OSError("Secure account storage is unavailable on this platform.")
    return Keyring()


def _service(profile):
    identity = hashlib.sha256(os.fsencode(Path(profile).resolve())).hexdigest()
    return "ColliderTalk WebLogin " + identity


def read(profile):
    try:
        value = _backend(target()).get_password(_service(profile), "remembered")
        return value.encode("utf-8") if value is not None else None
    except Exception:
        raise OSError("Secure account storage is unavailable.") from None


def write(profile, data):
    try:
        _backend(target()).set_password(_service(profile), "remembered", data.decode("utf-8"))
    except Exception:
        raise OSError("Secure account storage is unavailable.") from None


def delete(profile):
    try:
        backend = _backend(target())
        service = _service(profile)
        if backend.get_password(service, "remembered") is not None:
            backend.delete_password(service, "remembered")
    except Exception:
        raise OSError("Secure account storage is unavailable.") from None
