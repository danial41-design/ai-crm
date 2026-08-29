"""Pause pre-existing ai_reply_whatsapp automations superseded by the stage autopilot.

The "Правило входящего WhatsApp" editor that created these was removed once
StageConfig (goal/strategy/required_fields/scenarios) shipped: both independently
listen for message.received, and an automation left ACTIVE here would answer an
inbound WhatsApp message a second time alongside the new autopilot. Pausing rather
than deleting keeps the automation's own configuration and history intact -- an
operator who genuinely wants the old free-text-prompt behavior back can reactivate
it deliberately.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

from alembic import op

revision = "0014_pause_ai_reply_whatsapp"
down_revision = "0013_message_media_type"
branch_labels = None
depends_on = None

_AUTOMATIONS = sa.table(
    "automations",
    sa.column("id", sa.Uuid()),
    sa.column("status", sa.String()),
    sa.column("actions", sa.JSON()),
)


def _uses_legacy_ai_reply(actions: Any) -> bool:
    if not isinstance(actions, list):
        return False
    return any(
        isinstance(action, dict) and action.get("type") == "ai_reply_whatsapp"
        for action in actions
    )


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.select(_AUTOMATIONS.c.id, _AUTOMATIONS.c.actions).where(
            _AUTOMATIONS.c.status == "ACTIVE"
        )
    ).all()
    affected = [row.id for row in rows if _uses_legacy_ai_reply(row.actions)]
    if affected:
        bind.execute(
            sa.update(_AUTOMATIONS)
            .where(_AUTOMATIONS.c.id.in_(affected))
            .values(status="PAUSED")
        )


def downgrade() -> None:
    # Reactivating a paused automation is a business decision an operator makes
    # deliberately, not something a schema rollback should do on its own.
    pass
