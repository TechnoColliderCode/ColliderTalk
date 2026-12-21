"""Track sources for the media bot: YouTube/yt-dlp, direct streams, local files.

Title rules:
- YouTube (yt-dlp) tracks: "title - uploader".
- Direct stream / local tracks: TTMediaBot order "artist - title - station"
  (empty parts are left out).
"""

import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

AUDIO_EXTS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff", ".aif",
}

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def is_url(text):
    return bool(_URL_RE.match((text or "").strip()))


def format_duration(seconds):
    try:
        seconds = int(float(seconds))
    except Exception:
        return "?"
    if seconds < 0:
        return "?"
    minutes, sec = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"


def format_track_title(track):
    """Return the display title used in the channel and in the bot status."""
    source = track.get("source")
    if source == "yt":
        title = (track.get("title") or "").strip() or (track.get("webpage_url") or track.get("url") or "Unknown")
        uploader = (track.get("uploader") or "").strip()
        if uploader:
            return f"{title} - {uploader}"
        return title
    parts = [
        (track.get("artist") or "").strip(),
        (track.get("title") or "").strip(),
        (track.get("station") or "").strip(),
    ]
    parts = [p for p in parts if p]
    return " - ".join(parts) or (track.get("url") or "Unknown")


def _finalize(track):
    track["name"] = format_track_title(track)
    return track


VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".wmv", ".flv")


def is_video_source(track):
    """True when the track can be shown as video in the shared screen."""
    if not track:
        return False
    if track.get("source") == "yt":
        return True
    if track.get("source") == "local":
        path = str(track.get("url") or "").lower()
        return path.endswith(VIDEO_EXTS)
    return False


def resolve_video_stream(track):
    """Return (url, headers) for the video stream of a track."""
    if not track:
        raise RuntimeError("No track.")
    if track.get("source") == "local":
        path = str(track.get("url") or "")
        if not os.path.isfile(path):
            raise RuntimeError("Video file not found.")
        return path, {}
    if track.get("source") == "yt":
        target = track.get("webpage_url") or track.get("url")
        if not target:
            raise RuntimeError("No YouTube URL for video.")
        opts = {
            "format": ("bestvideo[height<=360][fps<=30][ext=mp4]/"
                       "bestvideo[height<=360][ext=mp4]/"
                       "bestvideo[height<=360][fps<=30]/"
                       "bestvideo[height<=360]/bestvideo[ext=mp4]/bestvideo/best")
        }
        with _ydl(opts) as ydl:
            info = ydl.extract_info(target, download=False)
        if info and info.get("entries"):
            entries = [e for e in info["entries"] if e]
            if entries:
                info = entries[0]
        url = (info or {}).get("url")
        if not url:
            raise RuntimeError("No video stream found.")
        return url, ((info or {}).get("http_headers") or {})
    raise RuntimeError("This track has no video.")


def cookies_file():
    """Path of the imported cookies.txt, or None when it is not there."""
    path = os.path.join(config.DATA_DIR, "cookies.txt")
    return path if os.path.isfile(path) else None


def _ydl(extra=None):
    import yt_dlp
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 20,
        "format": "bestaudio/best",
        "nocheckcertificate": True,
        # Use IPv4 so the googlevideo link matches the address FFmpeg uses.
        "source_address": "0.0.0.0",
    }
    cookie = cookies_file()
    if cookie:
        opts["cookiefile"] = cookie
    if extra:
        opts.update(extra)
    return yt_dlp.YoutubeDL(opts)


def _track_from_info(info):
    if not info:
        return None
    if info.get("entries"):
        entries = [e for e in info.get("entries") or [] if e]
        if not entries:
            return None
        info = entries[0]
    title = info.get("title") or ""
    uploader = info.get("uploader") or info.get("channel") or info.get("creator") or ""
    webpage = info.get("webpage_url") or info.get("original_url") or ""
    stream = info.get("url") or ""
    if not stream and webpage:
        stream = ""
    track = {
        "source": "yt",
        "title": title,
        "uploader": uploader,
        "duration": info.get("duration"),
        "webpage_url": webpage or stream,
        "url": stream,
        "headers": info.get("http_headers") or {},
        "stream_resolved": bool(stream) and not bool(info.get("entries")),
        "artist": info.get("artist") or info.get("creator") or "",
        "station": "",
    }
    if info.get("entries") or "entries" in info:
        track["stream_resolved"] = False
    return _finalize(track)


def _entry_is_topic(entry):
    uploader = str(entry.get("uploader") or entry.get("channel") or entry.get("creator") or "")
    up = uploader.strip().lower()
    if up.endswith("- topic") or up.endswith("topic"):
        return True
    title = str(entry.get("title") or "").lower()
    return "official audio" in title


