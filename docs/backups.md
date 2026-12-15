# Database backups

Daily at 03:00 Tehran time, Celery Beat queues `core.tasks.backup_database`. The `backup`
service runs `scripts/backup-db.sh`: a gzipped `pg_dump` in `/backups` (kept 7 days), then a
copy to S3-compatible storage.

## Settings (`.env.prod` / `.env.staging`)

    S3_BACKUP_BUCKET=          # empty = local only: NO protection if the host is lost
    S3_ENDPOINT_URL=           # for non-AWS providers; omit for AWS
    AWS_ACCESS_KEY_ID=
    AWS_SECRET_ACCESS_KEY=
    AWS_DEFAULT_REGION=
    BACKUP_LOCAL_DIR=          # optional host path; read by Compose, so deploy with --env-file

In the bucket (the script cannot do these):
* Keep it private and encrypted; the dumps contain customer data and are not encrypted here.
* Give the key upload-only permission and enable versioning (or object lock), so a
  compromised server cannot destroy the copies.
* Add a lifecycle rule to expire old objects.
* Use a different bucket and key for staging.

The default local volume is on the same disk as the database, and `docker compose down -v`
deletes both.

## Run one now

    docker compose --env-file .env.prod -f docker-compose.prod.yml exec backup /backup-db.sh

Or through Celery, then watch the result in the worker log:

    docker compose --env-file .env.prod -f docker-compose.prod.yml exec backup celery -A core call core.tasks.backup_database
    docker compose --env-file .env.prod -f docker-compose.prod.yml logs --tail 30 backup

## Restore

Follow [runbooks/backup-restore-drill.md](runbooks/backup-restore-drill.md). Restoring from S3
needs a separate read key, kept off the server.

## Not covered yet
* **No one is notified of a failure.** It appears only in the `backup` service log. Epic 26
  must alert on failures AND on the newest backup being older than a day.
* Uploaded media files are not backed up.
* Up to 24 hours of data can be lost (no point-in-time recovery).
