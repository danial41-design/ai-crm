#!/usr/bin/env sh
set -eu
: "${DATABASE_URL:?DATABASE_URL is required}"
: "${BACKUP_PATH:?BACKUP_PATH is required}"
: "${ALLOW_DESTRUCTIVE_RESTORE:?Set ALLOW_DESTRUCTIVE_RESTORE=true after verifying the target database}"

if [ "$ALLOW_DESTRUCTIVE_RESTORE" != "true" ]; then
  printf 'Refusing destructive restore: ALLOW_DESTRUCTIVE_RESTORE must equal true.\n' >&2
  exit 2
fi
if [ ! -f "$BACKUP_PATH" ]; then
  printf 'Backup does not exist: %s\n' "$BACKUP_PATH" >&2
  exit 2
fi
if [ -f "${BACKUP_PATH}.sha256" ]; then
  sha256sum --check "${BACKUP_PATH}.sha256"
fi
pg_restore --list "$BACKUP_PATH" >/dev/null
pg_restore --clean --if-exists --no-owner --exit-on-error --dbname="$DATABASE_URL" "$BACKUP_PATH"

printf 'Restore completed: %s\n' "$BACKUP_PATH"
