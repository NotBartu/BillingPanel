#!/bin/sh
set -e
while true; do
  STAMP=$(date -u +%Y%m%d-%H%M%S)
  pg_dump -h "$PGHOST" -U "$PGUSER" -d "$PGDATABASE" | gzip > "/backups/billing-$STAMP.sql.gz"
  find /backups -name 'billing-*.sql.gz' -mtime +"${BACKUP_KEEP_DAYS:-14}" -delete
  echo "backup $STAMP done"
  sleep $(( ${BACKUP_INTERVAL_HOURS:-24} * 3600 ))
done
