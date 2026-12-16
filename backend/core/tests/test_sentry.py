"""
Sentry wiring (core/settings/production.py) and PII scrubbing.

The test settings are development.py, which never touches Sentry, so the
production module is imported in a SUBPROCESS: that exercises the real
``sentry_sdk.init`` call without leaving a global client in the test process.
"""

import json
import os
import subprocess
import sys
import textwrap

from django.conf import settings

from core.sentry_scrubbing import scrub_breadcrumb, scrub_event, scrub_text

PRODUCTION_ENV = {
    "DJANGO_SETTINGS_MODULE": "core.settings.production",
    "SECRET_KEY": "test-only-secret-key",
    "DATABASE_NAME": "unused",
    "DATABASE_USER": "unused",
    "DATABASE_PASSWORD": "unused",
    "DATABASE_HOST": "127.0.0.1",
    "ALLOWED_HOSTS": "localhost",
    "EMAIL_HOST_USER": "test@example.invalid",
    "EMAIL_HOST_PASSWORD": "unused",
    "FRONTEND_URL": "http://localhost",
}


def run_under_production_settings(code, dsn):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import django; django.setup()\n" + textwrap.dedent(code),
        ],
        cwd=settings.BASE_DIR,
        env={**os.environ, **PRODUCTION_ENV, "SENTRY_DSN": dsn},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.splitlines()[-1])


def test_unconfigured_sentry_is_inert_and_errors_behave_normally():
    out = run_under_production_settings(
        """
        import json, logging, sentry_sdk
        try:
            raise RuntimeError("intentional")
        except RuntimeError:
            logging.getLogger("test").exception("intentional")
        print(json.dumps({"active": sentry_sdk.get_client().is_active()}))
        """,
        dsn="",
    )
    assert out == {"active": False}


def test_configured_sentry_turns_log_errors_into_scrubbed_events():
    out = run_under_production_settings(
        """
        import json, logging, sentry_sdk
        client = sentry_sdk.get_client()
        sent = []
        client.transport.capture_envelope = sent.append
        def handler():
            address = "LOCAL" + "-VARIABLE"
            raise RuntimeError("failed for buyer@example.com")
        try:
            handler()
        except RuntimeError:
            logging.getLogger("test").exception("SMS to %s failed", "09123456789")
        events = [e.get_event() for e in sent if e.get_event()]
        print(json.dumps({
            "events": events,
            "pii": client.options["send_default_pii"],
            "bodies": client.options["max_request_body_size"],
        }))
        """,
        dsn="http://key@127.0.0.1:9/1",
    )
    assert out["pii"] is False
    assert out["bodies"] == "never"
    [event] = out["events"]
    dumped = json.dumps(event)
    assert "09123456789" not in dumped
    assert "buyer@example.com" not in dumped
    # Frame locals are off (the source line shows only the two halves).
    assert "LOCAL-VARIABLE" not in dumped
    assert event["logentry"]["message"] == "SMS to %s failed"


def test_database_error_detail_is_removed():
    message = (
        'null value in column "tax" violates not-null constraint\n'
        "DETAIL:  Failing row contains (3, ORD-1, Sara, Valiasr St)."
    )
    assert "Valiasr" not in scrub_text(message)
    assert "not-null constraint" in scrub_text(message)


def test_secrets_in_urls_are_removed():
    url = "https://api.kavenegar.com/v1/SECRETKEY/sms/send.json"
    assert "SECRETKEY" not in scrub_text(url)
    assert "abc123" not in scrub_text("GET /api/payments/callback/?Authority=abc123")


def test_persian_digit_phone_is_removed():
    assert "۰۹۱۲۳۴۵۶۷۸۹" not in scrub_text("sent to ۰۹۱۲۳۴۵۶۷۸۹")


def test_order_numbers_survive():
    text = "All gateways failed for order ORD-0912AB, amount 91234567890123"
    assert scrub_text(text) == text


def test_event_request_body_cookies_query_and_user_are_dropped():
    event = scrub_event(
        {
            "request": {
                "url": "http://x/api/",
                "data": {"full_name": "Sara"},
                "cookies": {"sessionid": "s"},
                "query_string": "token=t",
            },
            "user": {"id": 1},
        }
    )
    assert event == {"request": {"url": "http://x/api/"}}


def test_breadcrumb_query_is_dropped():
    crumb = scrub_breadcrumb({"data": {"url": "http://x/a", "http.query": "q=1"}})
    assert crumb["data"] == {"url": "http://x/a"}
