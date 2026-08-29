"""Track a message's media kind (e.g. a transcribed voice note)."""

import sqlalchemy as sa

from alembic import op

revision = "0013_message_media_type"
down_revision = "0012_autopilot_engine"
branch_labels = None
depends_on = None


def _has_media_type() -> bool:
    inspector = sa.inspect(op.get_bind())
    return "media_type" in {column["name"] for column in inspector.get_columns("messages")}


def upgrade() -> None:
    # 0001 creates from current metadata on a fresh installation.
    if not _has_media_type():
        op.add_column("messages", sa.Column("media_type", sa.String(length=32), nullable=True))


def downgrade() -> None:
    if _has_media_type():
        op.drop_column("messages", "media_type")
