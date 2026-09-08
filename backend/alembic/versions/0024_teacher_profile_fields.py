"""Qualification, photo and hire date on a teacher.

The three fields AlfaCRM's teacher record carries that this model did not:
``teacher-to-skill`` (what they are qualified to teach), ``avatar_url`` and
``e_date``. They are columns rather than a JSON blob because the roster shows
and sorts by them.

Nullable throughout: every existing teacher stays valid.
"""

import sqlalchemy as sa

from alembic import op

revision = "0024_teacher_profile_fields"
down_revision = "0023_teachers"
branch_labels = None
depends_on = None

_COLUMNS = {
    "qualification": sa.Column("qualification", sa.String(length=240), nullable=True),
    "avatar_url": sa.Column("avatar_url", sa.String(length=1000), nullable=True),
    "hired_at": sa.Column("hired_at", sa.Date(), nullable=True),
}


def _present() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("teachers")}


def upgrade() -> None:
    # 0001 builds a fresh installation from the current metadata, so on a new
    # database these already exist by the time this runs.
    existing = _present()
    for name, column in _COLUMNS.items():
        if name not in existing:
            op.add_column("teachers", column)


def downgrade() -> None:
    existing = _present()
    for name in _COLUMNS:
        if name in existing:
            op.drop_column("teachers", name)
