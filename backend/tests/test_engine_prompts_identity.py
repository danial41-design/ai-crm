"""Every prompt that has the model write a client-facing message must forbid
placeholder brackets and never introduce a company name of its own -- without
this a cold first contact reads "Здравствуйте! Меня зовут [Ваше Имя]..."
verbatim, or the model announces itself as "Клиника X" unprompted. Identity is
entirely the owner's call, carried only through their own business_context."""

from __future__ import annotations

from datetime import UTC, datetime

from app.models import Message
from app.modules.engine import llm as llm_module
from app.modules.engine import touch as touch_module
from app.modules.pipelines.stage_config import StageConfig

STAGE = StageConfig.model_validate({"goal": "Довести до встречи"})


def test_reactive_reply_prompt_forbids_placeholders_and_self_introduction() -> None:
    instructions = llm_module.build_instructions(
        STAGE, {"neutral"}, "Стоматология: имплантация и лечение"
    )
    assert "[Ваше Имя]" in instructions or "placeholder" in instructions.casefold()
    assert "never introduce yourself" in instructions.casefold() or (
        "never" in instructions.casefold() and "name the business" in instructions.casefold()
    )


def test_reactive_reply_prompt_carries_the_business_context() -> None:
    instructions = llm_module.build_instructions(
        STAGE, {"neutral"}, "Стоматология: имплантация и лечение"
    )
    assert "Стоматология: имплантация и лечение" in instructions


def test_a_pending_question_is_woven_in_rather_than_asked_as_a_separate_message() -> None:
    """Without this the engine used to discard the model's own reply outright and
    substitute the raw static question text -- ignoring whatever the client had
    just actually written, even a confused "what are you talking about?"."""
    instructions = llm_module.build_instructions(
        STAGE, {"neutral"}, "", "Какой у вас бюджет на этот проект?"
    )
    assert "Какой у вас бюджет на этот проект?" in instructions
    assert "address what the client" in instructions.casefold()


def test_no_pending_question_omits_the_weaving_instruction() -> None:
    instructions = llm_module.build_instructions(STAGE, {"neutral"}, "")
    assert "address what the client" not in instructions.casefold()


def test_first_contact_prompt_requires_an_honest_cold_opening() -> None:
    instructions = touch_module._instructions(
        STAGE,
        0,
        3,
        is_first_contact=True,
        business_context="Стоматология: имплантация и лечение",
    )
    assert "[Ваше Имя]" in instructions or "placeholder" in instructions.casefold()
    assert "first outreach" in instructions.casefold()
    assert "no prior request" in instructions.casefold()
    assert "Стоматология: имплантация и лечение" in instructions


def test_first_contact_prompt_uses_approved_sender_and_industry_personalization() -> None:
    instructions = touch_module._instructions(
        STAGE,
        0,
        3,
        is_first_contact=True,
        business_context="Продаём IFlowCRM",
        sender_name="Даниял",
    )
    assert "Даниял" in instructions
    assert "Introduce yourself" in instructions
    assert "prospect's activity" in instructions
    assert "Как вы относитесь к автоматизации?" in instructions


def test_primary_business_activity_reads_only_okved_note() -> None:
    notes = (
        "Основной ОКЭД: Производство пластмассовых упаковок для товаров\n"
        "Дата основания: 02.08.2010\n"
        "Юридический адрес: Астана"
    )
    assert touch_module._primary_business_activity(notes) == (
        "Производство пластмассовых упаковок для товаров"
    )


def test_reminder_prompt_also_forbids_self_introduction() -> None:
    instructions = touch_module._instructions(
        STAGE,
        1,
        3,
        is_first_contact=False,
        business_context="",
    )
    assert "do not introduce yourself again" in instructions.casefold()


def test_an_available_material_tells_the_model_it_will_be_attached() -> None:
    instructions = llm_module.build_instructions(
        STAGE, {"neutral"}, "", available_material="Прайс-лист 2026"
    )
    assert "Прайс-лист 2026" in instructions
    assert "will be attached" in instructions.casefold()


def test_no_available_material_forbids_promising_to_send_a_file() -> None:
    """Without this the model could tell a client "I'll send the video" while
    nothing was ever attached -- a promise the system had no way to keep."""
    instructions = llm_module.build_instructions(STAGE, {"neutral"}, "")
    assert "no file is available" in instructions.casefold()
    assert "never tell the client you are sending" in instructions.casefold()


def test_reactive_reply_user_input_carries_message_timestamps_and_current_time() -> None:
    message = Message(
        direction="IN",
        body="Здравствуйте",
        occurred_at=datetime(2026, 8, 24, 10, 0, tzinfo=UTC),
    )
    user_input = llm_module._user_input(
        known_facts={},
        history=[message],
        incoming_text="Второе сообщение",
        contact_name="Айгуль",
        timezone_name="Asia/Almaty",
    )
    assert "Current date/time" in user_input
    assert "2026-08-24 15:00" in user_input  # Asia/Almaty is UTC+5


def test_touch_user_input_carries_message_timestamps_and_current_time() -> None:
    message = Message(
        direction="OUT",
        body="Добрый день",
        occurred_at=datetime(2026, 8, 24, 10, 0, tzinfo=UTC),
    )
    user_input = touch_module._user_input(
        known_facts={},
        history=[message],
        contact_name="Айгуль",
        lead_title='ТОО "Пример"',
        business_activity="Производство упаковки",
        timezone_name="Asia/Almaty",
    )
    assert "Current date/time" in user_input
    assert "2026-08-24 15:00" in user_input
    assert "Производство упаковки" in user_input
