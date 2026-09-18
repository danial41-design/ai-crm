"""Small deterministic rules that remain true even when an LLM ignores a prompt."""

from __future__ import annotations

import re

from app.models import Contact

_BANNED_GREETING = re.compile(r"(?iu)\b(?:привет(?:ик|ствую|ствуйте)?|hi)\b[\s,!:.\-—]*")
# A cold first message has no established context.  These phrases are reliable
# signals that a draft is pretending there was an earlier exchange or agreement.
# Keep this deterministic: the model may still ignore a correctly written prompt.
_COLD_OUTREACH_CONTINUATION = re.compile(
    r"(?iu)(?:\bкак\s+раз\b|\bранее\b|\bповторно\b|\bнапомина(?:ю|ем)\b|"
    r"\bкак\s+договаривал(?:ись|ись)\b|\bвы\s+(?:просил(?:и)?|"
    r"спрашивал(?:и)?|интересовал(?:ись)?)\b|\bготов(?:им|или)\b|"
    r"\bподготов(?:или|лен)\b|\bнов(?:ый|ую)\s+прайс\b|\bскидк\w*\b)"
)
# The first cold message is an observation about the recipient, not a monologue
# about the sender. This stays deterministic because a prompt alone can drift.
_SELF_FOCUSED_SENTENCE_START = re.compile(
    r"(?iu)(?:^|[.!?]\s+)(?:я|мы|i|we)\b"
)
# No browsing or external evidence is available while the scheduler drafts a
# first touch. Reject statistics and links instead of allowing invented proof.
_UNVERIFIABLE_COLD_PROOF = re.compile(r"(?iu)(?:\d+(?:[.,]\d+)?\s*%|https?://|www\.)")
_ORGANIZATION_MARKERS = frozenset({"тоо", "ип", "llp", "llc", "тОО".casefold()})


def _display(words: list[str]) -> str:
    return " ".join(word.title() if word.isupper() else word for word in words)


def preferred_addressee(contact: Contact) -> str:
    """Return a natural form of address, never a surname on its own or full FIO.

    CSV imports commonly put ``Фамилия Имя Отчество`` into ``first_name``. For a
    three-word name we therefore address the person as ``Имя Отчество``. When
    contact fields are properly split, ``Имя Фамилия`` is a friendly alternative
    and does not turn the opening into an official full-name salutation.
    """
    first = " ".join((contact.first_name or "").split())
    last = " ".join((contact.last_name or "").split())
    if first.split() and first.split()[0].casefold() in _ORGANIZATION_MARKERS:
        return ""
    if last and first and len(first.split()) == 1:
        return _display([first, last])
    parts = first.split()
    if len(parts) >= 3:
        return _display(parts[1:3])
    return _display(parts[:2])


def sanitize_ai_reply(text: str) -> str:
    """Remove forbidden greetings immediately before an autonomous send."""
    cleaned = _BANNED_GREETING.sub("", text).strip()
    return cleaned.lstrip(",;:—- ")


def is_safe_first_outreach(text: str) -> bool:
    """Return whether a draft can truthfully be sent as a first cold message."""
    return (
        bool(text.strip())
        and _COLD_OUTREACH_CONTINUATION.search(text) is None
        and _SELF_FOCUSED_SENTENCE_START.search(text) is None
        and _UNVERIFIABLE_COLD_PROOF.search(text) is None
    )
