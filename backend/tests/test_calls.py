import pytest
from pydantic import ValidationError

from app.models import Organization
from app.modules.calls.schemas import TestCallSessionRequest as CallSessionRequest
from app.modules.calls.service import VoiceTestContext
from app.modules.calls.service import test_call_instructions as build_call_instructions


def organization(name: str) -> Organization:
    return Organization(
        name=name,
        business_type="Учебный центр",
        city="Шымкент",
        country="KZ",
        timezone="Asia/Almaty",
        currency="KZT",
        settings={},
    )


def test_rehearsal_prompt_contains_only_selected_tenant() -> None:
    own_organization = organization("Своя организация")
    own_organization.settings = {
        "autopilot": {"business_context": "Система сама отвечает новым клиентам."}
    }
    prompt = build_call_instructions(
        own_organization,
        scenario="Продать курс",
        lead_name="Александр",
        context=VoiceTestContext(
            pipeline_name="Продажи",
            stage_name="Новые",
            stage_playbook='[{"stage":"Новые"}]',
            knowledge_context='[{"title":"Прайс","content":"Курс стоит 100"}]',
            knowledge_fragments=1,
        ),
    )
    assert "Своя организация" in prompt
    assert "Продать курс" in prompt
    assert "Александр" in prompt
    assert "Новые" in prompt
    assert "Прайс" in prompt
    assert "сама отвечает новым клиентам" in prompt
    assert "простыми словами" in prompt
    assert "исходящего рекламного звонка" in prompt
    assert "уделить одну минуту" in prompt
    assert "как я могу помочь?" in prompt
    assert "не являются согласием" in prompt
    assert "не звоните" in prompt
    assert "WAITING_FOR_PERMISSION" in prompt
    assert "до свидания" in prompt
    assert "END_CALL" in prompt
    assert "второго неясного ответа" in prompt
    assert "Понятная иностранная речь не является ошибкой связи" in prompt
    assert "Язык и согласие — разные вещи" in prompt
    assert "других организаций" in prompt


def test_test_session_input_is_bounded_and_rejects_unknown_fields() -> None:
    assert CallSessionRequest(lead_name="  Иван   Иванов ").lead_name == "Иван Иванов"
    with pytest.raises(ValidationError):
        CallSessionRequest(scenario="x" * 2001)
    with pytest.raises(ValidationError):
        CallSessionRequest(extra_secret="not allowed")
