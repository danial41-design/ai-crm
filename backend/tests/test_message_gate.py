import pytest

from app.modules.ai_agent.message_gate import is_low_value_inbound


@pytest.mark.parametrize("message", ["", "👍", "Ок", "ок, спасибо", "https://example.test"])
def test_low_value_messages_skip_the_llm(message: str) -> None:
    assert is_low_value_inbound(message) is True


@pytest.mark.parametrize("message", ["Да", "Нет", "Сколько стоит?", "Пришлите договор"])
def test_meaningful_messages_are_not_filtered(message: str) -> None:
    assert is_low_value_inbound(message) is False
