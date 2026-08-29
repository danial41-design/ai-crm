"""Autopilot engine: semantic facts and per-lead progress bookkeeping."""

import sqlalchemy as sa

from alembic import op
from app.models import Base, LeadAutopilotState, SemanticFact

revision = "0012_autopilot_engine"
down_revision = "0011_lead_notes"
branch_labels = None
depends_on = None

TABLES = (SemanticFact.__tablename__, LeadAutopilotState.__tablename__)


def upgrade() -> None:
    # Revision 0001 builds the schema from the models, so a fresh database already
    # has both tables; only an existing deployment needs them added here.
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())
    Base.metadata.create_all(
        bind=bind,
        tables=[Base.metadata.tables[name] for name in TABLES if name not in existing_tables],
    )


def downgrade() -> None:
    bind = op.get_bind()
    existing_tables = set(sa.inspect(bind).get_table_names())
    for name in reversed(TABLES):
        if name in existing_tables:
            op.drop_table(name)
