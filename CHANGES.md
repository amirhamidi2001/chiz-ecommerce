# Changes in this package

| Area | Files | Guide |
|---|---|---|
| Staging stack | `docker-compose.staging.yml`, `.env.staging.example`, `frontend/Dockerfile`, `.gitignore` | header of the compose file |
| Missing-migration check and deploy jobs | `.github/ci-additions.yml` (**merge by hand**) | header of that file |
| Zero-downtime deploys | `scripts/rolling-deploy.sh`, `deploy/proxy/`, both compose files, `/api/health/ready/` | `docs/deployment.md` |
| Daily backups | `scripts/backup-db.sh`, `backup` service, `core/tasks.py` | `docs/backups.md` |
| Restore | `scripts/restore-db.sh` | `docs/runbooks/backup-restore-drill.md` |

## To do by hand
1. Merge `.github/ci-additions.yml` into your `ci.yml` (it was not in the uploaded project).
   **Until then there is no migration check and no automated deploy.** Delete the file afterwards.
2. Keep the scripts executable: `git add --chmod=+x scripts/*.sh`
3. Create `.env.staging`; add the `S3_BACKUP_*` / `AWS_*` settings to `.env.prod`.
4. Expect one short outage on the first deploy to the new layout.
5. Run the restore drill on staging and record it in the runbook.

## Not verified
Nothing has run under real Docker or on a server.
