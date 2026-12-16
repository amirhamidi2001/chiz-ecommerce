# Sentry error tracking

Backend (Django, Celery worker/beat/backup) and the React storefront report to Sentry.
Both are OFF until a DSN is set, and never active in development (`development.py` does not
import the Sentry setup).

## Configuration

| Variable | Where | Default | Notes |
| --- | --- | --- | --- |
| `SENTRY_DSN` | `.env.prod` / `.env.staging` | empty = off | Backend and Celery. |
| `SENTRY_TRACES_SAMPLE_RATE` | same | `0.1` | Performance sampling. |
| `ENVIRONMENT` | same | `production` | Staging sets `staging` in `docker-compose.staging.yml`. |
| `VITE_SENTRY_DSN` | frontend build arg | empty = off | Baked into the bundle: **rebuild** after changing. Staging uses `STAGING_VITE_SENTRY_DSN`. |
| `VITE_ENVIRONMENT` | frontend build arg | `production` | Staging pins `staging`. |

The browser needs the DSN's ingest host in `connect-src` (`frontend/nginx.conf`).

## What is and is not sent

Personal data must not reach Sentry (customer names, addresses, phones, payment data).

* `send_default_pii=False` is NOT sufficient on its own. The SDK still attaches request bodies
  and stack-frame variables by default, so `max_request_body_size="never"` and
  `include_local_variables=False` are set too.
* `core/sentry_scrubbing.py` removes phone numbers, emails, query strings, the Kavenegar API
  key in URLs and PostgreSQL `DETAIL:` text (it quotes whole rows) from every event,
  transaction and breadcrumb. `frontend/src/utils/sentryScrub.js` does the same in the browser.
* Pattern matching cannot recognise a name or an address in free text: never put one in a log
  line or exception message. Add narrow context deliberately (`sentry_sdk.set_tag("order_number", ...)`).

## Do not just bump the version

`sentry-sdk` is pinned to 2.78.0. 3.x rejects `send_default_pii` with a `TypeError` at startup,
has dropped the `django`/`celery` extras and changed the logging and scrubbing options
(`data_collection` replaces the PII flag; `EventScrubber` is gone). `@sentry/react` 11 collects
cookies, user info and bodies by default, hence the explicit `dataCollection` block in
`src/main.jsx`. Migrate on purpose, with a DSN set in staging, never with an empty one: an
unset DSN hides every start-up error in `sentry_sdk.init`.

## What becomes an event

* Unhandled exceptions in Django views and Celery tasks.
* Every `logger.error()` / `logger.exception()` (LoggingIntegration, `event_level="ERROR"`).
  `logger.warning()` is NOT sent. Example: a single failed payment gateway logs a warning only;
  the error event appears when every gateway in the chain fails.
* Browser: render errors (via the error boundary), unhandled exceptions and rejections.

## Verifying against a real Sentry project (staging)

1. Backend: temporarily add a view that raises, hit it, find the event. Remove the view.
2. Logging: make the payment gateway fail in staging (point it at an unreachable host, or break
   the sandbox merchant ID) and call `POST /api/payments/initiate/`: expect one event from
   logger `payments.views`, "All configured payment gateways failed...".
3. Celery: raise inside a task on the worker and confirm it arrives.
4. Browser: temporarily render a component that throws, confirm the Persian fallback and the event.
5. Open each event and confirm no phone, email, address, token or API key is visible.
