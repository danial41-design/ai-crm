"""Native teachers, their contacts, and the lesson link.

A teacher existed only as an :class:`ExternalImportRecord` — a lossless copy of
another CRM's row, replaced on every sync. Nothing an operator sets (a colour, a
responsible manager, a status) can live there, so the section needs a table it
owns. ``external_id`` keeps the link to the imported row without either side
owning the other's fields.

``lessons.teacher_ids`` is the identity link the schedule needs; ``teacher_names``
stays as the display copy an import fills in.
"""

import sqlalchemy as sa

from alembic import op

revision = "0023_teachers"
down_revision = "0022_merge_heads"
branch_labels = None
depends_on = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    tables = _tables()
    # 0001 builds a fresh installation straight from the current metadata, so on a
    # new database these already exist by the time this runs.
    if "teachers" not in tables:
        op.create_table(
            "teachers",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("organization_id", sa.Uuid(), nullable=False),
            sa.Column("full_name", sa.String(length=240), nullable=False),
            sa.Column("birth_date", sa.Date(), nullable=True),
            sa.Column("gender", sa.String(length=16), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("responsible_membership_id", sa.Uuid(), nullable=True),
            sa.Column(
                "status", sa.String(length=16), nullable=False, server_default="ACTIVE"
            ),
            sa.Column("color", sa.String(length=9), nullable=True),
            sa.Column("branch_ids", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("external_source", sa.String(length=64), nullable=True),
            sa.Column("external_id", sa.String(length=120), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["responsible_membership_id"],
                ["organization_memberships.id"],
                ondelete="SET NULL",
            ),
        )
        op.create_index("ix_teachers_organization_id", "teachers", ["organization_id"])
        op.create_index("ix_teachers_full_name", "teachers", ["full_name"])
        op.create_index("ix_teachers_birth_date", "teachers", ["birth_date"])
        op.create_index("ix_teachers_external_id", "teachers", ["external_id"])
        op.create_index(
            "ix_teachers_responsible_membership_id", "teachers", ["responsible_membership_id"]
        )
        op.create_index("ix_teachers_tenant_status", "teachers", ["organization_id", "status"])
        op.create_index("ix_teachers_tenant_name", "teachers", ["organization_id", "full_name"])

    if "teacher_contacts" not in tables:
        op.create_table(
            "teacher_contacts",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("organization_id", sa.Uuid(), nullable=False),
            sa.Column("teacher_id", sa.Uuid(), nullable=False),
            sa.Column("kind", sa.String(length=24), nullable=False),
            sa.Column("value", sa.String(length=320), nullable=False),
            sa.Column("note", sa.String(length=160), nullable=True),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["teacher_id"], ["teachers.id"], ondelete="CASCADE"),
        )
        op.create_index(
            "ix_teacher_contacts_organization_id", "teacher_contacts", ["organization_id"]
        )
        op.create_index("ix_teacher_contacts_teacher_id", "teacher_contacts", ["teacher_id"])
        op.create_index(
            "ix_teacher_contacts_tenant_value", "teacher_contacts", ["organization_id", "value"]
        )

    lesson_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("lessons")}
    if "teacher_ids" not in lesson_columns:
        op.add_column(
            "lessons", sa.Column("teacher_ids", sa.JSON(), nullable=False, server_default="[]")
        )


def downgrade() -> None:
    lesson_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("lessons")}
    if "teacher_ids" in lesson_columns:
        op.drop_column("lessons", "teacher_ids")
    tables = _tables()
    if "teacher_contacts" in tables:
        op.drop_table("teacher_contacts")
    if "teachers" in tables:
        op.drop_table("teachers")
