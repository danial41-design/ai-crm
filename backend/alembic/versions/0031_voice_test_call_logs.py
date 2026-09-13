"""Persist tenant-scoped browser voice rehearsal prompts and transcripts."""

import sqlalchemy as sa

from alembic import op


revision = "0031_voice_test_call_logs"
down_revision = "0030_merge_access_schedule"
branch_labels = None
depends_on = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    present = _tables()
    if "voice_test_calls" not in present:
        op.create_table(
            "voice_test_calls",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("started_by_membership_id", sa.Uuid(), sa.ForeignKey("organization_memberships.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="STARTED"),
            sa.Column("model", sa.String(length=120), nullable=False),
            sa.Column("pipeline_name", sa.String(length=200), nullable=False),
            sa.Column("stage_name", sa.String(length=200), nullable=False),
            sa.Column("lead_name", sa.String(length=120), nullable=True),
            sa.Column("scenario", sa.Text(), nullable=True),
            sa.Column("prompt", sa.Text(), nullable=False),
            sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("failure_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_voice_test_calls_organization_id", "voice_test_calls", ["organization_id"])
        op.create_index("ix_voice_test_calls_org_created", "voice_test_calls", ["organization_id", "created_at"])
    if "voice_test_call_events" not in present:
        op.create_table(
            "voice_test_call_events",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("call_id", sa.Uuid(), sa.ForeignKey("voice_test_calls.id", ondelete="CASCADE"), nullable=False),
            sa.Column("kind", sa.String(length=32), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_voice_test_call_events_organization_id", "voice_test_call_events", ["organization_id"])
        op.create_index("ix_voice_test_call_events_call_created", "voice_test_call_events", ["call_id", "created_at"])
        op.create_index("ix_voice_test_call_events_org_created", "voice_test_call_events", ["organization_id", "created_at"])


def downgrade() -> None:
    present = _tables()
    if "voice_test_call_events" in present:
        op.drop_table("voice_test_call_events")
    if "voice_test_calls" in present:
        op.drop_table("voice_test_calls")
