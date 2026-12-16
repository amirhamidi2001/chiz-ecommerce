"""
core/settings/production.py
─────────────────────────────
Production overrides — HTTPS, SMTP email, strict security headers.

Usage:
    DJANGO_SETTINGS_MODULE=core.settings.production
"""

import copy
import logging

import sentry_sdk
from decouple import config
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

from core.sentry_scrubbing import scrub_breadcrumb, scrub_event

from .base import *  # noqa: F401, F403

logger = logging.getLogger(__name__)

# ─── Core ─────────────────────────────────────────────────────────────────────
DEBUG = False

ALLOWED_HOSTS = config("ALLOWED_HOSTS").split(",")


# ─── Error tracking (Sentry) ───────────────────────────────────────────────────
# Initialised first so the warnings and errors raised further down are covered.
# Configured here only: development.py never imports this module. Inert while
# SENTRY_DSN is empty. Applies to web, Celery worker, beat and backup processes.
#
# Do not upgrade to sentry-sdk 3.x by bumping the pin alone: it rejects
# send_default_pii with a TypeError at startup, and its other options differ.
SENTRY_DSN = config("SENTRY_DSN", default="")
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(),
            CeleryIntegration(),
            # Every logger.error() / .exception() becomes an event.
            # level=None: log lines are not kept as breadcrumbs (they can hold
            # PII and OTP codes, e.g. from the console SMS provider).
            LoggingIntegration(level=None, event_level="ERROR"),
        ],
        traces_sample_rate=config("SENTRY_TRACES_SAMPLE_RATE", default=0.1, cast=float),
        environment=config("ENVIRONMENT", default="production"),
        # PII: customer names, addresses, phones and payment data must not leave.
        send_default_pii=False,
        # Both are ON by default regardless of send_default_pii: POST bodies
        # (checkout address, phone) and stack-frame variables (order, user, OTP).
        max_request_body_size="never",
        include_local_variables=False,
        before_send=scrub_event,
        before_send_transaction=scrub_event,
        before_breadcrumb=scrub_breadcrumb,
    )


# ─── Logging — one JSON object per line ───────────────────────────────────────
# Production/staging only. base.py has no LOGGING and development.py keeps Django's default
# plain-text console output, the same base/override split used for every other
# environment-specific setting here.
#
# Complementary to Sentry, not duplicated by it: Sentry's LoggingIntegration hooks every
# logger regardless of handlers or propagate, and turns ERROR+ into grouped, alertable
# issues; this config ships everything at INFO+ to stdout for the log aggregator.
#
# Every app logger (payments, notifications, ...) reaches "root" and needs no entry here;
# add one only to give a logger a different level.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "core.middleware.RequestIdLogFilter"},
        "strip_sensitive": {"()": "core.logging_filters.StripSensitiveExtrasFilter"},
    },
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "format": "%(levelname)s %(name)s %(message)s %(request_id)s",
            # ISO 8601 with a UTC offset: %(asctime)s is local time with no zone, which
            # aggregators misread. Extra={...} fields and tracebacks (exc_info) are included.
            "timestamp": True,
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            # stdout, not StreamHandler's default stderr: shippers commonly tag every stderr
            # line as an error, whatever level the JSON says.
            "stream": "ext://sys.stdout",
            "formatter": "json",
            "filters": ["request_id", "strip_sensitive"],
        },
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}


# ─── CORS — production frontend origin only ───────────────────────────────────
CORS_ALLOWED_ORIGINS = config(
    "CORS_ALLOWED_ORIGINS",
    default="https://yourdomain.com",
).split(",")


# ─── Email — SMTP via Gmail (or any provider) ─────────────────────────────────
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = config("EMAIL_HOST", default="smtp.gmail.com")
EMAIL_PORT = config("EMAIL_PORT", default=587, cast=int)
EMAIL_USE_TLS = config("EMAIL_USE_TLS", default=True, cast=bool)
EMAIL_HOST_USER = config("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD")
DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default=config("EMAIL_HOST_USER"))


# ─── Frontend URL ─────────────────────────────────────────────────────────────
FRONTEND_URL = config("FRONTEND_URL")


