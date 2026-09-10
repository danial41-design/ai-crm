"""Native IFlowCRM subscriptions and tariffs."""

import sqlalchemy as sa

from alembic import op


revision = "0027_pass_records"
down_revision = "0026_finance_record_timestamps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pass_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="IFLOW"),
        sa.Column("external_id", sa.String(length=120)),
        sa.Column("branch_external_id", sa.String(length=120)),
        sa.Column("name", sa.String(length=240), nullable=False),
        sa.Column("customer_external_id", sa.String(length=120)),
        sa.Column("customer_name", sa.String(length=240)),
        sa.Column("tariff_external_id", sa.String(length=120)),
        sa.Column("start_date", sa.Date()),
        sa.Column("end_date", sa.Date()),
        sa.Column("price", sa.Numeric(18, 2)),
        sa.Column("lesson_limit", sa.Integer()),
        sa.Column("lessons_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("balance", sa.Numeric(18, 2)),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column("note", sa.Text()),
        sa.Column("payload", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.UniqueConstraint("organization_id", "source", "kind", "branch_external_id", "external_id", name="uq_pass_record_import_identity"),
    )
    op.create_index("ix_pass_records_org_kind_dates", "pass_records", ["organization_id", "kind", "end_date"])
    op.create_index("ix_pass_records_org_branch", "pass_records", ["organization_id", "branch_external_id"])


def downgrade() -> None:
    op.drop_table("pass_records")
