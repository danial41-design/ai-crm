"""Voice-note transcription via OpenAI's audio API.

A separate call shape from :mod:`app.modules.ai_agent.provider`: that module wraps
the structured-JSON Responses API, while this hits the multipart audio-transcription
endpoint. Both read the same tenant-wide OpenAI key.

Failure here is always non-fatal to the caller: no key configured, a timeout, or a
malformed response all return ``None`` rather than raise, so a voice note the CRM
cannot transcribe still becomes a message instead of vanishing.
"""

from __future__ import annotations

import httpx

from app.core.config import settings

TIMEOUT_SECONDS = 30.0

#: Matches the mimetype patterns WAHA sends for a WhatsApp voice note; used only to
#: pick a sane filename extension for the multipart upload.
_EXTENSIONS: tuple[tuple[str, str], ...] = (
    ("ogg", "ogg"),
    ("opus", "ogg"),
    ("mpeg", "mp3"),
    ("mp3", "mp3"),
    ("mp4", "m4a"),
    ("m4a", "m4a"),
    ("wav", "wav"),
)


def _extension(mimetype: str) -> str:
    lowered = mimetype.lower()
    for needle, ext in _EXTENSIONS:
        if needle in lowered:
            return ext
    return "ogg"


async def transcribe_voice(data: bytes, mimetype: str) -> str | None:
    if not data or not settings.openai_api_key:
        return None
    filename = f"voice.{_extension(mimetype)}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                files={"file": (filename, data, mimetype or "audio/ogg")},
                data={"model": settings.openai_transcription_model},
            )
    except httpx.HTTPError:
        return None
    if response.status_code >= 400:
        return None
    try:
        text = str(response.json().get("text") or "").strip()
    except ValueError:
        return None
    return text or None
