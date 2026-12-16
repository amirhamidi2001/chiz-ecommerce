"""
Structured JSON logging (core/settings/production.py) and RequestIdMiddleware.

Django applies LOGGING once, in django.setup(); override_settings cannot switch it on in a
running process. The production configuration is therefore exercised in a SUBPROCESS started
under the production settings, exactly as test_sentry.py does for Sentry.
"""

import asyncio
import contextvars
import json
import logging
import os
import subprocess
import sys
import textwrap
import uuid
from datetime import datetime
from io import StringIO
from unittest import mock

import pytest
from django.conf import settings
from django.http import HttpResponse
from django.test import AsyncClient, Client, override_settings
from django.urls import path
from pythonjsonlogger.json import JsonFormatter

from core.celery import apply_project_logging
from core.logging_filters import StripSensitiveExtrasFilter
from core.middleware import RequestIdLogFilter, get_request_id
from core.tests.test_sentry import PRODUCTION_ENV

test_logger = logging.getLogger("test.logging")


def run_in_subprocess(code, settings_module="core.settings.production", **env):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import django; django.setup()\n" + textwrap.dedent(code),
        ],
        cwd=settings.BASE_DIR,
        env={
            **os.environ,
            **PRODUCTION_ENV,
            "DJANGO_SETTINGS_MODULE": settings_module,
            "SENTRY_DSN": "",
            **env,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result


def json_lines(stdout):
    """Every stdout line must be JSON: one non-JSON line breaks a log aggregator's parser."""
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


# ── test URLconf (ROOT_URLCONF below points at this module) ───────────────────────────


def logging_view(request):
    test_logger.info("inside view", extra={"path_seen": request.path})
    return HttpResponse(request.request_id)


def returned_error_view(request):
    return HttpResponse("bad gateway", status=502)


def crashing_view(request):
    raise RuntimeError("boom")


async def slow_view(request, name):
    await asyncio.sleep(0.05)  # let the two concurrent requests interleave
    test_logger.info("slow view %s", name, extra={"name_seen": name})
    return HttpResponse(request.request_id)


urlpatterns = [
    path("log/", logging_view),
    path("returned-502/", returned_error_view),
    path("crash/", crashing_view),
    path("slow/<str:name>/", slow_view),
]


@pytest.fixture
def capture():
    """Captures test.logging records as the production JSON handler would format them."""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(
        JsonFormatter("%(levelname)s %(name)s %(message)s %(request_id)s")
    )
    handler.addFilter(RequestIdLogFilter())
    test_logger.addHandler(handler)
    previous = test_logger.level
    test_logger.setLevel(logging.INFO)
    yield lambda: json_lines(stream.getvalue())
    test_logger.removeHandler(handler)
    test_logger.setLevel(previous)


# ── production output ─────────────────────────────────────────────────────────────────


def test_production_logging_emits_parseable_json_with_request_id():
    result = run_in_subprocess("""
        import json, logging
        from django.http import HttpResponse
        from django.test import RequestFactory
        from core.middleware import RequestIdMiddleware

        log = logging.getLogger("test.logging")
        log.info("before request")

        def view(request):
            log.info("inside request", extra={"order": "ORD-1"})
            return HttpResponse("ok")

        response = RequestIdMiddleware(view)(RequestFactory().get("/x"))
        try:
            1 / 0
        except ZeroDivisionError:
            log.exception("failed")
        print(json.dumps({"_header": response["X-Request-ID"]}))
        """)
    records = json_lines(result.stdout)  # raises if ANY stdout line is not JSON
    header = next(r["_header"] for r in records if "_header" in r)
    by_message = {r["message"]: r for r in records if r.get("name") == "test.logging"}

    inside = by_message["inside request"]
    assert inside["levelname"] == "INFO"
    assert inside["request_id"] == header  # same id as the X-Request-ID response header
    assert inside["order"] == "ORD-1"  # extra={...} fields become JSON fields
    assert datetime.fromisoformat(inside["timestamp"]).utcoffset() is not None
    assert by_message["before request"]["request_id"] == "-"
    assert "ZeroDivisionError" in by_message["failed"]["exc_info"]


def test_json_logs_and_sentry_both_receive_an_error():
    result = run_in_subprocess(
        """
        import json, logging, sentry_sdk
        from django.http import HttpResponse
        from django.test import RequestFactory
        from core.middleware import RequestIdMiddleware

        sent = []
        sentry_sdk.get_client().transport.capture_envelope = sent.append
        log = logging.getLogger("test.logging")

        def view(request):
            log.error("gateway down for order %s", "ORD-9")
            return HttpResponse("ok")

        response = RequestIdMiddleware(view)(RequestFactory().get("/x"))
        events = [e.get_event() for e in sent if e.get_event()]
        print(json.dumps({"_sentry": [e for e in events if "logentry" in e],
                          "_header": response["X-Request-ID"]}))
        """,
        SENTRY_DSN="http://key@127.0.0.1:9/1",
    )
    records = json_lines(result.stdout)
    summary = next(r for r in records if "_sentry" in r)
    stdout_errors = [
        r for r in records if r.get("message") == "gateway down for order ORD-9"
    ]

    assert len(stdout_errors) == 1  # JSON log line: once, not duplicated
    assert len(summary["_sentry"]) == 1  # Sentry event: once, not duplicated
    assert summary["_sentry"][0]["tags"]["request_id"] == summary["_header"]
    assert stdout_errors[0]["request_id"] == summary["_header"]


# ── RequestIdMiddleware ───────────────────────────────────────────────────────────────


@override_settings(ROOT_URLCONF="core.tests.test_logging")
def test_response_has_a_fresh_request_id_and_log_lines_share_it(capture):
    client = Client()
    first = client.get("/log/")
    second = client.get("/log/")

    for response in (first, second):
        assert str(uuid.UUID(response["X-Request-ID"])) == response["X-Request-ID"]
        assert (
            response.content.decode() == response["X-Request-ID"]
        )  # request.request_id
    assert first["X-Request-ID"] != second["X-Request-ID"]

    lines = [r for r in capture() if r["message"] == "inside view"]
    assert [r["request_id"] for r in lines] == [
        first["X-Request-ID"],
        second["X-Request-ID"],
    ]


@override_settings(ROOT_URLCONF="core.tests.test_logging")
def test_request_id_is_on_error_responses_and_ignores_a_caller_supplied_one():
    client = Client(raise_request_exception=False)
    crashed = client.get("/crash/", HTTP_X_REQUEST_ID="attacker-chosen")
    returned = client.get("/returned-502/")

    assert crashed.status_code == 500
    assert returned.status_code == 502
    assert uuid.UUID(crashed["X-Request-ID"])
    assert uuid.UUID(returned["X-Request-ID"])


@override_settings(ROOT_URLCONF="core.tests.test_logging")
def test_concurrent_requests_do_not_share_an_id(capture):
    """The reason for a ContextVar: two interleaved requests on one thread."""

    async def both():
        client = AsyncClient()
        return await asyncio.gather(client.get("/slow/a/"), client.get("/slow/b/"))

    response_a, response_b = asyncio.run(both())
    ids = {"a": response_a["X-Request-ID"], "b": response_b["X-Request-ID"]}
    assert ids["a"] != ids["b"]

    lines = {r["name_seen"]: r["request_id"] for r in capture() if "name_seen" in r}
    assert lines == ids  # each log line carries ITS OWN request's id


def test_outside_a_request_the_id_is_a_dash():
    # A fresh context: the sync test client above leaves its last id on this thread's context
    # (see RequestIdMiddleware: ASGI gives each real request its own).
    def check():
        assert get_request_id() == "-"
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "m", None, None)
        assert RequestIdLogFilter().filter(record) is True
        assert record.request_id == "-"

    contextvars.Context().run(check)


