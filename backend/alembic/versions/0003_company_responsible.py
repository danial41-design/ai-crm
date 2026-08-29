"""Add organization membership responsibility to companies."""

import sqlalchemy as sa

from alembic import op

revision = "0003_company_responsible"
down_revision = "0002_deal_pipeline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("companies")}
    if "responsible_membership_id" not in columns:
        op.add_column(
            "companies",
            sa.Column("responsible_membership_id", sa.Uuid(), nullable=True),
        )
        op.create_foreign_key(
            "fk_companies_responsible_membership_id",
            "companies",
            "organization_memberships",
            ["responsible_membership_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("companies")}
    if "responsible_membership_id" in columns:
        op.drop_constraint(
            "fk_companies_responsible_membership_id", "companies", type_="foreignkey"
        )
        op.drop_column("companies", "responsible_membership_id")
