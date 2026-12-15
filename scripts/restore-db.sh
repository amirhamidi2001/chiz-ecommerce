#!/bin/bash
# Restore a backup made by backup-db.sh. DROPS and recreates the target database.
# Procedure: docs/runbooks/backup-restore-drill.md
#
#   restore-db.sh <backup_file.sql.gz>                        -> chiz_restore_test
#   RESTORE_DB_NAME=other restore-db.sh <backup_file.sql.gz>  -> other (deliberate)
set -euo pipefail

if [ -z "${1:-}" ]; then
  echo "Usage: $0 <backup_file.sql.gz>"
  exit 1
fi

BACKUP_FILE="$1"
RESTORE_DB_NAME="${RESTORE_DB_NAME:-chiz_restore_test}"
: "${DATABASE_HOST:?}" "${DATABASE_USER:?}" "${DATABASE_PASSWORD:?}"
export PGPASSWORD="${DATABASE_PASSWORD}"
conn=(-h "${DATABASE_HOST}" -p "${DATABASE_PORT:-5432}" -U "${DATABASE_USER}" --no-password)

case "${RESTORE_DB_NAME}" in
  postgres | template0 | template1) echo "Refusing to drop '${RESTORE_DB_NAME}'."; exit 1 ;;
esac

# Check the file BEFORE anything is dropped.
if ! gzip -t "${BACKUP_FILE}"; then
  echo "ERROR: ${BACKUP_FILE} is missing or damaged. Nothing was changed."
  exit 1
fi
# pg_dump writes this line last; a dump cut short can otherwise restore "successfully".
if ! gunzip -c "${BACKUP_FILE}" | tail -n 20 | grep "PostgreSQL database dump complete" >/dev/null; then
  echo "ERROR: ${BACKUP_FILE} is incomplete. Nothing was changed."
  exit 1
fi

echo "WARNING: this will DROP and recreate database '${RESTORE_DB_NAME}'."
echo "  server: ${DATABASE_HOST}    backup: ${BACKUP_FILE}"
if [ "${RESTORE_DB_NAME}" = "${DATABASE_NAME:-}" ]; then
  echo "  THIS IS THE LIVE APPLICATION DATABASE. Its current contents will be lost."
fi
read -r -p "Continue? (yes/no) " confirm || confirm=""
if [ "${confirm}" != "yes" ]; then
  echo "Aborted."
  exit 1
fi

start=${SECONDS}
dropdb "${conn[@]}" --if-exists "${RESTORE_DB_NAME}"
createdb "${conn[@]}" --template=template0 --encoding=UTF8 "${RESTORE_DB_NAME}"
# ON_ERROR_STOP: without it psql exits 0 after SQL errors.
gunzip -c "${BACKUP_FILE}" |
  psql "${conn[@]}" -d "${RESTORE_DB_NAME}" -X -q -o /dev/null -v ON_ERROR_STOP=1 --single-transaction
psql "${conn[@]}" -d "${RESTORE_DB_NAME}" -X -q -v ON_ERROR_STOP=1 -c "ANALYZE"

echo "Restore complete into '${RESTORE_DB_NAME}' in $((SECONDS - start))s. NOW VERIFY THE DATA."
