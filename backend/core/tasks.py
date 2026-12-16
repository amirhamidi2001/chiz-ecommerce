import logging
import subprocess

import sentry_sdk
from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)

# Mounted only into the `backup` service; CELERY_TASK_ROUTES sends the task there.
BACKUP_SCRIPT = "/backup-db.sh"


@shared_task
def celery_health_check() -> str:
    return f"Celery is healthy as of {timezone.now().isoformat()}"


@shared_task
def backup_database() -> str:
    """Run the backup script. Failures go to Sentry and are re-raised for Celery."""
    try:
        result = subprocess.run(
            [BACKUP_SCRIPT], capture_output=True, text=True, timeout=600
        )
        if result.returncode != 0:
            raise RuntimeError(f"Database backup failed: {result.stderr}")
    except Exception as exc:  # script missing, timeout, or non-zero exit
        sentry_sdk.capture_exception(exc, tags={"task": "backup_database"})
        raise
    # TODO: alert when the newest backup is too old. A stopped backup worker raises
    # nothing at all, so no exception handler here can catch that.
    logger.info(result.stdout)
    return result.stdout
