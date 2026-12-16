"""
core/middleware.py
──────────────────
AdminIPAllowlistMiddleware: restrict WHO can reach the Django admin by network origin, as a
second control that does not depend on credentials. Design notes and the deployment
prerequisites (read them before enabling): backend/docs/adr/0007-admin-ip-allowlist.md.

Defence in depth, not the only layer: the enforcing layer should ALSO be the reverse proxy in
front of Daphne (it rejects before a Django worker is touched). This middleware is the
application-side layer that still holds if the proxy config drifts or is bypassed.
"""

import contextvars
import logging
import uuid

import sentry_sdk
from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.conf import settings
from django.http import HttpResponseForbidden

from core.ip_allowlist import ip_in_allowlist, parse_client_ip

logger = logging.getLogger(__name__)


class AdminIPAllowlistMiddleware:
    """
    Active only when settings.ADMIN_IP_ALLOWLIST is non-empty. EMPTY (the default) = this
    middleware does nothing at all: an unset or mistyped variable must never lock every admin
    out of a deployment they may be unable to fix remotely. The feature is opted into by
    populating the variable, never enforced by omission.

    Dual sync/async: a sync-only middleware would make Django hop to a thread for EVERY
    request under Daphne, even with the feature off.
    """

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        self.async_mode = iscoroutinefunction(get_response)
        if self.async_mode:
            markcoroutinefunction(self)

    def __call__(self, request):
        if self.async_mode:
            return self.__acall__(request)
        denied = self._check(request)
        if denied is not None:
            return denied
        return self.get_response(request)

    async def __acall__(self, request):
        denied = self._check(request)  # pure CPU, no I/O: safe to run inline
        if denied is not None:
            return denied
        return await self.get_response(request)

    # ── decision ──────────────────────────────────────────────────────────────────────
    def _check(self, request):
        """Return a 403 response if the request must be refused, else None."""
        allowlist = settings.ADMIN_IP_ALLOWLIST
        if not allowlist or not self._is_protected_path(request.path_info):
            return None
        client_ip = self._get_client_ip(request)
        if client_ip is not None and ip_in_allowlist(client_ip, allowlist):
            return None
        # `%r` + truncation: the header values are client-controlled (log injection).
        logger.warning(
            "Blocked admin request from %s (allowlist active)",
            (
                str(client_ip)
                if client_ip is not None
                else repr(self._raw_client(request)[:64])
            ),
        )
        return HttpResponseForbidden("Access denied.")

    @staticmethod
    def _protected_prefixes():
        admin = "/" + settings.ADMIN_URL.strip("/") + "/"
        extra = [
            "/" + p.lstrip("/")
            for p in getattr(settings, "ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES", [])
        ]
        return (admin, *extra)

    def _is_protected_path(self, path_info):
        # Compare with a trailing slash so "/admin" is protected too (not just redirected by
        # APPEND_SLASH), while "/administrator/" is not mistaken for "/admin/".
        path = path_info if path_info.endswith("/") else path_info + "/"
        return any(path.startswith(prefix) for prefix in self._protected_prefixes())

    # ── client address ────────────────────────────────────────────────────────────────
    @staticmethod
    def _raw_client(request):
        return request.META.get("REMOTE_ADDR") or ""

    def _get_client_ip(self, request):
        """
        The client's ipaddress object, or None when it cannot be determined (=> denied).

        TRUST_X_FORWARDED_FOR=False (default): REMOTE_ADDR only. The header is ignored, since
        any client can send one.

        TRUST_X_FORWARDED_FOR=True: only safe when a trusted reverse proxy is the ONLY way to
        reach Django (close port 8000, see the ADR). Each trusted proxy APPENDS the address it
        saw connecting, so the entry that is trustworthy is the Nth from the RIGHT
        (N = TRUSTED_PROXY_COUNT). The LEFT-most entry is whatever the client sent: reading it
        lets anyone claim an allowlisted address with `X-Forwarded-For: <allowed ip>`.
        """
        remote_addr = request.META.get("REMOTE_ADDR")
        if not settings.TRUST_X_FORWARDED_FOR:
            return parse_client_ip(remote_addr)

        header = request.META.get("HTTP_X_FORWARDED_FOR")
        if not header:
            return parse_client_ip(remote_addr)  # no proxy hop: the peer is the client

        entries = [part.strip() for part in header.split(",")]
        trusted = settings.TRUSTED_PROXY_COUNT
        if trusted < 1 or len(entries) < trusted:
            return None  # fewer hops than trusted proxies: malformed or forged -> fail closed
        return parse_client_ip(entries[-trusted])


# ── request id ────────────────────────────────────────────────────────────────────────
# A ContextVar, not threading.local: under Daphne many requests share one thread (async
# views, and sync views hop through asgiref), so a thread-local would leak one request's id
# into another's log lines. asgiref copies the context into the threads it hands sync code to.
_request_id = contextvars.ContextVar("request_id", default="-")


def get_request_id():
    """The id of the request being handled in this context, or "-" outside a request."""
    return _request_id.get()


class RequestIdMiddleware:
    """
    Gives every request a fresh id: ``request.request_id``, the ``X-Request-ID`` response
    header (on error responses too: Django has already turned an exception into a 500 by the
    time it returns here), a ``request_id`` field on every log line (RequestIdLogFilter), and
    a ``request_id`` tag on Sentry events, so a customer's screenshot or a Sentry issue can be
    matched to its exact log lines.

    An id sent by the caller is deliberately ignored: it would let anyone inject text into
    the logs or pose as another request. First in MIDDLEWARE so every other middleware's log
    lines, and the responses they short-circuit (CORS preflight, HTTPS redirect, a refused
    admin request), carry it.

    The id is set and never reset. Django logs an error response that a view RETURNED (the
    ``django.request`` "Bad Gateway: /api/..." line) after the whole middleware chain has
    returned, so resetting here would blank the id on exactly the lines you most want to
    correlate. Under ASGI (Daphne, which this project serves with) every request runs in its
    own task and context, so the value ends with the request. A WSGI server would keep the
    last id on a worker thread until the next request replaced it: if you ever serve with
    gunicorn, add a reset on ``request_finished``.
    """

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        self.async_mode = iscoroutinefunction(get_response)
        if self.async_mode:
            markcoroutinefunction(self)

    def __call__(self, request):
        if self.async_mode:
            return self.__acall__(request)
        self._begin(request)
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        return response

    async def __acall__(self, request):
        self._begin(request)
        response = await self.get_response(request)
        response["X-Request-ID"] = request.request_id
        return response

    @staticmethod
    def _begin(request):
        request_id = str(uuid.uuid4())
        request.request_id = request_id
        sentry_sdk.set_tag("request_id", request_id)  # no-op while Sentry is off
        _request_id.set(request_id)


class RequestIdLogFilter(logging.Filter):
    """Stamps ``record.request_id`` on every record so the JSON format's field is always set."""

    def filter(self, record):
        record.request_id = get_request_id()
        return True
