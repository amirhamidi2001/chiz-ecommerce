# Structured logging and request ids

Production and staging (`core/settings/production.py`) write **one JSON object per line to
stdout**. Development keeps Django's default plain-text console output: `base.py` and
`development.py` define no `LOGGING`.

## Fields

`timestamp` (ISO 8601, UTC offset), `levelname`, `name` (logger), `message`, `request_id`,
`exc_info` (traceback, when present) and anything passed as `extra={...}`.

## Request ids

`core.middleware.RequestIdMiddleware` (first in `MIDDLEWARE`) gives each request a UUID. It
appears as `request.request_id`, the `X-Request-ID` response header (exposed to browsers through
`CORS_EXPOSE_HEADERS`), the `request_id` field on every log line written while handling the
request, and a `request_id` tag on Sentry events. To trace a report: take the id from the
response header (or the Sentry event) and search the logs for it.

* An id sent by the caller is ignored on purpose (log injection, impersonation).
* Lines written outside a request, including **Celery tasks**, show `"-"`. Carrying the id into
  tasks needs a Celery header and is not built.
* It is a `ContextVar`, set and not reset, which is correct under Daphne (ASGI). If this is ever
  served by a WSGI server, reset it on `request_finished`.

## Sentry and these logs are complementary

Sentry turns ERROR+ into grouped, alertable issues (`LoggingIntegration`); the JSON stream carries
everything at INFO+ for searching. Both stay on; each error appears once in each.

## What is deliberately not in the JSON

`core/logging_filters.py` removes two extra fields a JSON format would otherwise print: Celery's
`data` (task args and kwargs: customer phones and names) and `django.request`'s `request`
(its repr includes the query string). The Sentry scrubbing in `core/sentry_scrubbing.py` does NOT
run on log lines.

## Known gaps

* Messages and exception text can still contain what the code puts in them (several existing
  `logger.error` calls include a phone number).
* Daphne's access log (`POST /path?query`) is plain text on stdout and includes query strings.
* The two start-up warnings in `production.py` (`ZARINPAL_SANDBOX`, `ADMIN_IP_ALLOWLIST`) are
  emitted while settings load, before logging is configured, so they are plain text.
* Celery's task logger (`celery.task`, used by `get_task_logger`) keeps Celery's own format.
