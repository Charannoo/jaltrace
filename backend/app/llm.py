"""
Optional AI understanding layer.

If GEMINI_API_KEY is set, utterances are classified by Gemini with a strict
JSON schema. If the key is missing, the call fails, or the answer is
malformed, JalTrace silently falls back to the keyless rules parser.
The app never requires a key to start or to complete the core flow.
"""
from __future__ import annotations

import json
import os
import urllib.request

from . import parser

PROMPT = """You classify a resident's spoken report about their household water supply in India.
The text may be English, Hindi, Telugu, or code-mixed. Reply ONLY with JSON:
{"state": "none" | "low" | "normal", "muddy": true|false, "since": string|null}
state: none = no water at all; low = water comes but weak/low pressure/trickle; normal = water is fine.
muddy = water is dirty, muddy, discoloured or smells.
Text: """


def status() -> dict:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key and not key.startswith("your_"):
        return {"enabled": True, "provider": "gemini", "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")}
    return {"enabled": False, "provider": None, "message": "key not set - using keyless trilingual rules parser"}


def _gemini(text: str) -> dict | None:
    st = status()
    if not st["enabled"]:
        return None
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/{st['model']}:generateContent"
           f"?key={os.environ['GEMINI_API_KEY'].strip()}")
    body = json.dumps({
        "contents": [{"parts": [{"text": PROMPT + text}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read())
        raw = data["candidates"][0]["content"]["parts"][0]["text"]
        out = json.loads(raw)
        if out.get("state") not in ("none", "low", "normal"):
            return None
        return out
    except Exception:
        return None


def understand(text: str) -> dict:
    """Rules first (always available); AI refines when a key is configured."""
    result = parser.parse(text)
    ai = _gemini(text)
    if ai:
        result.update({
            "state": ai["state"],
            "muddy": bool(ai.get("muddy")) or result["muddy"],
            "since": ai.get("since") or result["since"],
            "engine": "gemini",
            "confidence": 0.9,
        })
    return result
