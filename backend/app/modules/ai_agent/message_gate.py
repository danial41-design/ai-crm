"""Deterministic gate for inbound messages that do not need an LLM turn."""

from __future__ import annotations

import re


_ACKNOWLEDGEMENTS = frozenset(
    {
        "ок", "ok", "okay", "спасибо", "спс", "благодарю", "понял", "понятно",
        "ясно", "принято", "thanks", "thx",
    }
)
_URL_ONLY = re.compile(r"(?:https?://|www\.)\S+/?", re.IGNORECASE)


def is_low_value_inbound(value: str) -> bool:
    """Return ``True`` only for messages that cannot safely need an AI reply.

    ``Да`` and ``нет`` are intentionally not ignored: either can answer a qualification
    question and must still reach the CRM policy.
    """
    text = " ".join(value.replace("\u200b", " ").split()).strip()
    if not text:
        return True
    if _URL_ONLY.fullmatch(text):
        return True
    if not any(character.isalnum() for character in text):
        return True
    words = re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE)
    return bool(words) and len(words) <= 3 and all(word in _ACKNOWLEDGEMENTS for word in words)
