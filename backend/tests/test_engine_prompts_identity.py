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
from app.modules.engine.prospect import ProspectContext, direct_reply, sender_was_introduced
from app.modules.pipelines.stage_config import StageConfig

STAGE = StageConfig.model_validate({"goal": "Довести до встречи"})


def test_reactive_reply_prompt_uses_the_approved_sender_for_identity_questions() -> None:
    instructions = llm_module.build_instructions(
        STAGE,
        {"event_sender_identity"},
        "Компания IFlowCRM продаёт CRM",
        sender_name="Бакр",
    )
    assert "[Ваше Имя]" in instructions or "placeholder" in instructions.casefold()
    assert "Бакр" in instructions
    assert "outbound sales conversation" in instructions
    assert "how can I help" in instructions
    assert "repeat the discovery question" in instructions
    assert "explicitly asks whether you are a bot or AI" in instructions


def test_reactive_reply_never_invents_a_sender_when_none_is_configured() -> None:
    instructions = llm_module.build_instructions(STAGE, {"event_sender_identity"}, "IFlowCRM")
    assert "No approved personal sender name is available" in instructions
    assert "Never invent one" in instructions


def test_identity_reply_guard_removes_support_language_and_questions() -> None:
    reply = (
        "Меня зовут Бакр, я представляю IFlowCRM. "
        "Мы автоматизируем первое общение с клиентами. "
        "Как вы сейчас находите новых клиентов? Чем могу помочь?"
    )
    safe = llm_module._safe_identity_reply(reply, "Бакр")
    assert safe == (
        "Меня зовут Бакр, я представляю IFlowCRM. "
        "Мы автоматизируем первое общение с клиентами."
    )
    assert "?" not in safe
    assert "чем могу помочь" not in safe.casefold()


def test_identity_reply_guard_has_a_safe_fallback() -> None:
    safe = llm_module._safe_identity_reply("Чем могу помочь?", "Бакр")
    assert safe.startswith("Меня зовут Бакр.")
    assert "?" not in safe


def test_reactive_reply_prompt_carries_the_business_context() -> None:
    instructions = llm_module.build_instructions(
        STAGE, {"neutral"}, "Стоматология: имплантация и лечение"
    )
    assert "Стоматология: имплантация и лечение" in instructions
    assert "latest meaningful client message" in instructions
    assert "Do not translate the client back" in instructions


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
    assert "do not introduce yourself" in instructions
    assert "prospect activity" in instructions
    assert "Do not start any sentence" in instructions
    assert "never invent research" in instructions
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
    assert "latest meaningful client message" in instructions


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


def test_first_contact_requires_activity_when_the_card_has_one() -> None:
    instructions = touch_module._instructions(
        STAGE, 0, 3, is_first_contact=True, business_context="Продаём IFlowCRM"
    )
    assert "mention it naturally" in instructions
    assert "businesses like yours" in instructions


def test_known_business_activity_is_answered_without_a_model() -> None:
    reply = direct_reply(
        "А какая у меня сфера деятельности?",
        ProspectContext(
            company_name='ТОО "ICEBERG GROUP"',
            business_activity="Оптовая торговля лакокрасочной продукцией",
            lead_source="csv_import",
        ),
        sender_name="Бакр",
    )
    assert reply == (
        "У нас указано, что ваша компания занимается: "
        "Оптовая торговля лакокрасочной продукцией."
    )


def test_sender_name_can_be_recalled_only_when_directly_requested() -> None:
    reply = direct_reply("Как вас звали?", ProspectContext(), sender_name="Бакр")
    assert reply == "Меня зовут Бакр."


def test_phone_source_never_claims_open_sources_without_evidence() -> None:
    reply = direct_reply(
        "Номер мой где взяли?", ProspectContext(lead_source="csv_import")
    )
    assert reply is not None
    assert "открыт" not in reply.casefold()
    assert "не буду его придумывать" in reply


def test_sender_introduction_is_read_from_outbound_history() -> None:
    history = [Message(direction="OUT", body="Это Бакр, я представляю IFlowCRM.")]
    assert sender_was_introduced(history, "Бакр")
