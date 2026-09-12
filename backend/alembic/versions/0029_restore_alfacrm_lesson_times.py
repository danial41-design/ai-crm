"""Restore AlfaCRM lesson times from the lossless imported snapshots."""

from alembic import op


revision = "0029_restore_lesson_times"
down_revision = "0028_teacher_schedule_colors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Every imported lesson retains the untouched AlfaCRM payload in raw_data.
    # Re-project its clock portion instead of asking the operator to re-import
    # tens of thousands of lessons. Native IFlowCRM lessons are deliberately
    # excluded.
    op.execute(
        """
        UPDATE lessons
        SET
            time_from = substring(raw_data->>'time_from' from '([0-9]{1,2}:[0-9]{2})')::time,
            time_to = substring(raw_data->>'time_to' from '([0-9]{1,2}:[0-9]{2})')::time
        WHERE external_source = 'alfacrm'
          AND raw_data ? 'time_from'
          AND raw_data ? 'time_to'
          AND substring(raw_data->>'time_from' from '([0-9]{1,2}:[0-9]{2})') IS NOT NULL
          AND substring(raw_data->>'time_to' from '([0-9]{1,2}:[0-9]{2})') IS NOT NULL
        """
    )


def downgrade() -> None:
    # Restoring the former incorrect fallback values would destroy correct data.
    pass
