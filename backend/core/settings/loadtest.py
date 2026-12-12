"""
core/settings/loadtest.py
─────────────────────────
Settings for the k6 load-test environment (backend/loadtests/). NEVER production.

    LOADTEST_ALLOW=true DJANGO_SETTINGS_MODULE=core.settings.loadtest \
        daphne -b 127.0.0.1 -p 8000 core.asgi:application

The aim is to measure the APPLICATION, so this is as production-shaped as can be
without a real payment gateway or real customers: DEBUG is off (DEBUG=True makes
Django keep every SQL query in memory, which slows requests down and leaks), the
real PostgreSQL database and Redis cache are used, the real throttle classes stay
installed, and nothing else in base.py is touched. It differs from production in
exactly four deliberate ways, all below:

  1. Throttle CEILINGS are lifted. The API rate-limits per client IP (anon
     100/min, register/login 10/min), and a load generator is one IP, so with the
     real limits a load test measures the rate limiter (a wall of HTTP 429s), not
     the app. The throttle classes still run on every request (same Redis
     round-trips), only the numbers change. What the real limits do from one IP is
     documented separately in loadtests/RESULTS.md.
  2. The payment gateways are an instant local stub, so POST /api/payments/initiate/
     runs all of its own code (order lookup, gateway-config read, PaymentTransaction
     insert) but makes no outbound HTTP call. See loadtests/stub_gateway.py.
  3. Email is discarded (no SMTP). Welcome emails are still QUEUED to Celery
     exactly as in production; no worker is running unless you start one.
  4. SSL redirect / HSTS are not enabled (k6 talks plain HTTP to localhost).

It refuses to load unless LOADTEST_ALLOW=true, so it cannot be selected by
accident. It also refuses to load against a database whose name looks like
production.
"""

from decouple import config
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401, F403
from .base import DATABASES
from .base import REST_FRAMEWORK as _BASE_REST_FRAMEWORK

if not config("LOADTEST_ALLOW", default=False, cast=bool):
    raise ImproperlyConfigured(
        "core.settings.loadtest lifts rate limits and stubs payments; it is only for a "
        "dedicated load-test environment. Set LOADTEST_ALLOW=true to confirm that is "
        "what this is."
    )

_db_name = str(config("DATABASE_NAME", default="")).lower()
if any(marker in _db_name for marker in ("prod", "live")):
    raise ImproperlyConfigured(
        f"DATABASE_NAME={_db_name!r} looks like a production database. "
        "Load tests create thousands of users and orders; use a dedicated database."
    )

# Flag read by `manage.py seed_loadtest`, which will not run without it.
LOADTEST_MODE = True

DEBUG = False
ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="localhost,127.0.0.1").split(",")

# ── 1. throttle ceilings lifted (classes and scopes unchanged) ───────────────
# LOADTEST_KEEP_THROTTLES=true keeps the real limits, to measure what the rate limiter itself does
# to a single-IP load generator (see loadtests/RESULTS.md); never use it for capacity numbers.
if not config("LOADTEST_KEEP_THROTTLES", default=False, cast=bool):
    REST_FRAMEWORK = {
        **_BASE_REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            scope: "1000000/min"
            for scope in _BASE_REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        },
    }

# ── experiment knob: persistent DB connections ───────────────────────────────
# Production settings leave CONN_MAX_AGE at Django's default of 0 (a new PostgreSQL connection per
# request). DB_CONN_MAX_AGE=60 lets a load test measure what connection reuse would change. It is a
# measurement aid, not a recommendation; the default here matches production (0).
DATABASES["default"]["CONN_MAX_AGE"] = config("DB_CONN_MAX_AGE", default=0, cast=int)

# ── 2. instant stub gateways, same names the app resolves ────────────────────
PAYMENT_GATEWAY_CLASSES = {
    name: "loadtests.stub_gateway.InstantStubGateway"
    for name in ("zarinpal", "zibal", "idpay")
}

# ── 3. no real email ─────────────────────────────────────────────────────────
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
DEFAULT_FROM_EMAIL = "loadtest@example.invalid"

# base.py does not define FRONTEND_URL (only development.py / production.py do), but
# the registration and payment views read it, so a settings module built on base
# must provide it or POST /api/auth/register/ answers 500.
FRONTEND_URL = config("FRONTEND_URL", default="http://localhost:3000")

# Console SMS provider writes to the log on every send; nothing in the load-test
# flows sends SMS, but make sure no real provider could ever be selected here.
SMS_PROVIDER_CLASS = "notifications.sms.console.ConsoleSMSProvider"