def search_youtube(query, count=1, provider="yt"):
    """Search YouTube (fast flat search). Returns a list of track dicts.

    provider='ytm' keeps only official Topic / official audio results when
    they are found (like PareKoy's YouTube Music mode).
    """
    provider = (provider or "yt").lower()
    fetch_count = max(int(count), 1)
    if provider == "ytm":
        fetch_count = max(int(count) * 5, 10)
    extra = {"extract_flat": True}
    with _ydl(extra) as ydl:
        info = ydl.extract_info(f"ytsearch{fetch_count}:{query}", download=False)
    if not info:
        return []
    entries = info.get("entries")
    if entries is None:
        entries = [info]
    entries = [e for e in entries if e]
    if provider == "ytm":
        topic_entries = [e for e in entries if _entry_is_topic(e)]
        if topic_entries:
            entries = topic_entries
    tracks = []
    for entry in entries[:max(int(count), 1)]:
        title = entry.get("title") or ""
        uploader = entry.get("uploader") or entry.get("channel") or entry.get("creator") or ""
        vid = entry.get("id") or ""
        webpage = entry.get("webpage_url") or entry.get("url") or ""
        if webpage and not is_url(webpage) and vid:
            webpage = f"https://www.youtube.com/watch?v={vid}"
        tracks.append(_finalize({
            "source": "yt",
            "title": title,
            "uploader": uploader,
            "duration": entry.get("duration"),
            "webpage_url": webpage,
            "url": "",
            "headers": {},
            "stream_resolved": False,
            "artist": "",
            "station": "",
        }))
    return tracks


def _split_icy(title_text):
    if " - " in title_text:
        artist, title = title_text.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", title_text.strip()


