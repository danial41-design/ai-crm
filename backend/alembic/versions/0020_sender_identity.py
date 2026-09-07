"""Make sender-identity replies continue the outbound sales conversation."""

from copy import deepcopy

import sqlalchemy as sa
from alembic import op

revision = "0020_sender_identity"
down_revision = "0019_scenario_followups"
branch_labels = None
depends_on = None

OLD_INSTRUCTION = (
    "Честно объяснить роль ИИ и цель обращения; название компании и источник "
    "контакта указывать только если они известны. Не выдавать ИИ за человека."
)
NEW_INSTRUCTION = (
    "Коротко назвать утверждённое имя отправителя и компанию, затем объяснить, "
    "почему мы сами написали, и связать одну конкретную пользу предложения с "
    "бизнесом клиента. Не отвечать как служба поддержки, не писать «чем могу "
    "помочь», не повторять вопрос первого касания и не проводить анкетирование. "
    "Если клиент прямо спрашивает, бот ли это, честно сказать, что отвечает "
    "виртуальный помощник от имени указанного отправителя. Источник номера "
    "называть только если он действительно известен."
)


def _replace_instruction(source: str, target: str) -> None:
    bind = op.get_bind()
    stages = sa.table(
        "pipeline_stages",
        sa.column("id", sa.Uuid()),
        sa.column("settings", sa.JSON()),
    )
    for stage_id, raw_settings in bind.execute(sa.select(stages.c.id, stages.c.settings)):
        settings = deepcopy(raw_settings or {})
        scenarios = ((settings.get("ai") or {}).get("scenarios") or [])
        changed = False
        for scenario in scenarios:
            if (
                scenario.get("trigger") == "event_sender_identity"
                and scenario.get("instruction") == source
            ):
                scenario["instruction"] = target
                changed = True
        if changed:
            bind.execute(
                sa.update(stages).where(stages.c.id == stage_id).values(settings=settings)
            )


def upgrade() -> None:
    _replace_instruction(OLD_INSTRUCTION, NEW_INSTRUCTION)


def downgrade() -> None:
    _replace_instruction(NEW_INSTRUCTION, OLD_INSTRUCTION)
