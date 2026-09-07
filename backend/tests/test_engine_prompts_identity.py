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


def test_reactive_reply_prompt_forbids_placeholders_and_an_invented_identity() -> None:
    instructions = llm_module.build_instructions(
        STAGE, {"neutral"}, "Стоматология: имплантация и лечение"
    )
    lowered = instructions.casefold()
    assert "[Ваше Имя]" in instructions or "placeholder" in lowered
    # The rule is stated as a constraint on where a name may come from rather than
    # as "never introduce yourself": the model may not invent a sender, and may use
    # a company name only when the owner's own business context supplies one.
    assert "never invent a sender identity" in lowered
    assert "company name only if known from business context" in lowered


def test_reactive_reply_prompt_carries_the_business_context() -> None:
    instructions = llm_module.build_instructions(
        STAGE, {"neutral"}, "Стоматология: имплантация и лечение"
    )
    assert "Стоматология: имплантация и лечение" in instructions


def test_the_prompt_asks_for_at_most_one_clarification() -> None:
    """What replaced the stage questionnaire.

    A pending question used to be woven into the reply; the engine no longer runs
    a questionnaire at all (`turn.py` passes `pending_question=None`), and the
    single rule that survives is the one that mattered — do not interrogate, and
    never re-ask something already answered.
    """
    lowered = llm_module.build_instructions(STAGE, {"neutral"}, "").casefold()
    assert "at most one necessary clarification" in lowered
    assert "never repeat a question that is already answered" in lowered
    assert "do not interrogate the client to fill a checklist" in lowered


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


def test_reminder_prompt_also_forbids_an_invented_identity() -> None:
    instructions = touch_module._instructions(
        STAGE,
        1,
        3,
        is_first_contact=False,
        business_context="",
    )
    lowered = instructions.casefold()
    assert "you have no personal sender name" in lowered
    assert "never write a placeholder" in lowered
    # With no business context there is no name to use, so none may appear.
    assert "only when it is explicitly present in the business context" in lowered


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
        timezone_name="Asia/Almaty",
    )
    assert "Current date/time" in user_input
    assert "2026-08-24 15:00" in user_input
