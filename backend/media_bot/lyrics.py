"""Lyrics lookup (LRCLIB first, then Lyrics.ovh)."""

import json
import re
import ssl
import urllib.parse
import urllib.request

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE


def _get_json(url, timeout=12):
    req = urllib.request.Request(
        url, headers={"User-Agent": "ColliderTalkMediaBox/1.0 (lyrics; https://example.invalid)"})
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _get_text(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": "ColliderTalkMediaBox/1.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
        return resp.read().decode("utf-8", "replace")


def _clean_lyrics(text):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


def split_title(text):
    """Return (artist, title) from a "Artist - Title" style string."""
    text = (text or "").strip()
    if " - " in text:
        a, t = text.split(" - ", 1)
        return a.strip(), t.strip()
    if " – " in text:
        a, t = text.split(" – ", 1)
        return a.strip(), t.strip()
    return "", text


def fetch_lyrics(query, artist="", title=""):
    """Look lyrics up. Returns dict {title, source, lyrics} or None."""
    query = (query or "").strip()
    if not title:
        a, t = split_title(query)
        artist = artist or a
        title = t or query
    title = title.strip()
    artist = (artist or "").strip()
    if not title:
        return None

    # 1. LRCLIB
    try:
        params = {"track_name": title}
        if artist:
            params["artist_name"] = artist
        url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(params)
        data = _get_json(url)
        if isinstance(data, list) and data:
            best = data[0]
            for item in data:
                if (item.get("plainLyrics") or item.get("syncedLyrics")) and not item.get("instrumental"):
                    best = item
                    break
            text = best.get("plainLyrics") or best.get("syncedLyrics") or ""
            if text.strip():
                name = best.get("trackName") or title
                who = best.get("artistName") or artist
                shown = f"{who} - {name}" if who and who.lower() not in name.lower() else name
                return {"title": shown, "source": "LRCLIB", "lyrics": _clean_lyrics(text)}
        # Try a general q search as a second chance.
        data = _get_json("https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": query or title}))
        if isinstance(data, list):
            for item in data:
                text = item.get("plainLyrics") or item.get("syncedLyrics") or ""
                if text.strip() and not item.get("instrumental"):
                    name = item.get("trackName") or title
                    who = item.get("artistName") or artist
                    shown = f"{who} - {name}" if who and who.lower() not in name.lower() else name
                    return {"title": shown, "source": "LRCLIB", "lyrics": _clean_lyrics(text)}
    except Exception:
        pass

    # 2. Lyrics.ovh
    try:
        if artist:
            url = "https://api.lyrics.ovh/v1/" + urllib.parse.quote(artist) + "/" + urllib.parse.quote(title)
            data = _get_json(url)
            text = data.get("lyrics") or ""
            if text.strip():
                shown = f"{artist} - {title}"
                return {"title": shown, "source": "Lyrics.ovh", "lyrics": _clean_lyrics(text)}
        # Search the title on lyrics.ovh (artist may be unknown).
        data = _get_json("https://api.lyrics.ovh/suggest/" + urllib.parse.quote(query or title))
        items = ((data or {}).get("data") or [])[:3]
        for item in items:
            a = item.get("artist", {}).get("name") or ""
            t = item.get("title") or ""
            if not a or not t:
                continue
            url = "https://api.lyrics.ovh/v1/" + urllib.parse.quote(a) + "/" + urllib.parse.quote(t)
            try:
                d = _get_json(url)
            except Exception:
                continue
            text = d.get("lyrics") or ""
            if text.strip():
                return {"title": f"{a} - {t}", "source": "Lyrics.ovh", "lyrics": _clean_lyrics(text)}
    except Exception:
        pass
    return None


def chunk_text(text, limit=450):
    """Split long text into chat-sized chunks at line or word boundaries."""
    text = str(text or "").strip()
    if not text:
        return []
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        chunks.append(text)
    return chunks
