"""Birth date and gender on contacts.

Both are ordinary attributes of the person a client card is about, and both are
things the client list is expected to filter and sort by ("birthday this month").
They live on `contacts` rather than in `custom_data` because a query has to be
able to reach them, and because a JSON blob cannot be indexed by month.

Nullable throughout: every existing row stays valid and nothing that writes a
contact today has to start supplying them.
"""

import sqlalchemy as sa

from alembic import op

revision = "0020_contact_person_details"
down_revision = "0019_scenario_followups"
branch_labels = None
depends_on = None

_COLUMNS = ("birth_date", "gender")


def _present() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns("contacts")}


def upgrade() -> None:
    # 0001 builds a fresh installation straight from the current metadata, so on
    # a new database these columns already exist by the time this runs.
    existing = _present()
    if "birth_date" not in existing:
        op.add_column("contacts", sa.Column("birth_date", sa.Date(), nullable=True))
    if "gender" not in existing:
        op.add_column("contacts", sa.Column("gender", sa.String(length=16), nullable=True))


def downgrade() -> None:
    existing = _present()
    for column in _COLUMNS:
        if column in existing:
            op.drop_column("contacts", column)
