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
        "Пишу впервые: помогаем автоматизировать работу с лидами. Интересно узнать подробнее?"
    )
