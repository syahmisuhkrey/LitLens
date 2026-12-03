"""
Custom, lightweight model router (no provider SDKs, just HTTP).

To add another model: write an `async def _name(client, prompt, image_b64, mime) -> str`
function, then register it in PROVIDERS. Order is set by MODEL_PROVIDERS in .env.
"""
import base64
import json
import re

import httpx

from . import config


class ProviderError(Exception):
    pass


SCAN_PROMPT = """You are reading a photo of books on a shelf (spines and/or covers).
List every book whose title you can read. For each, give the title, the author if it is
visible or you are confident you know it (otherwise an empty string), and a confidence
from 0 to 1 for how sure you are of the title reading.
Do not invent books you cannot see. Fix obvious OCR slips (e.g. 'Harry Pottor' -> 'Harry Potter').
Return ONLY JSON in exactly this shape:
{"books":[{"title":"","author":"","confidence":0.0}]}"""


# ---------- providers ----------
async def _gemini(client: httpx.AsyncClient, prompt: str, image_b64: str, mime: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {
        "contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": mime, "data": image_b64}}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }
    r = await client.post(url, json=body, headers={"x-goog-api-key": config.GEMINI_API_KEY})
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


async def _claude(client: httpx.AsyncClient, prompt: str, image_b64: str, mime: str) -> str:
    body = {
        "model": config.CLAUDE_MODEL,
        "max_tokens": 2000,
        "temperature": 0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": mime, "data": image_b64}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
    }
    headers = {"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"}
    r = await client.post("https://api.anthropic.com/v1/messages", json=body, headers=headers)
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")


PROVIDERS = {
    "gemini": (lambda: config.GEMINI_API_KEY, _gemini),
    "claude": (lambda: config.ANTHROPIC_API_KEY, _claude),
}

DEMO_BOOKS = [
    {"title": "The Hobbit", "author": "J.R.R. Tolkien", "confidence": 0.95},
    {"title": "Dune", "author": "Frank Herbert", "confidence": 0.93},
    {"title": "Atomic Habits", "author": "James Clear", "confidence": 0.9},
    {"title": "Sapiens", "author": "Yuval Noah Harari", "confidence": 0.9},
    {"title": "Pride and Prejudice", "author": "Jane Austen", "confidence": 0.88},
    {"title": "The Alchemist", "author": "Paulo Coelho", "confidence": 0.86},
    {"title": "Gone Girl", "author": "Gillian Flynn", "confidence": 0.8},
    {"title": "Thinking, Fast and Slow", "author": "Daniel Kahneman", "confidence": 0.8},
    {"title": "Zxqv Unreadable Spine", "author": "", "confidence": 0.3},
]


# ---------- parsing ----------
def parse_books(text: str) -> list[dict]:
    text = re.sub(r"```(?:json)?", "", text).strip()
    data = None
    for open_c, close_c in (("{", "}"), ("[", "]")):
        s, e = text.find(open_c), text.rfind(close_c)
        if s != -1 and e > s:
            try:
                data = json.loads(text[s : e + 1])
                break
            except json.JSONDecodeError:
                continue
    if data is None:
        raise ProviderError("Model did not return valid JSON")
    rows = data.get("books", []) if isinstance(data, dict) else data
    books = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title", "")).strip()
        if not title:
            continue
        try:
            conf = max(0.0, min(1.0, float(row.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        books.append({"title": title, "author": str(row.get("author", "") or "").strip(), "confidence": conf})
    return books


# ---------- public API ----------
async def extract_books(image_bytes: bytes, mime: str = "image/jpeg") -> tuple[list[dict], str]:
    """Returns (books, provider_name). Tries providers in order, then demo mode if allowed."""
    b64 = base64.b64encode(image_bytes).decode()
    errors: list[str] = []
    async with httpx.AsyncClient(timeout=config.MODEL_TIMEOUT) as client:
        for name in config.MODEL_PROVIDERS:
            entry = PROVIDERS.get(name)
            if not entry or not entry[0]():
                continue
            try:
                text = await entry[1](client, SCAN_PROMPT, b64, mime)
                return parse_books(text), name
            except Exception as exc:  # try the next provider
                errors.append(f"{name}: {exc}")
    if config.DEMO_FALLBACK:
        return [dict(b) for b in DEMO_BOOKS], "demo"
    raise ProviderError("; ".join(errors) or "No AI provider key configured in .env")


def available_providers() -> list[str]:
    return [n for n in config.MODEL_PROVIDERS if n in PROVIDERS and PROVIDERS[n][0]()]
