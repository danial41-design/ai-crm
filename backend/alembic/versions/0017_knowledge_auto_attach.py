"""Auto-attach a knowledge material to the autopilot's own first-contact message."""

import sqlalchemy as sa

from alembic import op

revision = "0017_knowledge_auto_attach"
down_revision = "0016_autopilot_drafts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    knowledge_columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("knowledge_assets")}
    if "auto_attach_first_contact" not in knowledge_columns:
        op.add_column(
            "knowledge_assets",
            sa.Column(
                "auto_attach_first_contact",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )

    draft_columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("autopilot_drafts")}
    if "attachment_asset_id" not in draft_columns:
        op.add_column(
            "autopilot_drafts",
            sa.Column(
                "attachment_asset_id",
                sa.Uuid(),
                sa.ForeignKey("knowledge_assets.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )


def downgrade() -> None:
    draft_columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("autopilot_drafts")}
    if "attachment_asset_id" in draft_columns:
        op.drop_column("autopilot_drafts", "attachment_asset_id")

    knowledge_columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("knowledge_assets")}
    if "auto_attach_first_contact" in knowledge_columns:
        op.drop_column("knowledge_assets", "auto_attach_first_contact")
