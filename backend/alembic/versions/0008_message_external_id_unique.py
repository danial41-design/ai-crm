"""Deduplicate provider messages and enforce atomic webhook idempotency."""

import sqlalchemy as sa

from alembic import op

revision = "0008_message_external_id_unique"
down_revision = "0007_lead_ai_control"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # WAHA can deliver `message` and `message.any` concurrently. Keep the first
    # persisted copy before adding the invariant that closes that race permanently.
    op.execute(
        sa.text(
            """
            WITH ranked AS (
                SELECT id,
                       row_number() OVER (
                           PARTITION BY organization_id, external_id
                           ORDER BY occurred_at, created_at, id
                       ) AS copy_number
                FROM messages
                WHERE external_id IS NOT NULL
            )
            DELETE FROM messages
            WHERE id IN (SELECT id FROM ranked WHERE copy_number > 1)
            """
        )
    )
    op.create_unique_constraint(
        "uq_messages_organization_external_id",
        "messages",
        ["organization_id", "external_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_messages_organization_external_id", "messages", type_="unique"
    )
