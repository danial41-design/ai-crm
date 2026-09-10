"""Which preset a role was filled from.

Presentation only. The column records where a role's settings came from so the
editor can show «Шаблон роли» when the role is reopened; nothing consults it when
deciding what a member may do. A role that was tuned away from its preset keeps
the label and its own permissions, which is why the value can be stale without
being wrong.

NULL for every role that exists today, including the bootstrapped four: they were
never filled from a preset.
"""

import sqlalchemy as sa

from alembic import op

revision = "0028_role_template"
down_revision = "0027_role_access_fields"
branch_labels = None
depends_on = None


def _columns(table_name: str = "roles") -> set[str]:
    return {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    # 0001 builds a fresh installation straight from the current metadata, so on
    # a new database the column already exists by the time this runs.
    if "template" not in _columns():
        op.add_column("roles", sa.Column("template", sa.String(length=32), nullable=True))


def downgrade() -> None:
    if "template" in _columns():
        op.drop_column("roles", "template")
