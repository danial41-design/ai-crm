#!/usr/bin/env sh
set -eu
: "${DATABASE_URL:?DATABASE_URL is required}"
: "${BACKUP_PATH:?BACKUP_PATH is required}"

backup_dir=$(dirname "$BACKUP_PATH")
mkdir -p "$backup_dir"
partial_path="${BACKUP_PATH}.partial.$$"
trap 'rm -f "$partial_path"' EXIT HUP INT TERM

pg_dump --format=custom --no-owner --file="$partial_path" "$DATABASE_URL"
pg_restore --list "$partial_path" >/dev/null
chmod 600 "$partial_path"
mv "$partial_path" "$BACKUP_PATH"
sha256sum "$BACKUP_PATH" >"${BACKUP_PATH}.sha256"
trap - EXIT HUP INT TERM

printf 'Backup created and verified: %s\n' "$BACKUP_PATH"
