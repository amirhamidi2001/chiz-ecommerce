"""
core/logging_filters.py
───────────────────────
Filters for the production JSON log handler (core/settings/production.py).

A JSON formatter writes every ``extra`` field on a record. The plain-text formats used
before never displayed those fields, so switching format would otherwise start shipping
data nobody ever saw in the logs.
"""

import logging


class StripSensitiveExtrasFilter(logging.Filter):
    """
    * ``celery.*``: the ``data`` extra on "Task ... received" / "succeeded" / "raised"
      holds the task's args, kwargs and return value (customer phone numbers and names for
      the SMS and notification tasks). The message already carries the task name and id.
    * ``django.request``: the ``request`` extra is repr(request), which includes the full
      query string (tokens, payment authority). The message already carries the path.
    """

    def filter(self, record):
        if record.name.startswith("celery."):
            record.__dict__.pop("data", None)
        elif record.name == "django.request":
            record.__dict__.pop("request", None)
        return True
