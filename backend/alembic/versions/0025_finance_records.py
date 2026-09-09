"""Native IFlowCRM finance records."""

import sqlalchemy as sa

from alembic import op


revision = "0025_finance_records"
down_revision = "0024_teacher_profile_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finance_records",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="IFLOW"),
        sa.Column("external_id", sa.String(length=120)),
        sa.Column("branch_external_id", sa.String(length=120)),
        sa.Column("name", sa.String(length=240), nullable=False),
        sa.Column("occurred_on", sa.Date()),
        sa.Column("amount", sa.Numeric(18, 2)),
        sa.Column("customer_external_id", sa.String(length=120)),
        sa.Column("customer_name", sa.String(length=240)),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="CONFIRMED"),
        sa.Column("note", sa.Text()),
        sa.Column("payload", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.UniqueConstraint(
            "organization_id", "source", "kind", "branch_external_id", "external_id",
            name="uq_finance_record_import_identity",
        ),
    )
    op.create_index(
        "ix_finance_records_org_kind_date", "finance_records", ["organization_id", "kind", "occurred_on"]
    )
    op.create_index(
        "ix_finance_records_org_branch", "finance_records", ["organization_id", "branch_external_id"]
    )


def downgrade() -> None:
    op.drop_table("finance_records")
