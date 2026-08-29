"""Add configurable pipeline stages to deals."""

import sqlalchemy as sa

from alembic import op

revision = "0002_deal_pipeline"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("deals")}
    if "pipeline_id" not in columns:
        op.add_column("deals", sa.Column("pipeline_id", sa.Uuid(), nullable=True))
        op.create_foreign_key(
            "fk_deals_pipeline_id",
            "deals",
            "pipelines",
            ["pipeline_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    if "stage_id" not in columns:
        op.add_column("deals", sa.Column("stage_id", sa.Uuid(), nullable=True))
        op.create_foreign_key(
            "fk_deals_stage_id",
            "deals",
            "pipeline_stages",
            ["stage_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("deals")}
    if "stage_id" in columns:
        op.drop_constraint("fk_deals_stage_id", "deals", type_="foreignkey")
        op.drop_column("deals", "stage_id")
    if "pipeline_id" in columns:
        op.drop_constraint("fk_deals_pipeline_id", "deals", type_="foreignkey")
        op.drop_column("deals", "pipeline_id")
