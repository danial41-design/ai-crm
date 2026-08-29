"""Phase 4: extend pending_actions with the full HITL confirmation protocol."""

import sqlalchemy as sa

from alembic import op

revision = "0004_hitl_pending_actions"
down_revision = "0003_company_responsible"
branch_labels = None
depends_on = None

NEW_COLUMNS = (
    ("conversation_id", sa.Column("conversation_id", sa.Uuid(), nullable=True)),
    ("execution_id", sa.Column("execution_id", sa.Uuid(), nullable=True)),
    ("idempotency_key", sa.Column("idempotency_key", sa.String(length=120), nullable=True)),
    ("preview", sa.Column("preview", sa.JSON(), nullable=True)),
    ("warnings", sa.Column("warnings", sa.JSON(), nullable=True)),
    ("criteria", sa.Column("criteria", sa.JSON(), nullable=True)),
    (
        "selection_fingerprint",
        sa.Column("selection_fingerprint", sa.String(length=64), nullable=True),
    ),
    ("cancelled_at", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True)),
    ("completed_at", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)),
    ("result", sa.Column("result", sa.JSON(), nullable=True)),
    ("error", sa.Column("error", sa.Text(), nullable=True)),
)


def upgrade() -> None:
    # Revision 0001 creates the schema straight from the models, so a fresh database
    # already carries these objects; every step below is therefore idempotent.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = {column["name"] for column in inspector.get_columns("pending_actions")}
    for name, column in NEW_COLUMNS:
        if name not in existing:
            op.add_column("pending_actions", column)

    # Backfill the identifiers that are required going forward, then enforce uniqueness.
    op.execute(
        sa.text(
            "UPDATE pending_actions SET execution_id = id WHERE execution_id IS NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE pending_actions SET idempotency_key = CAST(id AS VARCHAR) "
            "WHERE idempotency_key IS NULL"
        )
    )
    op.execute(sa.text("UPDATE pending_actions SET preview = '{}' WHERE preview IS NULL"))
    op.execute(sa.text("UPDATE pending_actions SET warnings = '[]' WHERE warnings IS NULL"))

    inspector = sa.inspect(bind)
    constraints = {
        constraint["name"] for constraint in inspector.get_unique_constraints("pending_actions")
    }
    if "uq_pending_actions_idempotency" not in constraints:
        op.create_unique_constraint(
            "uq_pending_actions_idempotency",
            "pending_actions",
            ["organization_id", "idempotency_key"],
        )
    indexes = {index["name"] for index in inspector.get_indexes("pending_actions")}
    if "ix_pending_actions_actor_state" not in indexes:
        op.create_index(
            "ix_pending_actions_actor_state",
            "pending_actions",
            ["organization_id", "actor_membership_id", "state"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "ix_pending_actions_actor_state" in {
        index["name"] for index in inspector.get_indexes("pending_actions")
    }:
        op.drop_index("ix_pending_actions_actor_state", table_name="pending_actions")
    if "uq_pending_actions_idempotency" in {
        constraint["name"] for constraint in inspector.get_unique_constraints("pending_actions")
    }:
        op.drop_constraint("uq_pending_actions_idempotency", "pending_actions", type_="unique")
    existing = {column["name"] for column in inspector.get_columns("pending_actions")}
    for name, _ in reversed(NEW_COLUMNS):
        if name in existing:
            op.drop_column("pending_actions", name)
