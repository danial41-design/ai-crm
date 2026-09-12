"""Give already-imported teachers a readable, stable calendar colour."""

from alembic import op


revision = "0028_teacher_schedule_colors"
down_revision = "0027_pass_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # AlfaCRM's current teacher response carries no colour.  This fills only
    # missing values; a colour picked by a person in IFlowCRM is never changed.
    op.execute(
        """
        UPDATE teachers
        SET color = CASE mod(abs(hashtext(coalesce(external_id, id::text))::bigint), 6)
            WHEN 0 THEN '#0071E3'
            WHEN 1 THEN '#34A853'
            WHEN 2 THEN '#7C3AED'
            WHEN 3 THEN '#EF6C00'
            WHEN 4 THEN '#D92D78'
            ELSE '#129E9E'
        END
        WHERE color IS NULL OR btrim(color) = ''
        """
    )


def downgrade() -> None:
    # A data migration cannot distinguish its generated values from a colour
    # that was subsequently chosen by an operator, so it is intentionally
    # non-destructive on downgrade.
    pass
