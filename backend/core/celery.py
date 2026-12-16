import os

from celery import Celery
from celery.signals import after_setup_logger

# manage.py uses this same default (core.settings.development) — matched
# here for consistency. wsgi.py/asgi.py default to the bare "core.settings"
# package instead, which is empty and non-functional on its own; production
# already depends entirely on the container's DJANGO_SETTINGS_MODULE env var
# being set correctly for the app to run at all, independent of Celery, so
# this setdefault is a safe local-dev fallback, not something that can
# override a correctly-configured production environment.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings.development")

app = Celery("chiz")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    print(f"Request: {self.request!r}")


@after_setup_logger.connect
def apply_project_logging(**kwargs):
    """
    Celery replaces the root logger's handlers with its own plain-text one when a worker (and
    each prefork child) starts, which would drop the JSON format for every task log line.
    Re-apply settings.LOGGING afterwards. Does nothing where LOGGING is unset (development),
    leaving Celery's own console format alone. Settings are read here, not at import:
    core/__init__.py imports this module while settings are still loading.
    """
    from logging.config import dictConfig

    from django.conf import settings

    if settings.LOGGING:
        dictConfig(settings.LOGGING)
