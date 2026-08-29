"""Phase 6: conversation messages, executions, tool executions and clarification tasks."""

import sqlalchemy as sa

from alembic import op
from app.models import (
    AIConversationMessage,
    AIExecution,
    AIPendingTask,
    AIToolExecution,
    Base,
)

revision = "0005_ai_orchestrator"
down_revision = "0004_hitl_pending_actions"
branch_labels = None
depends_on = None

#: Ordered so foreign keys resolve; ai_pending_tasks is referenced by ai_executions.
TABLES = (
    AIPendingTask.__tablename__,
    AIExecution.__tablename__,
    AIConversationMessage.__tablename__,
    AIToolExecution.__tablename__,
)


def upgrade() -> None:
    # Revision 0001 builds the schema from the models, so a fresh database already has
    # these tables; only an existing deployment needs them created.
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    Base.metadata.create_all(
        bind=bind,
        tables=[Base.metadata.tables[name] for name in TABLES if name not in existing],
    )


def downgrade() -> None:
    # Dropped table by table rather than through the metadata: metadata.drop_all would
    # also drop enum types that tables outside this revision still depend on.
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for name in reversed(TABLES):
        if name in existing:
            op.drop_table(name)
    if bind.dialect.name == "postgresql":
        for enum_name in ("toolexecutionstate", "executionstate", "pendingtaskstate"):
            op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))
