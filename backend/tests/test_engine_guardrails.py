from app.models import Contact
from app.modules.engine.guardrails import (
    is_safe_first_outreach,
    preferred_addressee,
    sanitize_ai_reply,
)


def test_imported_fio_uses_name_and_patronymic_not_surname() -> None:
    contact = Contact(first_name="КАСЕНГАЛИЕВ КАЙРАТ НАУШАНОВИЧ")
    assert preferred_addressee(contact) == "Кайрат Наушанович"


def test_ai_greeting_is_removed_before_delivery() -> None:
    assert sanitize_ai_reply("Привет, Кайрат! Расскажу подробнее.") == "Кайрат! Расскажу подробнее."


def test_first_outreach_rejects_fake_previous_context() -> None:
    assert not is_safe_first_outreach(
        "Сейчас как раз готовим новый прайс-лист и уточняем скидки."
    )
    assert is_safe_first_outreach(
        "В сфере логистики обращения часто приходят из разных каналов. "
        "Интересно узнать, как их можно собирать в одном месте?"
    )


def test_first_outreach_rejects_sender_first_copy_and_unverified_proof() -> None:
    assert not is_safe_first_outreach("Мы автоматизируем продажи. Хотите узнать подробнее?")
    assert not is_safe_first_outreach("Полезный факт: расходы снижаются на 22%.")
    assert not is_safe_first_outreach("Подборка по отрасли: https://example.com/report")
