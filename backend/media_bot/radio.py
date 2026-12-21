"""Radio Browser, NOAA Weather Radio and EAS helpers."""

import html
import json
import re
import ssl
import urllib.parse
import urllib.request

from media_bot import sources

RADIO_MIRRORS = [
    "https://de1.api.radio-browser.info",
    "https://at1.api.radio-browser.info",
    "https://nl1.api.radio-browser.info",
]

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

# NOAA Weather Radio station list: id/callsign -> stream name.
# Streams are found through Radio Browser by callsign/name.
NOAA_STATIONS = {
    "KEC60": "NOAA Weather Radio KEC60 (San Francisco, CA)",
    "KHB36": "NOAA Weather Radio KHB36 (Washington, DC)",
    "KWO35": "NOAA Weather Radio KWO35 (New York, NY)",
    "KEC73": "NOAA Weather Radio KEC73 (Chicago, IL)",
    "KHB40": "NOAA Weather Radio KHB40 (Boston, MA)",
    "KEC56": "NOAA Weather Radio KEC56 (Los Angeles, CA)",
    "WXJ75": "NOAA Weather Radio WXJ75 (Houston, TX)",
    "KEC55": "NOAA Weather Radio KEC55 (Dallas, TX)",
    "KIG86": "NOAA Weather Radio KIG86 (Miami, FL)",
    "KHB47": "NOAA Weather Radio KHB47 (Atlanta, GA)",
}