def probe_stream_info(url, timeout=4.0):
    """Read ICY stream metadata (StreamTitle and icy-name) from a stream URL."""
    info = {"title": "", "station": "", "stream": False}
    try:
        req = urllib.request.Request(
            url, headers={"Icy-MetaData": "1", "User-Agent": "ColliderTalk Media Box"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            station = (resp.headers.get("icy-name") or resp.headers.get("ice-name")
                       or resp.headers.get("icy-description") or "").strip()
            info["station"] = station
            ctype = (resp.headers.get("Content-Type") or "").lower()
            metaint = resp.headers.get("icy-metaint")
            if metaint or ctype.startswith(("audio/", "application/ogg", "application/octet-stream")):
                info["stream"] = True
            if not metaint:
                return info
            interval = int(metaint)
            if interval <= 0 or interval > 1024 * 1024:
                return info
            resp.read(interval)
            count_byte = resp.read(1)
            if not count_byte:
                return info
            length = count_byte[0] * 16
            if length <= 0:
                return info
            meta = resp.read(length).decode("utf-8", "replace")
        match = re.search(r"StreamTitle='(.*?)';", meta, re.DOTALL)
        if match:
            info["title"] = match.group(1).strip()
    except Exception:
        return info
    return info


def probe_icy(url, timeout=4.0):
    """Read ICY stream metadata (StreamTitle) from a Shoutcast/Icecast URL."""
    return probe_stream_info(url, timeout=timeout).get("title") or None


def looks_like_stream_url(url):
    """True for common Icecast/AzuraCast direct stream link forms."""
    try:
        parsed = urllib.parse.urlparse((url or "").strip())
        if parsed.scheme.lower() not in ("http", "https"):
            return False
        path = (parsed.path or "").lower().rstrip("/")
        if not path:
            return False
        if "/listen/" in path:
            return True
        last = path.rsplit("/", 1)[-1]
        if last.startswith(("listen", "stream", "radio")):
            return True
        # Direct audio/mount links (AzuraCast / Icecast / Shoutcast).
        if last.endswith((".mp3", ".aac", ".ogg", ".opus", ".m3u", ".pls")):
            return True
        return False
    except Exception:
        return False


def _is_youtube_url(url):
    try:
        host = (urllib.parse.urlparse((url or "").strip()).hostname or "").lower()
        return host in ("youtube.com", "www.youtube.com", "m.youtube.com",
                        "music.youtube.com", "youtu.be")
    except Exception:
        return False


def track_from_direct_url(url, probe=True, info=None):
    """Build a track for a direct/raw audio stream (Icecast, Shoutcast, etc.)."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc or ""
    station = host
    artist, title = "", ""
    if probe or info is not None:
        if info is None:
            info = probe_stream_info(url)
        info = info or {}
        if info.get("station"):
            station = info["station"]
        if info.get("title"):
            artist, title = _split_icy(info["title"])
    return _finalize({
        "source": "url",
        "url": url,
        "title": title or station or url,
        "artist": artist,
        "station": station,
        "station_name": station,
        "duration": None,
        "headers": {},
        "stream_resolved": True,
        "radio": True,
    })


def track_from_local(path):
    """Build a track for a local audio file."""
    base = os.path.basename(path)
    stem, _ext = os.path.splitext(base)
    stem = stem.strip() or base
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        artist, title = artist.strip(), title.strip()
    else:
        artist, title = "", stem
    return _finalize({
        "source": "local",
        "url": path,
        "title": title,
        "artist": artist,
        "station": "",
        "duration": None,
        "headers": {},
        "stream_resolved": True,
    })


def scan_local(path):
    """Return a list of tracks for a local file or a folder of audio files."""
    path = os.path.expanduser((path or "").strip().strip('"'))
    if not path:
        return []
    if os.path.isfile(path):
        return [track_from_local(path)]
    if not os.path.isdir(path):
        return []
    files = []
    for name in sorted(os.listdir(path)):
        full = os.path.join(path, name)
        if os.path.isfile(full) and os.path.splitext(name)[1].lower() in AUDIO_EXTS:
            files.append(full)
    return [track_from_local(f) for f in files]


def resolve_play(arg, direct=False, provider="yt"):
    """Resolve a play command argument into one track.

    direct=True  -> raw stream URL (ICY metadata, no yt-dlp).
    direct=False -> URL through yt-dlp, or a YouTube search.
    provider     -> 'yt' (all YouTube) or 'ytm' (Topic / official audio first).
    """
    arg = (arg or "").strip()
    if not arg:
        return None
    if direct:
        if not is_url(arg):
            return None
        return track_from_direct_url(arg)
    if is_url(arg):
        if looks_like_stream_url(arg):
            # AzuraCast / Icecast / Shoutcast links: play directly and poll
            # metadata. Do not let yt-dlp turn them into a normal track.
            return track_from_direct_url(arg)
        stream_info = None
        if not _is_youtube_url(arg):
            # Check the response for audio/ICY headers. This finds Icecast
            # mounts without a file extension, like /ERN-KNA.
            stream_info = probe_stream_info(arg, timeout=4.0)
            if stream_info.get("stream"):
                return track_from_direct_url(arg, probe=False, info=stream_info)
        try:
            with _ydl() as ydl:
                info = ydl.extract_info(arg, download=False)
            track = _track_from_info(info)
            if track and track.get("url"):
                track["stream_resolved"] = True
                return track
        except Exception:
            # Fall back to a direct stream URL (radio link without yt-dlp support).
            return track_from_direct_url(arg, info=stream_info)
    local = os.path.expanduser(arg.strip('"'))
    if os.path.isfile(local):
        return track_from_local(local)
    tracks = search_youtube(arg, 1, provider=provider)
    return tracks[0] if tracks else None


def resolve_for_playlist(arg):
    """Resolve a URL or search into a list of tracks (for playlists)."""
    arg = (arg or "").strip()
    if not arg:
        return []
    if is_url(arg):
        try:
            with _ydl({"noplaylist": False, "extract_flat": True}) as ydl:
                info = ydl.extract_info(arg, download=False)
            if info and info.get("entries"):
                out = []
                for e in info.get("entries") or []:
                    if not e:
                        continue
                    webpage = e.get("webpage_url") or e.get("url") or ""
                    vid = e.get("id") or ""
                    if webpage and not is_url(webpage) and vid:
                        webpage = f"https://www.youtube.com/watch?v={vid}"
                    out.append(_finalize({
                        "source": "yt",
                        "title": e.get("title") or "",
                        "uploader": e.get("uploader") or e.get("channel") or "",
                        "duration": e.get("duration"),
                        "webpage_url": webpage,
                        "url": "",
                        "headers": {},
                        "stream_resolved": False,
                        "artist": "",
                        "station": "",
                    }))
                if out:
                    return out
        except Exception:
            pass
    track = resolve_play(arg)
    return [track] if track else []


def ensure_stream(track):
    """Make sure the track has a playable direct URL. Raises on failure."""
    if not track:
        raise RuntimeError("No track.")
    if track.get("source") == "yt" and (not track.get("url") or not track.get("stream_resolved")):
        target = track.get("webpage_url") or track.get("url")
        if not target:
            raise RuntimeError("No URL for track.")
        with _ydl() as ydl:
            info = ydl.extract_info(target, download=False)
        if info and info.get("entries"):
            entries = [e for e in info["entries"] if e]
            if entries:
                info = entries[0]
        url = (info or {}).get("url")
        if not url:
            raise RuntimeError("No audio stream found.")
        track["url"] = url
        track["headers"] = (info or {}).get("http_headers") or track.get("headers") or {}
        if info.get("title") and not track.get("title"):
            track["title"] = info.get("title") or ""
        if info.get("uploader") and not track.get("uploader"):
            track["uploader"] = info.get("uploader") or ""
        track["stream_resolved"] = True
        _finalize(track)
    if not track.get("url"):
        raise RuntimeError("No URL for track.")
    return track


def download_track(track, out_dir, video=False):
    """Download a track with yt-dlp. Returns the output file path."""
    import yt_dlp
    from screen_recorder import find_ffmpeg
    target = track.get("webpage_url") or track.get("url")
    if not target:
        raise RuntimeError("No URL for track.")
    if track.get("source") == "local" and os.path.isfile(target):
        return target
    if track.get("source") == "radio":
        raise RuntimeError("Radio streams cannot be downloaded.")
    os.makedirs(out_dir, exist_ok=True)
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "outtmpl": os.path.join(out_dir, "%(title).120s.%(ext)s"),
        "nocheckcertificate": True,
        "windowsfilenames": True,
    }
    cookie = cookies_file()
    if cookie:
        opts["cookiefile"] = cookie
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = os.path.dirname(ffmpeg) or ffmpeg
    if video:
        opts["format"] = "bestvideo[height<=720]+bestaudio/best[height<=720]/best"
        opts["merge_output_format"] = "mp4"
    else:
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(target, download=True)
        path = ydl.prepare_filename(info)
    if not video:
        base, _ext = os.path.splitext(path)
        for cand in (base + ".mp3", base + ".m4a", base + ".opus", base + ".webm", base + ".ogg"):
            if os.path.isfile(cand):
                return cand
    if os.path.isfile(path):
        return path
    files = [os.path.join(out_dir, n) for n in os.listdir(out_dir) if os.path.isfile(os.path.join(out_dir, n))]
    if files:
        return max(files, key=os.path.getmtime)
    raise RuntimeError("Download did not create a file.")


def download_playlist_tracks(tracks, fmt="audio"):
    """Download tracks to a zip in a temp folder. Returns (zip_path, count)."""
    import zipfile
    import tempfile
    import shutil
    work = tempfile.mkdtemp(prefix="ct_playlist_")
    ok = 0
    for i, track in enumerate(tracks, start=1):
        try:
            sub = os.path.join(work, f"{i:02d}")
            os.makedirs(sub, exist_ok=True)
            p = download_track(dict(track), sub, video=(fmt == "video"))
            if os.path.isfile(p) and os.path.dirname(os.path.abspath(p)) != os.path.abspath(work):
                dest = os.path.join(work, os.path.basename(p))
                if os.path.exists(dest):
                    base, ext = os.path.splitext(dest)
                    dest = base + f"_{i}" + ext
                shutil.move(p, dest)
            ok += 1
        except Exception as exc:
            print(f"[playlist download] {i}: {exc}")
    if ok == 0:
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError("Could not download any track.")
    zip_path = os.path.join(tempfile.gettempdir(), f"playlist_{int(time.time())}.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(os.listdir(work)):
            full = os.path.join(work, name)
            if os.path.isfile(full):
                zf.write(full, name)
    shutil.rmtree(work, ignore_errors=True)
    return zip_path, ok


def related_youtube(track, provider="yt"):
    """Return a related YouTube track for autoplay, or None."""
    try:
        if track.get("source") != "yt":
            return None
        webpage = track.get("webpage_url") or ""
        match = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", webpage)
        if not match:
            return None
        vid = match.group(1)
        mix_url = f"https://www.youtube.com/watch?v={vid}&list=RD{vid}"
        with _ydl({"noplaylist": False, "extract_flat": True}) as ydl:
            info = ydl.extract_info(mix_url, download=False)
        entries = [e for e in ((info or {}).get("entries") or []) if e]
        if (provider or "yt").lower() == "ytm":
            topic_entries = [e for e in entries if _entry_is_topic(e)]
            if topic_entries:
                entries = topic_entries
        for e in entries:
            eid = e.get("id") or ""
            if eid == vid:
                continue
            if str(e.get("title") or "").strip().lower() in ("[deleted video]", "[private video]"):
                continue
            return _finalize({
                "source": "yt",
                "title": e.get("title") or "",
                "uploader": e.get("uploader") or e.get("channel") or "",
                "duration": e.get("duration"),
                "webpage_url": e.get("webpage_url") or f"https://www.youtube.com/watch?v={eid}",
                "url": "",
                "headers": {},
                "stream_resolved": False,
                "artist": "",
                "station": "",
            })
    except Exception:
        return None
    return None
