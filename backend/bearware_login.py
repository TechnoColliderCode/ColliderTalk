"""Interactive BearWare.dk WebLogin for the independent foreground session."""
import http.client
import re
import ssl
from urllib.parse import urlencode, quote
from xml.etree import ElementTree

if __package__:
    from .config import APP_VERSION
else:
    from config import APP_VERSION

from backend.platforms.runtime import server_os_name


def is_web_login(username):
    value = str(username or "").strip().casefold()
    return value == "bearware" or value.endswith("@bearware.dk")


class WebLoginError(Exception):
    """Only fixed, user-facing messages. Never include a URL or response."""


class TokenRejected(WebLoginError):
    """The identity provider rejected client authorization."""


def _request(action, **params):
    # BearWare's WebLogin API uses query parameters. Never redirect a request
    # or expose HTTP exceptions, which can contain the request target.
    connection = None
    try:
        query = urlencode(dict(client="ColliderTalk", version=APP_VERSION, dllversion="independent",
                               os=server_os_name(), service="bearware", action=action, **params), quote_via=quote)
        connection = http.client.HTTPSConnection("www.bearware.dk", timeout=5,
                                                 context=ssl.create_default_context())
        connection.set_debuglevel(0)
        connection.request("GET", "/teamtalk/weblogin.php?" + query,
                           headers={"Cache-Control": "no-store", "Accept": "application/xml, text/xml"})
        response = connection.getresponse()
        if action == "clientauth" and response.status == 401:
            raise TokenRejected("BearWare.dk rejected the sign-in token. Sign in again in Settings or use a one-time sign-in.")
        if response.status != 200:
            raise WebLoginError("BearWare.dk did not accept the sign-in request.")
        raw = response.read(16385)
        if len(raw) > 16384 or b"<!DOCTYPE" in raw or b"\x00" in raw:
            raise ValueError()
        root = ElementTree.fromstring(raw.decode("utf-8-sig"))
        account = root.find("bearware")
        if root.tag != "teamtalk" or account is None:
            raise ValueError()
        username = (account.findtext("username") or "").strip()
        token = (account.findtext("token") or "").strip()
        if not username or (action == "auth" and not token):
            raise WebLoginError("BearWare.dk sign-in failed. Check your account details and the server's WebLogin settings.")
        if len(username) > 255 or not username.isprintable() or len(token) > 4096 or (token and not token.isprintable()):
            raise ValueError()
        return username, token
    except ssl.SSLError:
        raise WebLoginError("Could not verify the secure connection to BearWare.dk.") from None
    except (OSError, http.client.HTTPException):
        raise WebLoginError("Could not reach BearWare.dk. Check your connection and try again.") from None
    except (ValueError, ElementTree.ParseError, LookupError):
        raise WebLoginError("BearWare.dk returned an invalid sign-in response.") from None
    finally:
        if connection:
            connection.close()


class WebLogin:
    """One interactive connection, including reconnects to that server only."""

    def __init__(self, username, password):
        self._username = username.strip()
        self._password = password
        self._token = None
        self.remembered = False

    @property
    def username(self):
        return self._username

    def clear(self):
        self._password = self._token = None
        self._username = ""

    def authenticate(self, cancelled):
        if cancelled.is_set():
            return
        if not self._token:
            if not self._username or not self._password:
                raise WebLoginError("Sign in to BearWare.dk again.")
            try:
                user, token = _request("auth", username=self._username, password=self._password)
            finally:
                self._password = None
            if cancelled.is_set() or not self._username:
                return
            self._username, self._token = user, token
        return True

    def authorize(self, access, cancelled):
        if cancelled.is_set():
            return
        if not re.fullmatch(r"(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{64})", access or ""):
            self.clear()
            raise WebLoginError("This server did not provide a BearWare.dk WebLogin token. Ask the administrator about WebLogin support.")
        if not self.authenticate(cancelled) or cancelled.is_set():
            return
        try:
            user, _ = _request("clientauth", username=self._username, token=self._token, accesstoken=access)
        except TokenRejected:
            if self.remembered:
                import bearware_store
                saved = bearware_store.load()
                if saved and saved._token == self._token and not cancelled.is_set():
                    bearware_store.forget()
            self.clear()
            raise
        if cancelled.is_set():
            return
        if not user.casefold().endswith("@bearware.dk") or len(user) <= len("@bearware.dk"):
            raise WebLoginError("BearWare.dk did not authorize a WebLogin username for this server.")
        return user
