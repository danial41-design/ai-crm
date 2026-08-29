"""
Fixes a real upstream bug in crm-ai-main: migration 0001_initial.py uses
Base.metadata.create_all(bind=op.get_bind()), which creates every table
using the CURRENT state of app/models.py — not a historical snapshot frozen
at the time 0001 was written. Since models.py's Lead class already has
ai_paused, a truly fresh install gets that column created immediately by
migration 0001, and migration 0007's later `op.add_column(..., "ai_paused")`
then fails with DuplicateColumnError on any clean database.

This only breaks fresh installs (a database that already went through
incremental history over time never hits this, since ai_paused would have
been added by 0007 before create_all() in 0001 ever "saw" it as part of the
current model — this only bites brand-new deployments like this one).

Fix: make 0007's upgrade() check for the column's existence first (idempotent),
so it's a no-op when create_all() in 0001 already created it, and still works
correctly on an older/incrementally-migrated database where it doesn't exist
yet.

Run this from the crm-ai-main project root (where backend/ lives):

    python3 apply_migration_0007_fix.py

Creates a .bak_zakaz backup. Safe to re-run.
"""
import shutil
import sys
from pathlib import Path

TARGET = Path("backend/alembic/versions/0007_lead_ai_control.py")
MARKER = "# ZAKAZ_IDEMPOTENT_MIGRATION_FIX_V1"

if not TARGET.exists():
    print(f"ERROR: {TARGET} not found. Run this from the crm-ai-main project root.")
    sys.exit(1)

src = TARGET.read_text(encoding="utf-8")

if MARKER in src:
    print("Already patched (marker found). Nothing to do.")
    sys.exit(0)

OLD = (
    'def upgrade() -> None:\n'
    '    op.add_column(\n'
    '        "leads",\n'
    '        sa.Column("ai_paused", sa.Boolean(), server_default=sa.false(), nullable=False),\n'
    '    )\n'
)
if src.count(OLD) != 1:
    print(f"ERROR: expected exactly 1 occurrence of the upgrade() function, found {src.count(OLD)}. Aborting.")
    sys.exit(1)

NEW = (
    MARKER + "\n"
    'def upgrade() -> None:\n'
    '    bind = op.get_bind()\n'
    '    inspector = sa.inspect(bind)\n'
    '    existing_columns = {col["name"] for col in inspector.get_columns("leads")}\n'
    '    if "ai_paused" not in existing_columns:\n'
    '        op.add_column(\n'
    '            "leads",\n'
    '            sa.Column("ai_paused", sa.Boolean(), server_default=sa.false(), nullable=False),\n'
    '        )\n'
)
src = src.replace(OLD, NEW, 1)

backup = TARGET.with_suffix(".py.bak_zakaz")
shutil.copy(TARGET, backup)
TARGET.write_text(src, encoding="utf-8")

print(f"Patched {TARGET}")
print(f"Backup saved to {backup}")
