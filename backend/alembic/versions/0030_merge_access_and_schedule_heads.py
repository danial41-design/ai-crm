"""Merge the access-control and AlfaCRM schedule migration branches.

Both branches start at ``0027_pass_records``.  One adds role/access columns;
the other adds teacher colours and repairs imported lesson times.  Keeping both
heads made Alembic leave the access branch unapplied on existing databases.
This merge revision contains no schema operation of its own: it makes a deploy
apply both already-independent histories exactly once.
"""

from alembic import op  # noqa: F401 - standard Alembic revision module shape


revision = "0030_merge_access_schedule"
down_revision = ("0029_restore_lesson_times", "0028_role_template")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