# ── what the JSON handler must not start shipping ─────────────────────────────────────


def make_record(name, **extra):
    record = logging.LogRecord(name, logging.INFO, __file__, 1, "m", None, None)
    record.__dict__.update(extra)
    return record


def test_celery_task_args_and_request_repr_are_dropped_from_log_records():
    celery_record = make_record("celery.worker.strategy", data={"args": "('0912...',)"})
    django_record = make_record(
        "django.request", request="<R: GET '/p?token=T'>", status_code=502
    )
    app_record = make_record("payments.views", data="kept")
    for record in (celery_record, django_record, app_record):
        assert StripSensitiveExtrasFilter().filter(record) is True

    assert not hasattr(celery_record, "data")
    assert not hasattr(django_record, "request")
    assert django_record.status_code == 502
    assert app_record.data == "kept"  # only the two known-sensitive sources are touched


# ── Celery ────────────────────────────────────────────────────────────────────────────


def test_celery_reapplies_project_logging_only_when_configured():
    config = {"version": 1}
    with mock.patch("logging.config.dictConfig") as dict_config:
        with override_settings(LOGGING=config):
            apply_project_logging()
        dict_config.assert_called_once_with(config)

    with mock.patch("logging.config.dictConfig") as dict_config:
        with override_settings(LOGGING={}):
            apply_project_logging()
        dict_config.assert_not_called()  # development: Celery keeps its own console format


# ── development stays human-readable ──────────────────────────────────────────────────


def test_development_logging_is_unchanged_and_plain_text():
    # The test run itself uses development.py.
    assert settings.LOGGING == {}
    result = run_in_subprocess(
        """
        import json, logging
        from django.conf import settings
        handlers = logging.getLogger().handlers + logging.getLogger("django").handlers
        logging.getLogger("test.logging").warning("plain warning")
        print(json.dumps({
            "logging": settings.LOGGING,
            "json_handlers": [h for h in handlers
                              if type(h.formatter).__name__ == "JsonFormatter"],
            "root_handlers": len(logging.getLogger().handlers),
        }, default=str))
        """,
        settings_module="core.settings.development",
    )
    summary = json.loads(result.stdout.splitlines()[-1])
    assert summary == {"logging": {}, "json_handlers": [], "root_handlers": 0}
    assert result.stderr.strip().endswith("plain warning")  # not a JSON object
    with pytest.raises(ValueError):
        json.loads(result.stderr.strip().splitlines()[-1])
