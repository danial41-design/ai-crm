"""Autopilot draft queue: AI-written messages held for a human send/reject decision."""

import sqlalchemy as sa

from alembic import op

revision = "0016_autopilot_drafts"
down_revision = "0015_knowledge_base"
branch_labels = None
depends_on = None

DRAFT_STATUS = sa.Enum("PENDING", "SENT", "REJECTED", name="autopilotdraftstatus")


def upgrade() -> None:
    present = set(sa.inspect(op.get_bind()).get_table_names())
    if "autopilot_drafts" in present:
        return

    op.create_table(
        "autopilot_drafts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("lead_id", sa.Uuid(), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "contact_id", sa.Uuid(), sa.ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", DRAFT_STATUS, nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resolved_by_membership_id",
            sa.Uuid(),
            sa.ForeignKey("organization_memberships.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_autopilot_drafts_organization_id", "autopilot_drafts", ["organization_id"]
    )
    op.create_index(
        "ix_autopilot_drafts_org_status", "autopilot_drafts", ["organization_id", "status"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    present = set(sa.inspect(bind).get_table_names())
    if "autopilot_drafts" in present:
        op.drop_table("autopilot_drafts")
    DRAFT_STATUS.drop(bind, checkfirst=True)
