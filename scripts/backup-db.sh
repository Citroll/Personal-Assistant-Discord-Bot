#!/usr/bin/env bash
# Backs up the bot's PostgreSQL database. Run nightly from cron; see README.
# Old backups are deleted only after a new one has been written and checked.
set -euo pipefail
umask 077  # backups are readable only by the user running this

BACKUP_DIR="${BACKUP_DIR:-$HOME/backups/discord-bot-db}"
KEEP_DAYS="${KEEP_DAYS:-14}"

cd "$(dirname "$0")/.."
mkdir -p "$BACKUP_DIR"

final="$BACKUP_DIR/bot-$(date +%Y%m%d-%H%M%S).dump"
partial="$final.partial"
trap 'rm -f "$partial"' EXIT
trap 'echo "$(date "+%F %T") BACKUP FAILED" >&2' ERR

docker compose exec -T db pg_dump -U bot -Fc bot </dev/null >"$partial"
# Read the whole dump back, so a damaged one is never kept.
docker compose exec -T db pg_restore -f /dev/null <"$partial"
mv "$partial" "$final"

find "$BACKUP_DIR" -maxdepth 1 -name 'bot-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "$(date "+%F %T") OK $(basename "$final") ($(stat -c %s "$final") bytes)"
