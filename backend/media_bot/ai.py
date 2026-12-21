"""AI assistant command (same public endpoint used by PareKoy Music Bot)."""

import json
import ssl
import time
import urllib.parse
import urllib.request

_API_URL = "https://gemini-3-flash-api-sujan.vercel.app/"


def ask_ai(question):
    """Ask the AI a question. Returns the answer text or an error message."""
    question = (question or "").strip()
    if not question:
        return None
    encoded = urllib.parse.quote(question, safe="")
    url = _API_URL + encoded
    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    answer = None
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, context=ctx, timeout=20) as r:
                data = json.loads(r.read().decode("utf-8"))
            answer = (data.get("response") or "").strip()
            break
        except Exception as exc:
            last = exc
            if attempt < 2:
                time.sleep(2)
    if answer is None:
        return f"AI error: {last}"
    if not answer:
        return "The AI did not give an answer."
    return answer
