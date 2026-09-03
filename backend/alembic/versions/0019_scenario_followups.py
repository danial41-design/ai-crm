"""Persist the scenario's follow-up chain independently of UI state."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0019_scenario_followups"
down_revision = "0018_touch_scheduler"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {
        item["name"] for item in sa.inspect(op.get_bind()).get_columns("lead_autopilot_state")
    }
    if "followup_plan" not in columns:
        op.add_column(
            "lead_autopilot_state",
            sa.Column(
                "followup_plan",
                sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
                nullable=False,
                server_default=sa.text("'{}'"),
            ),
        )


def downgrade() -> None:
    op.drop_column("lead_autopilot_state", "followup_plan")
