"""Set database defaults for finance record timestamps."""

import sqlalchemy as sa

from alembic import op


revision = "0026_finance_record_timestamps"
down_revision = "0025_finance_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("finance_records", "created_at", server_default=sa.func.now())
    op.alter_column("finance_records", "updated_at", server_default=sa.func.now())


def downgrade() -> None:
    op.alter_column("finance_records", "updated_at", server_default=None)
    op.alter_column("finance_records", "created_at", server_default=None)
