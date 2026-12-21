"""Spotify link support for the media bot.

Playback uses public Spotify metadata (oEmbed / embed page) and plays the
matching song through the normal YouTube search. Full Spotify Connect
(librespot) account linking is not available in ColliderTalk.
"""

import json
import re
import ssl
import urllib.request

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

_URL_RE = re.compile(
    r"https?://open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?"
    r"(track|album|playlist|episode|show|artist)/([A-Za-z0-9]+)",
    re.IGNORECASE,
)
_URI_RE = re.compile(r"spotify:(track|album|playlist|episode|show|artist):([A-Za-z0-9]+)", re.IGNORECASE)


def is_spotify_url(text):
    t = (text or "").strip()
    return "open.spotify.com" in t or t.lower().startswith("spotify:")


def _parse_ref(text):
    t = (text or "").strip()
    m = _URL_RE.search(t)
    if m:
        return m.group(1).lower(), m.group(2)
    m = _URI_RE.search(t)
    if m:
        return m.group(1).lower(), m.group(2)
    return None, None


def _get(url, timeout=12):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
        return resp.read().decode("utf-8", "replace")


def _oembed(url):
    api = "https://open.spotify.com/oembed?url=" + urllib.request.quote(url, safe="")
    return json.loads(_get(api))


def _embed_tracks(kind, sid):
    """Read track names from the public embed page of an album/playlist."""
    html = _get(f"https://open.spotify.com/embed/{kind}/{sid}")
    out = []
    # The embed page carries a JSON blob with entity.trackList.
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.DOTALL)
    data = None
    if m:
        try:
            data = json.loads(m.group(1))
        except Exception:
            data = None
    entity = None
    if isinstance(data, dict):
        try:
            entity = data["props"]["pageProps"]["state"]["data"]["entity"]
        except Exception:
            entity = None
    if isinstance(entity, dict):
        tracks = entity.get("trackList") or []
        for t in tracks:
            if not isinstance(t, dict):
                continue
            title = (t.get("title") or "").strip()
            subtitle = (t.get("subtitle") or "").strip()
            if title:
                out.append(f"{subtitle} {title}".strip())
        if out:
            return out, (entity.get("name") or entity.get("title") or "")
    # Fallback: pull pairs from embedded JSON.
    for m in re.finditer(r'"title"\s*:\s*"((?:[^"\\]|\\.){1,160})"\s*,\s*"subtitle"\s*:\s*"((?:[^"\\]|\\.){1,160})"', html):
        try:
            title = json.loads('"' + m.group(1) + '"')
            subtitle = json.loads('"' + m.group(2) + '"')
        except Exception:
            continue
        if title:
            out.append(f"{subtitle} {title}".strip())
    return out, ""


def resolve_spotify(text):
    """Turn a Spotify link or search text into (queries, label, error).

    queries is a list of text lines to search and play in order.
    """
    text = (text or "").strip()
    if not text:
        return [], "", "Usage: sp <song or spotify link>"
    if not is_spotify_url(text):
        return [text], text, None
    kind, sid = _parse_ref(text)
    if not kind or not sid:
        return [], "", "No Spotify link found."
    url = f"https://open.spotify.com/{kind}/{sid}"
    try:
        if kind in ("track", "episode"):
            info = _oembed(url)
            title = (info.get("title") or "").strip()
            artist = (info.get("author_name") or "").strip()
            if not title:
                return [], "", "Spotify link is missing title information."
            query = f"{artist} {title}".strip() if artist and artist.lower() not in title.lower() else title
            return [query], title, None
        queries, name = _embed_tracks(kind, sid)
        if not queries:
            info = _oembed(url)
            title = (info.get("title") or "").strip()
            if title:
                return [title], title, None
            return [], "", "No Spotify link found."
        return queries, name or f"Spotify {kind}", None
    except Exception as exc:
        return [], "", f"Could not read the Spotify link: {exc}"


def status_text():
    return "Spotify: Not linked (Spotify links and searches play through YouTube)"
