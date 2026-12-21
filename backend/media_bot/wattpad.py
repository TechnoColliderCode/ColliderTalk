"""Wattpad story reader for the media bot (public story pages)."""

import html
import json
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import config

_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as resp:
        return resp.read().decode("utf-8", "replace")


class _TextExtractor:
    pass


def _html_to_text(raw):
    """Convert chapter HTML to plain text."""
    s = str(raw or "")
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</p\s*>", "\n\n", s)
    s = re.sub(r"(?i)<p[^>]*>", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = s.replace("\xa0", " ")
    lines = [ln.rstrip() for ln in s.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out = []
    blank = False
    for ln in lines:
        if ln.strip():
            out.append(ln.strip())
            blank = False
        elif not blank:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def _part_ids_from_html(html_text, story_id):
    ids = []
    # JSON in the page often has "parts":[{"id":123,...}]
    for m in re.finditer(r'"partId"\s*:\s*(\d+)', html_text):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    for m in re.finditer(r'data-p-id="(\d+)"', html_text):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    for m in re.finditer(r'/read/[^"\']*?(\d{4,})', html_text):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    for m in re.finditer(r'"id"\s*:\s*(\d{5,})\s*,\s*"title"', html_text):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    return ids


def _story_parts(url):
    """Return (story_title, [part_id, ...])."""
    html_text = _get(url)
    title = ""
    m = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', html_text)
    if not m:
        m = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.DOTALL | re.IGNORECASE)
    if m:
        title = html.unescape(m.group(1)).strip()
        title = re.sub(r"\s*[-|]\s*Wattpad\s*$", "", title, flags=re.IGNORECASE).strip()
    ids = _part_ids_from_html(html_text, "")
    if not ids:
        # Try the parts API (varies by story; ignore failures).
        m = re.search(r"wattpad\.com/(?:story|stories)/(\d+)", url)
        sid = m.group(1) if m else ""
        if sid:
            for api in (
                f"https://www.wattpad.com/api/v3/stories/{sid}?fields=parts(id,title)",
                f"https://www.wattpad.com/apiv2/info?id={sid}",
            ):
                try:
                    data = _get(api)
                    for pm in re.finditer(r'"id"\s*:\s*(\d{4,})', data):
                        if pm.group(1) not in ids:
                            ids.append(pm.group(1))
                    if ids:
                        break
                except Exception:
                    continue
    return title, ids


def fetch_story(url):
    """Download a Wattpad story. Returns (title, text). Raises on failure."""
    url = (url or "").strip()
    if "wattpad.com" not in url.lower():
        raise ValueError("Invalid Wattpad link.")
    title, ids = _story_parts(url)
    if not title:
        title = "Wattpad Story"
    chunks = []
    for pid in ids:
        try:
            raw = _get(f"https://www.wattpad.com/apiv2/storytext?id={pid}")
        except Exception:
            continue
        text = _html_to_text(raw)
        if text:
            chunks.append(text)
    if not chunks:
        # The /v/ reader page can contain the chapter HTML directly.
        try:
            raw = _get(url)
            text = _html_to_text(raw)
            if len(text) > 400:
                chunks = [text]
        except Exception:
            pass
    if not chunks:
        raise RuntimeError("Could not read the story text from Wattpad.")
    full = (title + "\n\n" + ("\n\n" + ("\n\n" + "-" * 40 + "\n\n").join(chunks))).strip() + "\n"
    return title, full


def save_story(title, text):
    folder = os.path.join(config.DATA_DIR, "wattpad")
    os.makedirs(folder, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 _.-]+", "_", title).strip()[:60] or "wattpad_story"
    path = os.path.join(folder, safe + ".txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path
