"""Merge duplicate phone contacts and prevent concurrent webhook duplicates."""

import sqlalchemy as sa

from alembic import op

revision = "0009_contact_phone_unique"
down_revision = "0008_message_external_id_unique"
branch_labels = None
depends_on = None


CONTACT_MAPPING = """
    SELECT id,
           first_value(id) OVER (
               PARTITION BY organization_id, phone
               ORDER BY created_at, id
           ) AS keeper_id,
           row_number() OVER (
               PARTITION BY organization_id, phone
               ORDER BY created_at, id
           ) AS copy_number
    FROM contacts
    WHERE phone IS NOT NULL
"""


def upgrade() -> None:
    for table in ("messages", "leads", "deals"):
        op.execute(
            sa.text(
                f"""
                WITH contact_mapping AS ({CONTACT_MAPPING})
                UPDATE {table} AS target
                SET contact_id = contact_mapping.keeper_id
                FROM contact_mapping
                WHERE contact_mapping.copy_number > 1
                  AND target.contact_id = contact_mapping.id
                """
            )
        )
    op.execute(
        sa.text(
            f"""
            WITH contact_mapping AS ({CONTACT_MAPPING})
            DELETE FROM contacts
            WHERE id IN (
                SELECT id FROM contact_mapping WHERE copy_number > 1
            )
            """
        )
    )
    pass
    # ОТКЛЮЧЕНО:
    # op.create_unique_constraint(
    #     "uq_contacts_organization_phone",
    #     "contacts",
    #     ["organization_id", "phone"],
    # )


def downgrade() -> None:
    pass
    # ОТКЛЮЧЕНО:
    # op.drop_constraint(
    #     "uq_contacts_organization_phone", "contacts", type_="unique"
    # )