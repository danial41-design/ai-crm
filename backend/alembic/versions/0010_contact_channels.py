"""Give contacts their own channel handles alongside the filed phone number."""

import sqlalchemy as sa

from alembic import op

revision = "0010_contact_channels"
down_revision = "0009_contact_phone_unique"
branch_labels = None
depends_on = None

#: (column, type, index name or None)
CHANNEL_COLUMNS = (
    ("whatsapp", sa.String(50), "ix_contacts_whatsapp"),
    ("telegram", sa.String(120), None),
    ("instagram", sa.String(120), None),
)


def _existing() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns("contacts")}


def upgrade() -> None:
    # 0001 builds the schema with `create_all`, so a fresh database already has these
    # columns and only an existing one needs them added.
    present = _existing()
    for name, column_type, index_name in CHANNEL_COLUMNS:
        if name in present:
            continue
        op.add_column("contacts", sa.Column(name, column_type, nullable=True))
        if index_name:
            op.create_index(index_name, "contacts", [name])

    # Existing WhatsApp contacts were filed by the number they messaged from, so that
    # number is also their channel handle until someone edits the card.
    op.execute(
        sa.text(
            """
            UPDATE contacts
            SET whatsapp = phone
            WHERE whatsapp IS NULL
              AND phone IS NOT NULL
              AND EXISTS (
                  SELECT 1 FROM messages
                  WHERE messages.contact_id = contacts.id
                    AND messages.channel = 'whatsapp'
              )
            """
        )
    )


def downgrade() -> None:
    present = _existing()
    for name, _type, index_name in CHANNEL_COLUMNS:
        if name not in present:
            continue
        if index_name:
            op.drop_index(index_name, table_name="contacts")
        op.drop_column("contacts", name)
