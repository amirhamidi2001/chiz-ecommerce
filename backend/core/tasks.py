import logging
import subprocess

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
    """Run the backup script. A failure raises, so Celery records and logs it."""
    result = subprocess.run(
        [BACKUP_SCRIPT], capture_output=True, text=True, timeout=600
    )
    if result.returncode != 0:
        # TODO(Epic 26): alert on this, and on the newest backup being too old
        # (a stopped backup worker raises nothing at all).
        raise RuntimeError(f"Database backup failed: {result.stderr}")
    logger.info(result.stdout)
    return result.stdout