def _radio_get(path, timeout=12):
    last = None
    for base in RADIO_MIRRORS:
        try:
            req = urllib.request.Request(
                base + path,
                headers={"User-Agent": "ColliderTalkMediaBox/1.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as exc:
            last = exc
    raise last or RuntimeError("Radio Browser is not available.")


def _clean_station(st):
    if not isinstance(st, dict):
        return None
    url = (st.get("url_resolved") or st.get("url") or "").strip()
    name = (st.get("name") or "").strip()
    if not url or not name:
        return None
    return {
        "uuid": str(st.get("stationuuid") or ""),
        "name": name,
        "url": url,
        "codec": (st.get("codec") or "").strip(),
        "bitrate": st.get("bitrate") or 0,
        "country": (st.get("country") or "").strip(),
        "state": (st.get("state") or "").strip(),
        "tags": (st.get("tags") or "").strip(),
        "language": (st.get("language") or "").strip(),
        "votes": st.get("votes") or 0,
    }


def _search_stations(query, limit=15):
    q = urllib.parse.quote(str(query or "").strip())
    data = _radio_get(f"/json/stations/search?search={q}&hidebroken=true&order=votes&reverse=true&limit={int(limit)}")
    out = []
    for st in data or []:
        c = _clean_station(st)
        if c:
            out.append(c)
    return out


def resolve_radio(arg, band="fm"):
    """Resolve an FM/AM station query into a playable radio track."""
    arg = (arg or "").strip()
    if not arg:
        return None, "Usage: rf <frequency or station id>" if band == "fm" else "Usage: ra <frequency or station id>"
    stations = []
    # Direct station id (Radio Browser UUID).
    if re.fullmatch(r"[0-9a-fA-F-]{36}", arg):
        try:
            data = _radio_get(f"/json/stations/byuuid/{urllib.parse.quote(arg)}")
            stations = [c for c in (_clean_station(s) for s in (data or [])) if c]
        except Exception:
            stations = []
    if not stations:
        queries = [arg]
        low = arg.lower()
        if re.fullmatch(r"\d+(\.\d+)?", arg):
            queries = [f"{arg}", f"{arg} {band.upper()}", f"{band.upper()} {arg}"]
        elif band == "am" and "am" not in low.split():
            queries.append(arg + " AM")
        seen = set()
        for q in queries:
            try:
                found = _search_stations(q, 20)
            except Exception:
                found = []
            for st in found:
                if st["uuid"] in seen:
                    continue
                seen.add(st["uuid"])
                stations.append(st)
            if stations:
                break
    if not stations:
        return None, f"No {band.upper()} radio station found for: {arg}"

    # Prefer stations that mention the requested frequency, then votes.
    def score(st):
        name_tags = (st["name"] + " " + st["tags"] + " " + st["country"]).lower()
        s = int(st.get("votes") or 0)
        if arg.lower() in name_tags:
            s += 5000
        if band in name_tags:
            s += 500
        if band == "am" and re.search(r"\bam\b", name_tags):
            s += 500
        if band == "fm" and re.search(r"\bfm\b", name_tags):
            s += 500
        if st.get("codec", "").upper() in ("MP3", "AAC", "AAC+", "OGG"):
            s += 100
        return s

    stations.sort(key=score, reverse=True)
    st = stations[0]
    label = f"{band.upper()}"
    track = {
        "source": "radio",
        "url": st["url"],
        "title": st["name"],
        "artist": "",
        "station": label,
        "station_name": st["name"],
        "duration": None,
        "headers": {"User-Agent": "ColliderTalk Media Box"},
        "stream_resolved": True,
        "radio": True,
        "radio_band": band,
        "stationuuid": st["uuid"],
        "radio_country": st["country"],
    }
    sources._finalize(track)
    return track, None


WEATHERRADIO_STATS_URL = "https://icestats.weatherradio.org/status-json.xsl"
WEATHERRADIO_TRANSMITTERS_URL = "https://transmitters.weatherradio.org/"
NOAA_WEATHER_ORG_URL = "https://noaaweatherradio.org/"


def _http_text(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (ColliderTalk Media Box)"})
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
        return resp.read().decode("utf-8", "replace")


def _wx_tokens(arg):
    return [t for t in re.split(r"[^a-z0-9.]+", str(arg or "").lower()) if t]


def _wx_callsign(text):
    m = re.search(r"\b([KW][A-Z]{1,3}[0-9]{2,4})\b", str(text or "").upper())
    return m.group(1) if m else ""


def _wx_best_match(candidates, arg):
    q = str(arg or "").strip().lower()
    tokens = _wx_tokens(q)
    best = None
    best_score = 0
    for cand in candidates:
        hay = " ".join(str(cand.get(k) or "") for k in
                       ("name", "callsign", "location", "origin")).lower()
        callsign = str(cand.get("callsign") or "").lower()
        score = 0
        if q and q == callsign:
            score += 10000
        if q and q in hay:
            score += 5000
        matched = sum(1 for t in tokens if t in hay)
        if tokens and matched == len(tokens):
            score += 1000
        elif matched:
            score += 100 * matched
        if score > best_score:
            best, best_score = cand, score
    return best


def _weatherradio_live_sources():
    """Live weather streams from weatherradio.org (clean direct CDN)."""
    data = json.loads(_http_text(WEATHERRADIO_STATS_URL))
    sources = (data.get("icestats") or {}).get("source") or []
    if isinstance(sources, dict):
        sources = [sources]
    out = []
    for src in sources:
        if not isinstance(src, dict):
            continue
        url = str(src.get("listenurl") or "").strip()
        if not url:
            continue
        name = str(src.get("server_name") or "").strip()
        base = urllib.parse.urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
        callsign = _wx_callsign(base + " " + name) or base.split("-")[0].upper()
        label = name or callsign or base
        out.append({
            "url": url,
            "name": label,
            "callsign": callsign,
            "location": label,
            "origin": "weatherradio.org",
        })
    return out


def _weatherradio_callsign_for(arg):
    """Look up a weatherradio.org callsign from its transmitter list."""
    data = json.loads(_http_text(WEATHERRADIO_TRANSMITTERS_URL, timeout=20))
    txs = data.get("transmitters") or {}
    if not isinstance(txs, dict):
        return ""
    q = str(arg or "").strip().lower()
    tokens = _wx_tokens(q)
    for cs, info in txs.items():
        if not isinstance(info, dict):
            continue
        fields = [cs, info.get("CALLSIGN"), info.get("SITENAME"), info.get("SITELOC"),
                  info.get("STATE"), info.get("ST"), info.get("FREQ")]
        hay = " ".join(str(f or "") for f in fields).lower()
        if q == str(cs).lower() or (tokens and all(t in hay for t in tokens)):
            return str(info.get("CALLSIGN") or cs).upper()
    return ""


def _noaaweather_org_entries():
    """Station stream links from noaaweatherradio.org."""
    page = _http_text(NOAA_WEATHER_ORG_URL, timeout=20)
    items = re.findall(r'<li\s+data-path="([^"]+)"[^>]*>(.*?)</li>', page, re.S | re.I)
    out = []
    for path, body in items:
        path = html.unescape(str(path or "").strip())
        if "wxradio.org/" not in path.lower():
            continue
        base = path.rstrip("/").rsplit("/", 1)[-1]
        callsign = _wx_callsign(base)
        if not callsign:
            continue
        text = html.unescape(re.sub(r"<[^>]+>", " ", body))
        text = " ".join(text.replace("&starf;", "").split())
        out.append({
            "url": path,
            "name": text or callsign,
            "callsign": callsign,
            "location": text,
            "origin": "noaaweatherradio.org",
        })
    return out


def _weather_stream_track(url, station_name, source_name):
    track = {
        "source": "radio",
        "url": url,
        "title": station_name,
        "artist": "",
        "station": "NOAA Weather",
        "station_name": station_name,
        "duration": None,
        "headers": {"User-Agent": "ColliderTalk Media Box"},
        "stream_resolved": True,
        "radio": True,
        "radio_band": "wx",
        "weather_source": source_name,
    }
    sources._finalize(track)
    return track


def resolve_weather(arg):
    """Resolve a NOAA Weather Radio station id or query into a radio track."""
    arg = (arg or "").strip()
    if not arg:
        return None, "Usage: Wx <station id>  (example: Wx KEC60)"

    # Prefer the clean direct streams from weatherradio.org and noaaweatherradio.org.
    try:
        live = _weatherradio_live_sources()
    except Exception:
        live = []
    match = _wx_best_match(live, arg)
    if match is None and live:
        try:
            callsign = _weatherradio_callsign_for(arg)
        except Exception:
            callsign = ""
        if callsign:
            match = next((c for c in live if c.get("callsign") == callsign), None)
    if match:
        return _weather_stream_track(match["url"], match["name"], "weatherradio.org"), None
    try:
        noaa_entries = _noaaweather_org_entries()
    except Exception:
        noaa_entries = []
    match = _wx_best_match(noaa_entries, arg)
    if match:
        return _weather_stream_track(match["url"], match["name"], "noaaweatherradio.org"), None

    queries = []
    callsign = arg.upper()
    if callsign in NOAA_STATIONS:
        queries = [callsign.replace("", " ").strip(), "NOAA " + callsign, callsign]
    elif re.fullmatch(r"[0-9a-fA-F-]{36}", arg):
        try:
            data = _radio_get(f"/json/stations/byuuid/{urllib.parse.quote(arg)}")
            stations = [c for c in (_clean_station(s) for s in (data or [])) if c]
            if stations:
                return _weather_track(stations[0]), None
        except Exception:
            pass
        return None, f"No weather radio station found for: {arg}"
    else:
        queries = [arg, "NOAA " + arg, "weather radio " + arg]
    stations = []
    seen = set()
    for q in queries:
        try:
            found = _search_stations(q, 20)
        except Exception:
            found = []
        for st in found:
            if st["uuid"] in seen:
                continue
            seen.add(st["uuid"])
            text = (st["name"] + " " + st["tags"]).lower()
            if "noaa" in text or "weather" in text or "nwr" in text:
                stations.append(st)
        if stations:
            break
    if not stations:
        # Last try: any station matching the query.
        for q in queries:
            try:
                stations = _search_stations(q, 10)
            except Exception:
                stations = []
            if stations:
                break
    if not stations:
        return None, f"No NOAA weather radio station found for: {arg}"
    best = stations[0]
    for st in stations:
        if arg.lower() in (st["name"] + " " + st["tags"]).lower():
            best = st
            break
    return _weather_track(best), None


def _weather_track(st):
    track = {
        "source": "radio",
        "url": st["url"],
        "title": st["name"],
        "artist": "",
        "station": "NOAA Weather",
        "station_name": st["name"],
        "duration": None,
        "headers": {"User-Agent": "ColliderTalk Media Box"},
        "stream_resolved": True,
        "radio": True,
        "radio_band": "wx",
        "stationuuid": st["uuid"],
        "radio_country": st["country"],
    }
    sources._finalize(track)
    return track


# ---------------------------------------------------------------------- EAS
_WARNING_WORDS = (
    "tornado warning", "severe thunderstorm warning", "flash flood warning",
    "winter storm warning", "extreme wind warning", "storm surge warning",
    "hurricane warning", "tropical storm warning", "blizzard warning",
    "ice storm warning", "dust storm warning", "snow squall warning",
    "red flag warning", "high wind warning", "heat advisory warning",
    "conditional - tornado warning", "emergency alert", "eas alert",
    "civil emergency message", "tsunami warning", "volcano warning",
    "freeze warning", "hard freeze warning", "gale warning",
)
_WATCH_WORDS = (
    "tornado watch", "severe thunderstorm watch", "flash flood watch",
    "winter storm watch", "hurricane watch", "tropical storm watch",
    "fire weather watch", "flood watch", "wind chill watch",
)
_ADVISORY_WORDS = (
    "warning", "watch", "advisory", "statement",
)


def detect_eas(text):
    """Find an EAS alert in stream title / text.

    Returns (level, matched_word) where level is 'warning', 'watch' or
    'advisory', or (None, None) when nothing matches.
    """
    low = (text or "").strip().lower()
    if not low:
        return None, None
    for word in _WARNING_WORDS:
        if word in low:
            return "warning", word
    for word in _WATCH_WORDS:
        if word in low:
            return "watch", word
    for word in _ADVISORY_WORDS:
        if word in low:
            return "advisory", word
    return None, None


def station_display_line(st):
    parts = [st.get("name") or "Unknown"]
    band = str(st.get("radio_band") or "").upper()
    if band:
        parts.append(band)
    if st.get("radio_country"):
        parts.append(st.get("radio_country"))
    return " - ".join(parts)


# ---------------------------------------------------------------------- metadata
def _split_stream_title(text):
    text = (text or "").strip()
    if " - " in text:
        a, t = text.split(" - ", 1)
        return a.strip(), t.strip()
    if " – " in text:
        a, t = text.split(" – ", 1)
        return a.strip(), t.strip()
    return "", text


def _azuracast_payload(url, timeout=4.0):
    """Try the public AzuraCast now-playing API for an AzuraCast stream URL."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
        if not parsed.scheme or not parsed.netloc:
            return None
        m = re.search(r"/listen/([^/?#]+)", parsed.path)
        candidates = []
        if m:
            shortcode = urllib.parse.quote(m.group(1))
            candidates.append(f"{parsed.scheme}://{parsed.netloc}/api/nowplaying/{shortcode}")
        candidates.append(f"{parsed.scheme}://{parsed.netloc}/api/nowplaying")
        for api in candidates:
            try:
                req = urllib.request.Request(
                    api, headers={"User-Agent": "ColliderTalkMediaBox/1.0", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
            except Exception:
                continue
            stations = data if isinstance(data, list) else [data]
            for st in stations:
                if not isinstance(st, dict):
                    continue
                np = st.get("now_playing") or {}
                song = np.get("song") or {}
                artist = str(song.get("artist") or "").strip()
                title = str(song.get("title") or "").strip()
                text = str(song.get("text") or "").strip()
                if not artist and not title and text:
                    artist, title = _split_stream_title(text)
                station_name = str((st.get("station") or {}).get("name") or "").strip()
                if not (artist or title):
                    continue
                if not text:
                    text = f"{artist} - {title}" if artist and title else (title or artist)
                return {"artist": artist, "title": title, "station": station_name, "raw": text}
    except Exception:
        return None
    return None


def radio_metadata(track):
    """Get current radio metadata. Returns dict or None.

    Uses the AzuraCast now-playing API first (it does not open a second
    stream connection), then falls back to ICY StreamTitle.
    """
    url = str((track or {}).get("url") or "")
    if not url:
        return None
    meta = _azuracast_payload(url)
    if meta:
        return meta
    info = sources.probe_stream_info(url, timeout=4.0)
    title_text = (info.get("title") or "").strip()
    if title_text:
        artist, title = _split_stream_title(title_text)
        station = (info.get("station") or (track or {}).get("station_name")
                   or (track or {}).get("station") or "")
        return {"artist": artist, "title": title,
                "station": str(station).strip(),
                "raw": title_text}
    return None


def apply_radio_metadata(track, meta):
    """Update a radio track with metadata. Returns True when the name changed."""
    if not track or not meta:
        return False
    old = track.get("name")
    station = str(meta.get("station") or track.get("station_name") or track.get("title") or "").strip()
    if station:
        track["station_name"] = station
    artist = str(meta.get("artist") or "").strip()
    title = str(meta.get("title") or "").strip()
    if not title and not artist:
        raw = str(meta.get("raw") or "").strip()
        if raw:
            artist, title = _split_stream_title(raw)
    if not artist and not title:
        return False
    track["artist"] = artist
    track["title"] = title
    song = f"{artist} {title}".strip() if artist else title
    band = str(track.get("station") or "").strip()
    label = station or band
    if label and song.lower() != label.lower():
        track["name"] = f"{song} | {label}"
    else:
        track["name"] = song or label
    return track.get("name") != old
