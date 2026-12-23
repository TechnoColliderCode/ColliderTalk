"""Parse TeamTalk links without initializing a client."""

import urllib.parse


class TTLinkError(Exception):
    pass


class TTLink:
    """A TeamTalk link: tt://host:port[/channel] or teamtalk://..."""

    def __init__(self, host="", tcp_port=10333, udp_port=10333,
                 channel="", username="", password="", encrypted=False):
        self.host = host
        self.tcp_port = int(tcp_port or 10333)
        self.udp_port = int(udp_port or 10333)
        self.channel = channel
        self.username = username
        self.password = password
        self.encrypted = bool(encrypted)

    @classmethod
    def parse(cls, link):
        link = link.strip()
        scheme = None
        for s in ("tt://", "teamtalk://"):
            if link.lower().startswith(s):
                scheme = s
                break
        if not scheme:
            raise TTLinkError("Not a TeamTalk link (expected tt:// or teamtalk://)")
        rest = link[len(scheme):]

        # Split query string from the rest (e.g. host?tcpport=4248)
        base = rest
        query = ""
        if "?" in rest:
            base, query = rest.split("?", 1)

        # Parse query parameters: ?tcpport=4248&udpport=4248&username=foo&...
        qparams = {}
        if query:
            for key, val in urllib.parse.parse_qsl(query):
                qparams[key.lower()] = val

        if "@" in base:
            userinfo, base = base.split("@", 1)
            if ":" in userinfo:
                username, password = userinfo.split(":", 1)
            else:
                username, password = userinfo, ""
            username = urllib.parse.unquote(username)
            password = urllib.parse.unquote(password)
        else:
            username, password = "", ""

        # Query params override userinfo from the URL path
        if "username" in qparams:
            username = qparams["username"]
        if "password" in qparams:
            password = qparams["password"]

        hostpart = base
        channel = ""
        if "/" in base:
            hostpart, channel = base.split("/", 1)
            if channel.startswith("$"):
                channel = channel[1:]
            # TT_GetChannelIDFromPath requires a leading '/' for channel
            # paths.  TT-link format uses "$" to prefix the channel
            # relative to root (e.g. tt://host:port/$/channel), and
            # after stripping '$' the leading slash must be restored.
            if channel and not channel.startswith("/"):
                channel = "/" + channel

        host = hostpart
        tcp_port = 10333
        udp_port = 10333
        encrypted = False
        if ":" in hostpart:
            host, _, portpart = hostpart.rpartition(":")
            if portpart.lower().endswith("s"):
                encrypted = True
                portpart = portpart[:-1]
            try:
                tcp_port = int(portpart)
            except ValueError:
                raise TTLinkError("Invalid port in link")
            udp_port = tcp_port
        elif hostpart.lower().endswith("s"):
            encrypted = True
            host = hostpart[:-1]

        # Query params override port/encrypted/channel from path
        if "tcpport" in qparams:
            try:
                tcp_port = int(qparams["tcpport"])
            except ValueError:
                pass
        if "udpport" in qparams:
            try:
                udp_port = int(qparams["udpport"])
            except ValueError:
                pass
        if "encrypted" in qparams:
            encrypted = qparams["encrypted"] in ("1", "true", "yes")
        if "channel" in qparams:
            ch = qparams["channel"]
            if not ch.startswith("/"):
                ch = "/" + ch
            channel = ch

        if not host:
            raise TTLinkError("Missing host in link")

        return cls(host=host, tcp_port=tcp_port, udp_port=udp_port,
                   channel=channel, username=username, password=password,
                   encrypted=encrypted)

    def __str__(self):
        return "tt://{}{}:{}/{}".format(
            (self.username + "@") if self.username else "",
            self.host, self.tcp_port, self.channel)