# ─── SMS provider (Feature 2.2.1 / Task 16.2.1.1) ─────────────────────────────
# Real Kavenegar delivery by default. development.py pins the console provider
# instead (which only prints — see its docstring); it must never be used here.
# KAVENEGAR_API_KEY / KAVENEGAR_SENDER_LINE are read from the environment in
# base.py.
#
# Same design choice as the ZarinPal check below: a WARNING at settings-import
# time rather than a hard startup failure (this module can legitimately run in
# a staging environment), so a deployment that forgot the credentials — and
# would otherwise only find out when the first OTP fails — says so on boot.
SMS_PROVIDER_CLASS = config(
    "SMS_PROVIDER_CLASS", default="notifications.sms.kavenegar.KavenegarSMSProvider"
)

if SMS_PROVIDER_CLASS.endswith(".ConsoleSMSProvider"):
    logger.warning(
        "SMS_PROVIDER_CLASS is the console provider under production settings: "
        "no SMS will actually be delivered (OTP login will silently never "
        "reach any phone)."
    )
elif (
    SMS_PROVIDER_CLASS == "notifications.sms.kavenegar.KavenegarSMSProvider"
    and not KAVENEGAR_API_KEY  # noqa: F405 — from .base
):
    logger.warning(
        "KAVENEGAR_API_KEY is empty while Kavenegar is the SMS provider: every "
        "SMS (including OTP codes) will fail until it is set."
    )


# ─── Payment gateway (Feature 6.1.1 / Task 6.2.1.1) ────────────────────────────
# ZARINPAL_SANDBOX and ZARINPAL_MERCHANT_ID are intentionally NOT overridden
# here — they're read from the environment via core/settings/base.py's
# `config(...)` calls, same as everywhere else. A real production deployment
# MUST set BOTH explicitly via environment variables:
#     ZARINPAL_SANDBOX=False
#     ZARINPAL_MERCHANT_ID=<your real ZarinPal merchant ID>
# If either is forgotten, the app does NOT crash and does NOT silently start
# accepting real charges — it silently stays in harmless sandbox mode (no real
# money collected, per base.py's safe default=True). That's the safe failure
# direction, but a deployment sitting in sandbox mode while believing it's
# live is still a real problem that should be caught before going live —
# hence the check below.
#
# Design choice — a WARNING, not a hard startup-blocking error:
# A legitimate staging environment might deliberately run this exact
# production settings module (DEBUG=False, real-looking ALLOWED_HOSTS, etc.)
# while intentionally keeping ZARINPAL_SANDBOX=True for a smoke test against
# production-like infrastructure without risking real money. A hard block
# here would make that valid use case impossible. So this only logs.
#
# Design choice — a plain logging call here, not a django.core.checks
# registration: this project has no existing django.core.checks usage to
# follow as precedent, and two things make a registered system check a poor
# fit anyway: (1) `core` is the project's settings/config package, not an
# entry in INSTALLED_APPS, so there's no AppConfig.ready() to hook into, and
# (2) Django's checks framework only runs automatically under `manage.py`
# commands (runserver, check, migrate, ...) — it does NOT run just because a
# WSGI/ASGI server (gunicorn/daphne) imports this settings module directly,
# which is how this app actually runs in production. A plain statement here
# fires unconditionally at settings-import time, on every process boot,
# regardless of how the process was started — which is the actual goal.
if not DEBUG and ZARINPAL_SANDBOX:  # noqa: F405 — ZARINPAL_SANDBOX from .base
    logger.warning(
        "ZARINPAL_SANDBOX is True while DEBUG=False (production settings). "
        "If this is a genuine production deployment, real payments will NOT "
        "be collected until ZARINPAL_SANDBOX=False is set explicitly via the "
        "environment. If this is a deliberate staging/smoke-test environment "
        "running production-like settings on purpose, this warning is "
        "expected and safe to ignore."
    )


