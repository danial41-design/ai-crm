"""Company knowledge base: materials, retrievable chunks, delivery ledger, summaries."""

import sqlalchemy as sa

from alembic import op

revision = "0015_knowledge_base"
down_revision = "0014_pause_ai_reply_whatsapp"
branch_labels = None
depends_on = None

KNOWLEDGE_STATUS = sa.Enum("PROCESSING", "READY", "FAILED", name="knowledgestatus")

#: New permission keys and the default roles that receive them. OWNER is absent on
#: purpose: it holds the "*" wildcard and gains every key automatically.
NEW_PERMISSIONS = {
    "knowledge.read": ("ADMIN", "MANAGER", "EMPLOYEE"),
    "knowledge.create": ("ADMIN", "MANAGER"),
    "knowledge.update": ("ADMIN", "MANAGER"),
    "knowledge.delete": ("ADMIN", "MANAGER"),
}

TABLES = (
    "conversation_summaries",
    "knowledge_deliveries",
    "knowledge_chunks",
    "knowledge_assets",
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    # 0001 builds a fresh database from current metadata with create_all, so an install
    # made after this revision already has the tables and only needs the backfill.
    present = _tables()

    if "knowledge_assets" not in present:
        op.create_table(
            "knowledge_assets",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "organization_id",
                sa.Uuid(),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("media_type", sa.String(160), nullable=False),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("storage_key", sa.String(500), nullable=False),
            sa.Column("byte_size", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("checksum", sa.String(64), nullable=False),
            sa.Column("status", KNOWLEDGE_STATUS, nullable=False),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("extracted_text", sa.Text(), nullable=True),
            sa.Column("tags", sa.JSON(), nullable=False),
            sa.Column("sendable", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("send_conditions", sa.Text(), nullable=True),
            sa.Column(
                "uploaded_by_membership_id",
                sa.Uuid(),
                sa.ForeignKey("organization_memberships.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column(
                "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.UniqueConstraint(
                "organization_id", "checksum", name="uq_knowledge_assets_checksum"
            ),
        )
        op.create_index(
            "ix_knowledge_assets_organization_id", "knowledge_assets", ["organization_id"]
        )
        op.create_index(
            "ix_knowledge_assets_org_status", "knowledge_assets", ["organization_id", "status"]
        )

    if "knowledge_chunks" not in present:
        op.create_table(
            "knowledge_chunks",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "organization_id",
                sa.Uuid(),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "asset_id",
                sa.Uuid(),
                sa.ForeignKey("knowledge_assets.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        )
        op.create_index("ix_knowledge_chunks_asset_id", "knowledge_chunks", ["asset_id"])
        op.create_index("ix_knowledge_chunks_asset", "knowledge_chunks", ["asset_id", "position"])
        op.create_index("ix_knowledge_chunks_org", "knowledge_chunks", ["organization_id"])
        op.create_index(
            "ix_knowledge_chunks_organization_id", "knowledge_chunks", ["organization_id"]
        )

    if "knowledge_deliveries" not in present:
        op.create_table(
            "knowledge_deliveries",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "organization_id",
                sa.Uuid(),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "asset_id",
                sa.Uuid(),
                sa.ForeignKey("knowledge_assets.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "contact_id",
                sa.Uuid(),
                sa.ForeignKey("contacts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "message_id",
                sa.Uuid(),
                sa.ForeignKey("messages.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("external_id", sa.String(255), nullable=True),
            sa.Column(
                "sent_by_membership_id",
                sa.Uuid(),
                sa.ForeignKey("organization_memberships.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "delivered_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.UniqueConstraint(
                "organization_id", "asset_id", "contact_id", name="uq_knowledge_delivery_target"
            ),
        )
        op.create_index(
            "ix_knowledge_deliveries_organization_id",
            "knowledge_deliveries",
            ["organization_id"],
        )

    if "conversation_summaries" not in present:
        op.create_table(
            "conversation_summaries",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "organization_id",
                sa.Uuid(),
                sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "contact_id",
                sa.Uuid(),
                sa.ForeignKey("contacts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("summary", sa.Text(), nullable=False),
            sa.Column("covered_message_id", sa.Uuid(), nullable=True),
            sa.Column("covered_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column(
                "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.UniqueConstraint(
                "organization_id", "contact_id", name="uq_conversation_summary_contact"
            ),
        )
        op.create_index(
            "ix_conversation_summaries_organization_id",
            "conversation_summaries",
            ["organization_id"],
        )

    _grant_permissions()


def _grant_permissions() -> None:
    """Give existing tenants the new keys.

    Roles are provisioned once, when an organization registers, so a tenant created
    before this revision would otherwise never gain the knowledge permissions and its
    admins would get 403 on a feature they can see in the UI.
    """
    bind = op.get_bind()
    for key, role_keys in NEW_PERMISSIONS.items():
        bind.execute(
            # The same value is bound twice under two names on purpose: Postgres types a
            # bare `SELECT $2` as text and `key = $2` as varchar, and reusing one
            # placeholder for both makes the parameter ambiguous and fails the migration.
            sa.text(
                "INSERT INTO permissions (id, key, description) "
                "SELECT :id, :key, :description "
                "WHERE NOT EXISTS (SELECT 1 FROM permissions WHERE key = :existing)"
            ),
            {
                "id": _uuid(),
                "key": key,
                "existing": key,
                "description": f"Permission: {key}",
            },
        )
        for role_key in role_keys:
            bind.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT roles.id, permissions.id FROM roles, permissions "
                    "WHERE roles.key = :role_key AND permissions.key = :key "
                    "AND NOT EXISTS ("
                    "  SELECT 1 FROM role_permissions rp "
                    "  WHERE rp.role_id = roles.id AND rp.permission_id = permissions.id"
                    ")"
                ),
                {"role_key": role_key, "key": key},
            )


def _uuid() -> object:
    from uuid import uuid4

    bind = op.get_bind()
    # SQLite stores the Uuid type as a 32-character hex string; Postgres wants the
    # dashed form its uuid type parses.
    return uuid4() if bind.dialect.name != "sqlite" else uuid4().hex


def downgrade() -> None:
    bind = op.get_bind()
    for key in NEW_PERMISSIONS:
        bind.execute(
            sa.text(
                "DELETE FROM role_permissions WHERE permission_id IN "
                "(SELECT id FROM permissions WHERE key = :key)"
            ),
            {"key": key},
        )
        bind.execute(sa.text("DELETE FROM permissions WHERE key = :key"), {"key": key})

    present = _tables()
    for table in TABLES:
        if table in present:
            op.drop_table(table)
    KNOWLEDGE_STATUS.drop(bind, checkfirst=True)
