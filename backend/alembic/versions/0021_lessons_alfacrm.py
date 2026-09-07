"""Add tenant lessons and lossless external import snapshots."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0021_lessons_alfacrm"
down_revision = "0020_sender_identity"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "lessons",
        sa.Column("name", sa.String(240), nullable=False),
        sa.Column("topic", sa.String(500)),
        sa.Column("lesson_date", sa.Date(), nullable=False),
        sa.Column("time_from", sa.Time(), nullable=False),
        sa.Column("time_to", sa.Time(), nullable=False),
        sa.Column("status", sa.String(80), nullable=False, server_default="PLANNED"),
        sa.Column("subject_name", sa.String(240)),
        sa.Column("room_name", sa.String(240)),
        sa.Column("teacher_names", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("group_names", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("customer_names", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("teacher_external_ids", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("group_external_ids", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("customer_external_ids", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("note", sa.Text()),
        sa.Column("external_source", sa.String(64)),
        sa.Column("external_id", sa.String(120)),
        sa.Column("branch_external_id", sa.String(120)),
        sa.Column("raw_data", JSON, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("organization_id", "external_source", "branch_external_id", "external_id", name="uq_lessons_external_identity"),
    )
    op.create_index("ix_lessons_organization_id", "lessons", ["organization_id"])
    op.create_index("ix_lessons_tenant_date", "lessons", ["organization_id", "lesson_date", "time_from"])
    op.create_table(
        "external_import_records",
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("external_id", sa.String(120), nullable=False),
        sa.Column("branch_external_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("data", JSON, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("organization_id", "provider", "entity_type", "branch_external_id", "external_id", name="uq_external_import_record_identity"),
    )
    op.create_index("ix_external_import_records_organization_id", "external_import_records", ["organization_id"])
    op.create_index("ix_external_records_tenant_provider", "external_import_records", ["organization_id", "provider"])


def downgrade() -> None:
    op.drop_table("external_import_records")
    op.drop_table("lessons")
