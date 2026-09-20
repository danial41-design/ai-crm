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

TIMEOUT_SECONDS = 60.0
MAX_CONTEXT_CHARS = 900

TRANSCRIPTION_GUIDANCE = (
    "Точно расшифруй неформальное голосовое сообщение WhatsApp. Речь может быть "
    "на русском, казахском или смешанной. Сохраняй смысл, имена, названия компаний, "
    "технические термины, марки, числа и проценты. Расставь пунктуацию. Не исправляй "
    "содержание, не цензурируй разговорную речь и ничего не добавляй от себя."
)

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


def _transcription_prompt(context: str | None) -> str:
    clean_context = " ".join(str(context or "").split())[:MAX_CONTEXT_CHARS]
    if not clean_context:
        return TRANSCRIPTION_GUIDANCE
    return (
        f"{TRANSCRIPTION_GUIDANCE} Возможные термины из контекста организации: "
        f"{clean_context}. Используй их только если они действительно слышны в записи."
    )


async def transcribe_voice(
    data: bytes, mimetype: str, *, context: str | None = None
) -> str | None:
    if not data or not settings.openai_api_key:
        return None
    filename = f"voice.{_extension(mimetype)}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                files={"file": (filename, data, mimetype or "audio/ogg")},
                data={
                    "model": settings.openai_transcription_model,
                    "prompt": _transcription_prompt(context),
                    "temperature": "0",
                    "response_format": "json",
                },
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