# ─── HTTP Security Headers ────────────────────────────────────────────────────
# These are safe to enable once your TLS cert is in place.
SECURE_SSL_REDIRECT = config("SECURE_SSL_REDIRECT", default=True, cast=bool)
# The container healthcheck calls this over plain http from inside the container.
SECURE_REDIRECT_EXEMPT = [r"^api/health/ready/$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# HSTS — tell browsers to always use HTTPS for this domain
SECURE_HSTS_SECONDS = 31536000  # 1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# Misc headers
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_BROWSER_XSS_FILTER = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"

# Session & CSRF cookie hardening
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
CSRF_COOKIE_HTTPONLY = False  # React needs to read the CSRF token
CSRF_COOKIE_SAMESITE = "Lax"


# ─── Content-Security-Policy rollout (django-csp 4.x) ─────────────────────────
# The directives live in base.py (CONTENT_SECURITY_POLICY). Here we only decide whether the browser
# ENFORCES them or merely REPORTS violations.
#
# >>> OPS: this ships in REPORT-ONLY mode (CSP_REPORT_ONLY defaults to True): the browser sends the
# >>> header as Content-Security-Policy-Report-Only, logs every violation to its console, and blocks
# >>> NOTHING. Leave it that way through a full traffic cycle (at least a week, including a real
# >>> checkout, an admin session and a Django-admin image upload), watch for violations — in the
# >>> browser console, and in the collector behind CSP_REPORT_URI if you set one — and only then set
# >>> CSP_REPORT_ONLY=False in the production environment to start enforcing. A clean DevTools
# >>> console on a handful of pages is not enough; real users hit paths you did not.
#
# CSP_REPORT_ONLY is an ENVIRONMENT variable here, read into a private name on purpose. Do NOT
# turn it into a Django setting called CSP_REPORT_ONLY: that is django-csp's pre-4.0 name, and 4.x
# answers it with the Error-level system check csp.E001, which blocks migrate/runserver — and the
# production compose file runs `manage.py migrate` on boot. In 4.x report-only mode is a separate
# setting, CONTENT_SECURITY_POLICY_REPORT_ONLY, which is what we set below.
#
# CSP_REPORT_URI (optional, default empty): where browsers POST violation reports, e.g. a hosted
# collector or a Sentry security endpoint. Empty = reports are visible only in the browser console
# of whoever hits the violation, i.e. effectively invisible to ops for real users. Set it before
# relying on the rollout period above.
_csp_report_only = config("CSP_REPORT_ONLY", default=True, cast=bool)
_csp_report_uri = config("CSP_REPORT_URI", default="")

CONTENT_SECURITY_POLICY = copy.deepcopy(
    CONTENT_SECURITY_POLICY
)  # noqa: F405 — from .base
if _csp_report_uri:
    CONTENT_SECURITY_POLICY["DIRECTIVES"]["report-uri"] = [_csp_report_uri]

if _csp_report_only:
    CONTENT_SECURITY_POLICY_REPORT_ONLY = CONTENT_SECURITY_POLICY
    CONTENT_SECURITY_POLICY = None  # nothing enforced while observing

# Relationship to the headers above (checked, not just assumed): SECURE_SSL_REDIRECT and the HSTS
# settings are Django's SecurityMiddleware; X_FRAME_OPTIONS is XFrameOptionsMiddleware. django-csp
# does not manage either, and we do not enable its `upgrade-insecure-requests` directive, which is
# the only one that could overlap with the HTTPS redirect. `frame-ancestors 'none'` and
# X_FRAME_OPTIONS = "DENY" state the same rule; both stay (the latter covers older browsers).


# ─── Admin IP allowlist (core.middleware.AdminIPAllowlistMiddleware) ───────────
# The settings and their meaning live in base.py; ops guide and prerequisites:
# backend/docs/adr/0007-admin-ip-allowlist.md.
if not ADMIN_IP_ALLOWLIST:  # noqa: F405 — from .base
    # Not an error: empty is the deliberate safe default (it can never lock admins out).
    # But in production it means the admin is reachable from any address, so say so on boot.
    logger.warning(
        "ADMIN_IP_ALLOWLIST is empty: the Django admin is reachable from ANY IP address. "
        "Set it to your office/VPN egress ranges (and restrict it at the reverse proxy too) "
        "to add a network-level control that does not depend on admin credentials."
    )

if TRUST_X_FORWARDED_FOR and TRUSTED_PROXY_COUNT < 1:  # noqa: F405
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "TRUST_X_FORWARDED_FOR is on but TRUSTED_PROXY_COUNT < 1: set it to the number of "
        "trusted reverse proxies in front of Django (1 for client -> nginx -> Daphne)."
    )
