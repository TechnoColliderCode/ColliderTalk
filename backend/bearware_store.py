"""Current-user secure storage for one opt-in independent WebLogin."""
import ctypes as ct
import json
import os
from pathlib import Path
import tempfile

import config
from bearware_login import WebLogin, WebLoginError
from backend.platforms.runtime import target
from backend.platforms import credentials


class _Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def _dpapi(data, protect):
    if os.name != "nt":
        raise OSError("Windows required")
    crypt = ct.WinDLL("crypt32")
    transform = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    transform.argtypes = [ct.POINTER(_Blob), ct.c_void_p, ct.POINTER(_Blob),
                          ct.c_void_p, ct.c_void_p, ct.c_uint32, ct.POINTER(_Blob)]
    transform.restype = ct.c_int
    free = ct.WinDLL("kernel32").LocalFree
    free.argtypes = [ct.c_void_p]
    free.restype = ct.c_void_p
    buffer = ct.create_string_buffer(data)
    source = _Blob(len(data), ct.addressof(buffer))
    result = _Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN, never CRYPTPROTECT_LOCAL_MACHINE.
        if not transform(source, None, None, None, None, 1, result):
            raise OSError("Windows account protection failed")
        return ct.string_at(result.data, result.size)
    finally:
        ct.memset(source.data, 0, source.size)
        if result.data:
            ct.memset(result.data, 0, result.size)
            free(result.data)


def _path():
    return Path(config.DATA_DIR) / "weblogin.dpapi"


def save(account):
    if not account.username or not account._token or account._password is not None:
        raise WebLoginError("Validate your BearWare.dk account before saving it.")
    path = _path()
    temp = None
    try:
        data = json.dumps(["ColliderTalk.WebLogin.1", account.username, account._token]).encode()
        if target() != "windows":
            credentials.write(config.DATA_DIR, data)
            return
        sealed = _dpapi(data, True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            f.write(sealed)
        os.replace(temp, path)
    except OSError:
        if temp:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
        raise WebLoginError("The secure account store could not save this sign-in. Your previous settings are unchanged.") from None


def load():
    try:
        if target() == "windows":
            with _path().open("rb") as f:
                data = f.read(65537)
            if not data or len(data) > 65536:
                raise ValueError()
            data = _dpapi(data, False)
        else:
            data = credentials.read(config.DATA_DIR)
            if data is None:
                return None
        if not data or len(data) > 65536:
            raise ValueError()
        values = json.loads(data.decode())
        if (not isinstance(values, list) or len(values) != 3 or values[0] != "ColliderTalk.WebLogin.1"
                or not all(isinstance(v, str) and v and v.isprintable() for v in values)
                or len(values[1]) > 255 or len(values[2]) > 4096):
            raise ValueError()
        account = WebLogin(values[1], None)
        account._token = values[2]
        account.remembered = True
        return account
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        raise WebLoginError("Cannot read the saved BearWare.dk account. Sign in again or forget it in Settings.") from None


def forget():
    try:
        if target() == "windows":
            _path().unlink(missing_ok=True)
        else:
            credentials.delete(config.DATA_DIR)
    except OSError:
        raise WebLoginError("The secure account store could not remove the remembered account. Try again.") from None
