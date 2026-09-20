"""Disable IFlow runtime for AlfaCRM-only organizations.

Revision ID: 0032_alfa_runtime_off
Revises: 0031_voice_test_call_logs
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0032_alfa_runtime_off"
down_revision: str | None = "0031_voice_test_call_logs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Old organizations can predate the explicit product selector. For every
    # workspace that is explicitly Alfa-only, persist the hard kill switch rather
    # than relying solely on runtime guards.
    op.execute(
        """
        UPDATE organizations
        SET settings = jsonb_set(
            COALESCE(settings, '{}'::jsonb),
            '{autopilot}',
            COALESCE(settings->'autopilot', '{}'::jsonb) || '{"ai_enabled": false}'::jsonb,
            true
        )
        WHERE settings->>'workspace_profile' = 'ALFA'
        """
    )
    # A WAHA row is both the IFlow channel and the credential for its webhook.
    # Removing it immediately invalidates the signed ingress endpoint.
    op.execute(
        """
        DELETE FROM integrations
        WHERE provider = 'waha'
          AND organization_id IN (
              SELECT id FROM organizations
              WHERE settings->>'workspace_profile' = 'ALFA'
          )
        """
    )


def downgrade() -> None:
    # Deleted credentials and webhook secrets must never be reconstructed.
    pass
