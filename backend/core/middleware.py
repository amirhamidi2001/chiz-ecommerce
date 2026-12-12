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

import logging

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
