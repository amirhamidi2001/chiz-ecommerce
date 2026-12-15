#!/bin/bash
# Dump the database, keep 7 days locally, copy off-host if S3_BACKUP_BUCKET is set.
# Runs in the `backup` service (docs/backups.md). Exits non-zero on any failure.
set -euo pipefail

: "${DATABASE_HOST:?}" "${DATABASE_USER:?}" "${DATABASE_NAME:?}" "${DATABASE_PASSWORD:?}"
export PGPASSWORD="${DATABASE_PASSWORD}"
umask 077 # dumps hold customer data

TIMESTAMP=$(date -u +%Y%m%d_%H%M%S) # UTC, whoever starts it
BACKUP_DIR="${BACKUP_DIR:-/backups}"
BACKUP_FILE="${BACKUP_DIR}/chiz_${TIMESTAMP}.sql.gz"

mkdir -p "${BACKUP_DIR}"
# Written under another name first, so a failed dump never looks like a backup.
trap 'rm -f "${BACKUP_FILE}.partial"' EXIT

# The timeouts add up to less than the Celery task's 600s.
timeout 420 pg_dump \
  -h "${DATABASE_HOST}" -p "${DATABASE_PORT:-5432}" -U "${DATABASE_USER}" -d "${DATABASE_NAME}" \
  --no-password --no-owner --no-privileges \
  | gzip > "${BACKUP_FILE}.partial"
mv "${BACKUP_FILE}.partial" "${BACKUP_FILE}"

echo "Backup created: ${BACKUP_FILE} ($(du -h "${BACKUP_FILE}" | cut -f1))"

# Local retention (older than 7 days). Only reached after a good dump, so a run of failures
# never removes the last good copies. Expiry of S3 copies belongs to a bucket lifecycle rule.
find "${BACKUP_DIR}" -name "chiz_*.sql.gz*" -mmin +10080 -delete

if [ -n "${S3_BACKUP_BUCKET:-}" ]; then
  # Some S3-compatible providers reject the newer default checksums.
  export AWS_REQUEST_CHECKSUM_CALCULATION="${AWS_REQUEST_CHECKSUM_CALCULATION:-when_required}"
  endpoint=()
  [ -z "${S3_ENDPOINT_URL:-}" ] || endpoint=(--endpoint-url "${S3_ENDPOINT_URL}")
  timeout 150 aws "${endpoint[@]}" s3 cp --only-show-errors \
    "${BACKUP_FILE}" "s3://${S3_BACKUP_BUCKET}/db-backups/$(basename "${BACKUP_FILE}")"
  echo "Uploaded to s3://${S3_BACKUP_BUCKET}/db-backups/"
else
  echo "S3_BACKUP_BUCKET is not set: this backup exists on this host only."
fi
