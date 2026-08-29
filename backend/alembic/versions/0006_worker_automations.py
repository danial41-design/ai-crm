"""Phase 8: outbox correlation columns, automation executions and the execution ledger."""

import sqlalchemy as sa

from alembic import op
from app.models import AutomationExecution, Base, ExecutionLedger, OutboxState

revision = "0006_worker_automations"
down_revision = "0005_ai_orchestrator"
branch_labels = None
depends_on = None

TABLES = (ExecutionLedger.__tablename__, AutomationExecution.__tablename__)

OUTBOX_COLUMNS = (
    ("actor_user_id", sa.Column("actor_user_id", sa.Uuid(), nullable=True)),
    ("actor_membership_id", sa.Column("actor_membership_id", sa.Uuid(), nullable=True)),
    ("source", sa.Column("source", sa.String(length=32), nullable=True)),
    ("dispatched_at", sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True)),
    ("error", sa.Column("error", sa.Text(), nullable=True)),
)

AUTOMATION_COLUMNS = (
    (
        "created_by_membership_id",
        sa.Column("created_by_membership_id", sa.Uuid(), nullable=True),
    ),
    (
        "last_triggered_at",
        sa.Column("last_triggered_at", sa.DateTime(timezone=True), nullable=True),
    ),
)


def upgrade() -> None:
    # Revision 0001 builds the schema from the models, so a fresh database already has
    # all of this; only an existing deployment needs the additions.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table, columns in (
        ("outbox_events", OUTBOX_COLUMNS),
        ("automations", AUTOMATION_COLUMNS),
    ):
        present = {column["name"] for column in inspector.get_columns(table)}
        for name, column in columns:
            if name not in present:
                op.add_column(table, column)

    op.execute(sa.text("UPDATE outbox_events SET source = 'USER' WHERE source IS NULL"))

    # outbox_events.state was a plain VARCHAR before this revision.
    if bind.dialect.name == "postgresql":
        state_type = sa.Enum(OutboxState, name="outboxstate")
        state_type.create(bind, checkfirst=True)
        current = {column["name"]: column["type"] for column in inspector.get_columns(
            "outbox_events"
        )}
        if not isinstance(current.get("state"), sa.Enum):
            op.alter_column(
                "outbox_events",
                "state",
                type_=state_type,
                existing_type=sa.String(length=32),
                postgresql_using="state::text::outboxstate",
            )

    Base.metadata.create_all(
        bind=bind,
        tables=[Base.metadata.tables[name] for name in TABLES if name not in existing_tables],
    )

    indexes = {index["name"] for index in sa.inspect(bind).get_indexes("outbox_events")}
    if "ix_outbox_events_queue" not in indexes:
        op.create_index("ix_outbox_events_queue", "outbox_events", ["state", "available_at"])


def downgrade() -> None:
    # Dropped table by table rather than through the metadata: metadata.drop_all would
    # also drop enum types that tables outside this revision still depend on.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "ix_outbox_events_queue" in {
        index["name"] for index in inspector.get_indexes("outbox_events")
    }:
        op.drop_index("ix_outbox_events_queue", table_name="outbox_events")

    existing_tables = set(inspector.get_table_names())
    for name in reversed(TABLES):
        if name in existing_tables:
            op.drop_table(name)

    for table, columns in (
        ("automations", AUTOMATION_COLUMNS),
        ("outbox_events", OUTBOX_COLUMNS),
    ):
        present = {column["name"] for column in inspector.get_columns(table)}
        for name, _ in reversed(columns):
            if name in present:
                op.drop_column(table, name)

    if bind.dialect.name == "postgresql":
        op.alter_column(
            "outbox_events",
            "state",
            type_=sa.String(length=32),
            existing_type=sa.Enum(OutboxState, name="outboxstate"),
            postgresql_using="state::text",
        )
        for enum_name in ("automationexecutionstate", "ledgerstate", "outboxstate"):
            op.execute(sa.text(f"DROP TYPE IF EXISTS {enum_name}"))
