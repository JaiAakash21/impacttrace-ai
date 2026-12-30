#!/usr/bin/env bash
# ImpactTrace AI PostgreSQL backup & verification script
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/impacttrace-${TIMESTAMP}.sql.gz"

mkdir -p "${BACKUP_DIR}"
: "${DATABASE_URL:?DATABASE_URL must be set}"

echo "Backing up PostgreSQL to ${OUT_FILE}..."
pg_dump "${DATABASE_URL}" | gzip > "${OUT_FILE}"
sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"
echo "Backup complete: ${OUT_FILE}"
echo "To restore: gunzip -c ${OUT_FILE} | psql \$DATABASE_URL"
