"""Durable lead touch scheduler state and timeline."""

import sqlalchemy as sa

from alembic import op
from app.models import Base, LeadTouchEvent

revision = "0018_touch_scheduler"
down_revision = "0017_knowledge_auto_attach"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if LeadTouchEvent.__tablename__ not in tables:
        Base.metadata.create_all(bind=bind, tables=[Base.metadata.tables[LeadTouchEvent.__tablename__]])

    columns = {column["name"] for column in inspector.get_columns("lead_autopilot_state")}
    additions = [
        ("first_touch_at", sa.DateTime(timezone=True)),
        ("scheduled_for", sa.DateTime(timezone=True)),
        ("next_attempt_at", sa.DateTime(timezone=True)),
        ("touch_status", sa.String(length=24), "'PLANNED'"),
        ("schedule_source", sa.String(length=24), "'STAGE'"),
        ("touch_sequence_step", sa.Integer(), "0"),
        ("retry_count", sa.Integer(), "0"),
        ("last_touch_error", sa.Text()),
        ("attention_required", sa.Boolean(), "false"),
        ("attention_reason", sa.Text()),
    ]
    for item in additions:
        name, column_type, *default = item
        if name not in columns:
            op.add_column(
                "lead_autopilot_state",
                sa.Column(name, column_type, nullable=True if name in {"first_touch_at", "scheduled_for", "next_attempt_at", "last_touch_error", "attention_reason"} else False, server_default=sa.text(default[0]) if default else None),
            )
    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("lead_autopilot_state")}
    if "ix_lead_autopilot_state_due" not in indexes:
        op.create_index(
            "ix_lead_autopilot_state_due",
            "lead_autopilot_state",
            ["organization_id", "touch_status", "next_attempt_at"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if LeadTouchEvent.__tablename__ in set(inspector.get_table_names()):
        op.drop_table(LeadTouchEvent.__tablename__)
    columns = {column["name"] for column in inspector.get_columns("lead_autopilot_state")}
    indexes = {index["name"] for index in inspector.get_indexes("lead_autopilot_state")}
    if "ix_lead_autopilot_state_due" in indexes:
        op.drop_index("ix_lead_autopilot_state_due", table_name="lead_autopilot_state")
    for name in ("attention_reason", "attention_required", "last_touch_error", "retry_count", "touch_sequence_step", "schedule_source", "touch_status", "next_attempt_at", "scheduled_for", "first_touch_at"):
        if name in columns:
            op.drop_column("lead_autopilot_state", name)
