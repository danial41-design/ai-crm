"""Rank, system flag and menu scope on a role.

The role table already carried a name and its permissions. «Доступ в CRM» needs
three more things it could not express:

* ``rank`` — seniority, so a role cannot edit one at or above its own level;
* ``is_system`` — the four roles every organization is bootstrapped with, which
  may be copied and tuned but never deleted;
* ``menu_items`` — which sections of the workspace the role may open, narrower
  than what its permissions already allow.

``menu_items`` defaults to empty, meaning "not narrowed": every role that exists
today keeps every section its permissions already granted, so upgrading takes
nothing away from anybody.
"""

import sqlalchemy as sa
from sqlalchemy.sql import table, column

from alembic import op

revision = "0027_role_access_fields"
down_revision = "0026_finance_record_timestamps"
branch_labels = None
depends_on = None

#: Seniority of the bootstrapped roles. Only the ordering matters.
SYSTEM_RANKS = {"OWNER": 1000, "ADMIN": 800, "MANAGER": 500, "EMPLOYEE": 100}


def _columns(table_name: str = "roles") -> set[str]:
    return {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table_name)}


def upgrade() -> None:
    # 0001 builds a fresh installation straight from the current metadata, so on
    # a new database these already exist by the time this runs.
    existing = _columns()
    if "rank" not in existing:
        op.add_column("roles", sa.Column("rank", sa.Integer(), nullable=False, server_default="100"))
    if "is_system" not in existing:
        op.add_column(
            "roles", sa.Column("is_system", sa.Boolean(), nullable=False, server_default="false")
        )
    if "is_active" not in existing:
        op.add_column(
            "roles", sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true")
        )
    if "menu_items" not in existing:
        op.add_column(
            "roles", sa.Column("menu_items", sa.JSON(), nullable=False, server_default="[]")
        )

    # «Последний вход» in the users table, and the per-organization details of a
    # person: on the membership because one person may work in two organizations
    # with different branches in each.
    if "last_login_at" not in _columns("users"):
        op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    if "profile" not in _columns("organization_memberships"):
        op.add_column(
            "organization_memberships",
            sa.Column("profile", sa.JSON(), nullable=False, server_default="{}"),
        )

    # Mark the roles that were bootstrapped, so they cannot be deleted out from
    # under an organization. Matched on `key`, which is unique per organization.
    roles = table("roles", column("key", sa.String), column("rank", sa.Integer),
                  column("is_system", sa.Boolean))
    for key, rank in SYSTEM_RANKS.items():
        op.execute(
            roles.update().where(roles.c.key == op.inline_literal(key)).values(
                rank=op.inline_literal(rank), is_system=op.inline_literal(True)
            )
        )


def downgrade() -> None:
    existing = _columns()
    for name in ("menu_items", "is_active", "is_system", "rank"):
        if name in existing:
            op.drop_column("roles", name)
    if "profile" in _columns("organization_memberships"):
        op.drop_column("organization_memberships", "profile")
    if "last_login_at" in _columns("users"):
        op.drop_column("users", "last_login_at")
