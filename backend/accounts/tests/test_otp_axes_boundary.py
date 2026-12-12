"""
Cross-epic boundary: OTP verification (Epic 2) vs django-axes lockout
(Epic 23, Task 23.1.1.2).

Epic 23 made a DELIBERATE scoping decision, recorded in the AXES_* block of
core/settings/base.py and in docs/adr/0006-account-lockout.md: axes protects
the email/password LoginView (and Django admin) only. OTPVerifyView never calls
authenticate() and is protected by its own, purpose-built limits —
OTP_MAX_VERIFICATION_ATTEMPTS per code plus PhoneOTPRequestThrottle — so wiring
axes into it would duplicate those limits and let two lockout systems fight.

A scoping decision held only by "nobody added the decorator" is fragile. These
tests make it permanent and checkable:

  * OTP verification failures create no axes records and never reach axes at
    all (checked directly, by spying on axes' handler);
  * so they can't lock a phone number, nor the same person's password login,
    nor be used by a third party to lock a victim's account by naming it;
  * and the reverse: a locked-out password login does not stop OTP login;
  * a control proves axes IS live in this environment, so "no records" can't
    pass just because axes happens to be switched off.
"""

import re
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from axes.handlers.proxy import AxesProxyHandler
from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import OTPCode
from accounts.throttles import AuthSensitiveRateThrottle

User = get_user_model()

OTP_REQUEST_URL = "/api/auth/otp/request/"
OTP_VERIFY_URL = "/api/auth/otp/verify/"
LOGIN_URL = "/api/auth/login/"

EMAIL = "both@example.com"
PASSWORD = "SecurePass123!"
PHONE = "09128880001"
OTP_PROVIDER = "accounts.services.otp.get_sms_provider"


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture(autouse=True)
def no_login_ip_throttle():
    """
    AuthSensitiveRateThrottle (10/min per IP) would 429 the repeated logins
    below before axes is reached. It is the OTHER protection layer and has its
    own tests; a throttle 429 has no `code`, an axes lockout 429 has
    code == "account_locked".
    """
    with patch.object(AuthSensitiveRateThrottle, "rate", "1000/min", create=True):
        yield


@pytest.fixture
def account(db):
    """One person who can log in either way: email+password AND phone OTP."""
    return User.objects.create_user(
        email=EMAIL, password=PASSWORD, phone_number=PHONE, is_verified=True
    )


def issue_code(phone=PHONE):
    """Request a real OTP over HTTP and return the code it sent."""
    provider = MagicMock()
    provider.send.return_value = True
    with patch(OTP_PROVIDER, return_value=provider):
        res = APIClient().post(OTP_REQUEST_URL, {"phone_number": phone}, format="json")
    assert res.status_code == status.HTTP_200_OK, res.data
    message = provider.send.call_args.args[1]
    (code,) = re.findall(r"(?<!\d)\d{6}(?!\d)", message)
    return code


def wrong(code):
    return "000000" if code != "000000" else "111111"


def verify(client, code, phone=PHONE, **extra):
    return client.post(
        OTP_VERIFY_URL, {"phone_number": phone, "code": code, **extra}, format="json"
    )


def password_login(client, password, email=EMAIL):
    return client.post(LOGIN_URL, {"email": email, "password": password}, format="json")


def axes_rows():
    return (
        AccessAttempt.objects.count(),
        AccessFailureLog.objects.count(),
        AccessLog.objects.count(),
    )


def free_the_resend_cooldown():
    """Pretend a minute has passed so a fresh code can be requested."""
    OTPCode.objects.update(created_at=timezone.now() - timedelta(seconds=61))


def lock_out_password_login(client):
    for _ in range(django_settings.AXES_FAILURE_LIMIT):
        last = password_login(client, "WrongPassword!")
    return last


class TestOTPVerificationIsOutsideAxes:
    def test_otp_flow_never_reaches_axes_at_all(self, account):
        """
        The strongest form of the check: spy on axes' own entry points while
        running request -> wrong guesses -> exhaustion -> new code -> success.
        """
        with patch.object(AxesProxyHandler, "is_allowed") as is_allowed, patch.object(
            AxesProxyHandler, "user_login_failed"
        ) as login_failed, patch.object(
            AxesProxyHandler, "user_logged_in"
        ) as logged_in:
            client = APIClient()
            code = issue_code()
            for _ in range(8):
                assert verify(client, wrong(code)).status_code == 400
            free_the_resend_cooldown()
            fresh = issue_code()
            assert verify(client, fresh).status_code == status.HTTP_200_OK

        is_allowed.assert_not_called()
        login_failed.assert_not_called()
        logged_in.assert_not_called()

    def test_failed_guesses_leave_no_axes_records_and_never_lock_anything(
        self, account
    ):
        code = issue_code()
        client = APIClient()

        results = [verify(client, wrong(code)) for _ in range(12)]

        # Exactly the OTP-specific limit speaks: 5 wrong guesses, then the
        # code is dead. No lockout-style 429/403 appears from anywhere.
        messages = [str(r.data["code"]).lower() for r in results]
        assert {r.status_code for r in results} == {status.HTTP_400_BAD_REQUEST}
        assert sum("incorrect code" in m for m in messages) == (
            django_settings.OTP_MAX_VERIFICATION_ATTEMPTS
        )
        assert sum("too many incorrect attempts" in m for m in messages) == (
            12 - django_settings.OTP_MAX_VERIFICATION_ATTEMPTS
        )
        assert axes_rows() == (0, 0, 0)

    def test_the_phone_number_is_not_locked_after_failures(self, account):
        code = issue_code()
        client = APIClient()
        for _ in range(12):
            verify(client, wrong(code))
        assert axes_rows() == (0, 0, 0)

        free_the_resend_cooldown()
        fresh = issue_code()
        res = verify(client, fresh)

        assert res.status_code == status.HTTP_200_OK
        assert res.data["is_new_user"] is False
        assert "access" in res.data and "refresh" in res.data

    def test_otp_failures_do_not_lock_the_same_persons_password_login(self, account):
        code = issue_code()
        client = APIClient()
        for _ in range(12):
            verify(client, wrong(code))

        res = password_login(client, PASSWORD)

        assert res.status_code == status.HTTP_200_OK
        assert "access" in res.data

    def test_naming_a_victims_email_in_otp_verify_cannot_lock_their_login(
        self, account
    ):
        """
        axes keys lockout on the account identifier from the request. A third
        party spraying OTP verifications that carry the victim's email must not
        be able to turn that into a password-login lockout.
        """
        code = issue_code()
        attacker = APIClient()

        for _ in range(12):
            verify(attacker, wrong(code), email=EMAIL, username=EMAIL)

        assert axes_rows() == (0, 0, 0)
        assert password_login(APIClient(), PASSWORD).status_code == 200

    def test_a_password_lockout_does_not_block_otp_login(self, account):
        locked = lock_out_password_login(APIClient())
        assert locked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert locked.data["code"] == "account_locked"
        assert password_login(APIClient(), PASSWORD).status_code == 429  # still locked

        res = verify(APIClient(), issue_code())

        assert res.status_code == status.HTTP_200_OK
        assert res.data["is_new_user"] is False


class TestControlAxesIsLiveHere:
    """If axes were quietly off, the 'no records' assertions above would pass
    for the wrong reason. This proves the same environment does record and
    lock — for the one flow axes IS meant to protect."""

    def test_failed_password_logins_are_recorded_and_lock_the_account(self, account):
        locked = lock_out_password_login(APIClient())

        assert AccessAttempt.objects.count() >= 1
        assert locked.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert locked.data["code"] == "account_locked"
