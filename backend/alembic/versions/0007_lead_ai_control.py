"""Add per-lead autonomous AI pause control."""

import sqlalchemy as sa
from alembic import op

revision = "0007_lead_ai_control"
down_revision = "0006_worker_automations"
branch_labels = None
depends_on = None


# ZAKAZ_IDEMPOTENT_MIGRATION_FIX_V1
def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_columns = {col["name"] for col in inspector.get_columns("leads")}
    if "ai_paused" not in existing_columns:
        op.add_column(
            "leads",
            sa.Column("ai_paused", sa.Boolean(), server_default=sa.false(), nullable=False),
        )


def downgrade() -> None:
    op.drop_column("leads", "ai_paused")
