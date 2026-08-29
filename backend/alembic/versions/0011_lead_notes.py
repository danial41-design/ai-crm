"""Add an operator note to lead cards."""

import sqlalchemy as sa

from alembic import op

revision = "0011_lead_notes"
down_revision = "0010_contact_channels"
branch_labels = None
depends_on = None


def _has_notes() -> bool:
    inspector = sa.inspect(op.get_bind())
    return "notes" in {column["name"] for column in inspector.get_columns("leads")}


def upgrade() -> None:
    # 0001 creates from current metadata on a fresh installation.
    if not _has_notes():
        op.add_column("leads", sa.Column("notes", sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_notes():
        op.drop_column("leads", "notes")
