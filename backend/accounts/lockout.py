"""
accounts/lockout.py
───────────────────
django-axes glue for the JWT login endpoint (see the AXES_* block in core/settings/base.py and
backend/docs/adr/0006-account-lockout.md).

Why this module exists: axes already *tracks and enforces* lockout on LoginView with no code at
all, because SimpleJWT's serializer calls django.contrib.auth.authenticate(request, ...) and axes'
backend vetoes locked accounts there. What it does NOT do, on a DRF view, is *say so*: AxesMiddleware
renders its lockout response from a flag on the Django HttpRequest, but DRF hands the backend its
own Request wrapper, so the flag never reaches the middleware. Left alone, a locked-out user who
types the CORRECT password gets the generic 401 "no active account found" — indistinguishable from
a wrong password. LoginView therefore asks axes directly (AxesProxyHandler.is_allowed, the same
function the backend uses to veto) and answers with a proper 429.

A second gap of the same kind: AXES_RESET_ON_SUCCESS clears an account's failures on Django's
`user_logged_in` signal, which SimpleJWT never sends (it does not call django.contrib.auth.login()).
LoginView therefore calls reset_failures() itself on success; the Django admin login sends the
signal normally, so it needs nothing.

And a third: the Django admin form submits credentials under the key "username" while the JWT
login uses "email" (USERNAME_FIELD). get_lockout_username() (AXES_USERNAME_CALLABLE) reads either,
so both surfaces count failures against the same account. Without it axes logs "Username is None"
for every admin failure and records nothing — admin brute force would be untracked.

Assumes AXES_HANDLER is the default database handler (AccessAttempt rows), which is what the
remaining-time calculation reads.
"""

import math

from axes.handlers.proxy import AxesProxyHandler
from axes.helpers import get_client_username, get_cool_off
from axes.models import AccessAttempt
from axes.utils import reset
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.response import Response

LOCKOUT_CODE = "account_locked"


def get_lockout_username(request, credentials):
    """
    AXES_USERNAME_CALLABLE. The account identifier for a login attempt, from whichever shape it
    arrives in: JWT login -> credentials {"email": ...}; Django admin form -> {"username": ...};
    no usable credentials -> the request body.
    """
    field = get_user_model().USERNAME_FIELD
    for source in (credentials, getattr(request, "data", None), request.POST):
        if source:
            value = source.get(field) or source.get("username")
            if isinstance(value, str) and value:
                return value
    return None


def _credentials(email):
    # Exactly the shape SimpleJWT hands to authenticate(): {USERNAME_FIELD: <raw value>}.
    return {get_user_model().USERNAME_FIELD: email}


def is_locked_out(request, email) -> bool:
    """True if axes would refuse an authentication attempt for this account right now."""
    return not AxesProxyHandler.is_allowed(request, _credentials(email))


def reset_failures(request, email) -> None:
    """Clear this account's failure count (called by LoginView after a successful login)."""
    reset(username=get_client_username(request, _credentials(email)))


def seconds_until_unlock(request, email):
    """
    Whole seconds (>= 1) until the cool-off ends, or None when there is no cool-off (permanent
    lock). The lock expires AXES_COOLOFF_TIME after the account's most recent recorded failure.
    """
    cool_off = get_cool_off(request)
    if cool_off is None:
        return None
    username = get_client_username(request, _credentials(email))
    last_failure = (
        AccessAttempt.objects.filter(username=username)
        .order_by("-attempt_time")
        .values_list("attempt_time", flat=True)
        .first()
    )
    if last_failure is None:
        return math.ceil(cool_off.total_seconds())
    remaining = (last_failure + cool_off - timezone.now()).total_seconds()
    return max(1, math.ceil(remaining))


def lockout_response(request, email) -> Response:
    """
    429 in the project's usual error shape ({"detail": ...}, which Login.jsx already renders),
    plus a machine-readable `code`, `retry_after` seconds, and a Retry-After header.
    """
    wait = seconds_until_unlock(request, email)
    if wait is None:
        detail = _("Too many failed login attempts. This account is locked.")
        body = {"detail": detail, "code": LOCKOUT_CODE}
        headers = {}
    else:
        minutes = math.ceil(wait / 60)
        detail = _(
            "Too many failed login attempts. Try again in about %(minutes)d min."
        ) % {"minutes": minutes}
        body = {"detail": detail, "code": LOCKOUT_CODE, "retry_after": wait}
        headers = {"Retry-After": str(wait)}
    return Response(body, status=status.HTTP_429_TOO_MANY_REQUESTS, headers=headers)
