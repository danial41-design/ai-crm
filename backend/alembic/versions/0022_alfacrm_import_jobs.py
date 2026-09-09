"""Persist AlfaCRM imports independently from browser requests."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "0022_alfacrm_import_jobs"
down_revision = ("0021_lessons_alfacrm", "0020_contact_person_details")
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "alfacrm_import_jobs",
        sa.Column("requested_by_membership_id", sa.Uuid(), nullable=False),
        sa.Column("hostname", sa.String(length=253), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("branch_ids", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("celery_task_id", sa.String(length=120)),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="QUEUED"),
        sa.Column("progress_current", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("current_section", sa.String(length=500)),
        sa.Column("branches", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("counts", JSON, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("errors", JSON, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_alfacrm_import_jobs_org_created",
        "alfacrm_import_jobs",
        ["organization_id", "created_at"],
    )
    op.create_index(
        "ix_alfacrm_import_jobs_org_status",
        "alfacrm_import_jobs",
        ["organization_id", "status"],
    )


def downgrade() -> None:
    op.drop_table("alfacrm_import_jobs")
