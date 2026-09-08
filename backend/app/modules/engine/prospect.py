"""Authoritative prospect facts and deterministic answers about those facts.

The model writes sales replies.  It must never be the source of truth for facts we
already have in the CRM: a recipient asking about their own business, the sender's
name, or the origin of a phone number deserves a direct, auditable answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProspectContext:
    company_name: str = ""
    business_activity: str = ""
    lead_source: str = ""


def primary_business_activity(notes: str | None) -> str:
    """Extract only the imported main activity, never address or other notes."""
    for line in (notes or "").splitlines():
        label, separator, value = line.partition(":")
        if separator and label.strip().casefold() in {"основной окэд", "окэд"}:
            return value.strip()[:500]
    return ""


_ACTIVITY_QUESTION = re.compile(
    r"(?iu)\b(?:какая|какой|чем)\b.{0,45}\b(?:сфера|деятельност\w*|бизнес\w*|занимаюсь)\b"
)
_SOURCE_QUESTION = re.compile(
    r"(?iu)(?=.*\b(?:откуда|где)\b)(?=.*\b(?:номер|телефон|контакт\w*)\b)"
)
_NAME_QUESTION = re.compile(
    r"(?iu)(?:\bкак\b.{0,24}\b(?:зовут|звали)\b|\bваш(?:е)?\s+имя\b|\bкто\s+(?:вы|мне\s+пишет)\b)"
)
_SAFETY_REQUEST = re.compile(
    r"(?iu)\b(?:не\s+пиш(?:ите|и)|удал(?:ите|и)\s+(?:номер|контакт)|отпиш(?:ите|и)|"
    r"не\s+звон(?:ите|и)|wrong\s+number)\b"
)


def direct_reply(
    message: str,
    prospect: ProspectContext,
    *,
    sender_name: str = "",
) -> str | None:
    """Return a factual reply when the message has a known-data intent.

    A refusal always remains for the safety router; it must never be hidden by a
    question in the same sentence.
    """
    text = message.strip()
    if not text or _SAFETY_REQUEST.search(text):
        return None
    if _ACTIVITY_QUESTION.search(text):
        if prospect.business_activity:
            return f"У нас указано, что ваша компания занимается: {prospect.business_activity}."
        return (
            "В карточке нет подтверждённой информации о сфере деятельности, "
            "поэтому не хочу её придумывать."
        )
    if _SOURCE_QUESTION.search(text):
        source = prospect.lead_source.casefold()
        if source in {"csv_import", "csv", "import"}:
            return (
                "Номер указан в данных, импортированных в нашу CRM. Исходный источник "
                "в карточке не зафиксирован, поэтому не буду его придумывать."
            )
        if source == "alfacrm":
            return (
                "Номер был перенесён из подключённой CRM. Исходный источник в карточке "
                "не зафиксирован, поэтому не буду его придумывать."
            )
        return (
            "В карточке не зафиксирован исходный источник номера, поэтому не буду "
            "называть непроверенную причину."
        )
    if _NAME_QUESTION.search(text):
        if sender_name.strip():
            return f"Меня зовут {sender_name.strip()}."
        return "Я виртуальный помощник компании, от имени которой было отправлено сообщение."
    return None


def sender_was_introduced(history: list[object], sender_name: str) -> bool:
    """Detect a prior outbound disclosure without trusting model memory."""
    name = sender_name.strip().casefold()
    if not name:
        return False
    for item in history:
        direction = str(getattr(item, "direction", "")).upper()
        body = str(getattr(item, "body", "")).casefold()
        if direction == "OUT" and name in body:
            return True
    return False
