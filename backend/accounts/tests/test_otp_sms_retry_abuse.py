"""
OTP abuse tests for the seams between Epic 2 (OTP) and Epic 16 (notifications:
the relocated SMS provider module and the SMS retry mechanism).

Epic 2's own suites (test_otp_service.py, test_otp_integration.py,
test_throttles.py) prove the OTP rules in isolation. Epic 16 then (a) moved the
SMS provider package from `accounts.sms` to `notifications.sms`, and (b) added
`retry_sms_notification`, a Celery task that re-sends SMS that failed cleanly.
Neither existed when the OTP suite was written. This file pins:

  1. The relocation really finished: no `accounts.sms` shim, and the OTP flow
     runs through the real `notifications.sms` provider.
  2. What the OTP flow does when delivery FAILS: nothing is retried or queued.
     (Epic 16 deliberately sends OTP outside notify() and lists OTP_CODE in
     NO_SMS_RETRY_EVENTS: a retry minutes later would deliver a dead code.)
  3. Defence in depth: even if an OTP-shaped message DID reach the retry task,
     it has zero effect on OTPCode — it can't extend a code's lifetime, reset
     its attempt count, or revive a spent code.
  4. A failing provider never lets an attacker cause more SMS sends than the
     per-phone request throttle allows for successful ones — including when
     the same number is written in different but equivalent ways.
"""

import importlib.util
import logging
import re
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import OTPCode
from notifications.models import NotificationLog
from notifications.tasks import retry_sms_notification

User = get_user_model()

OTP_REQUEST_URL = "/api/auth/otp/request/"
OTP_VERIFY_URL = "/api/auth/otp/verify/"

PHONE = "09127770001"
OTP_PROVIDER = "accounts.services.otp.get_sms_provider"  # imported by name there
NOTIFY_PROVIDER = "notifications.sms.get_sms_provider"  # lazy import in task/notify
RETRY_QUEUE = "notifications.tasks.retry_sms_notification.apply_async"


@pytest.fixture(autouse=True)
def clean_cache():
    """Throttle state lives in the cache; never let it leak between tests."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def retry_queue():
    """Spy on the broker call notify() would use to queue an SMS retry."""
    with patch(RETRY_QUEUE) as queue:
        yield queue


def otp_provider(behaviour="ok"):
    """
    Patch the provider the OTP service sends through. behaviour:
      "ok"     send() -> True       "false"  send() -> False (clean failure)
      "raises" send() raises        (the context manager yields the mock)
    """
    provider = MagicMock()
    if behaviour == "ok":
        provider.send.return_value = True
    elif behaviour == "false":
        provider.send.return_value = False
    elif behaviour == "raises":
        provider.send.side_effect = RuntimeError("gateway down")
    else:
        raise AssertionError(behaviour)
    return patch(OTP_PROVIDER, return_value=provider), provider


def standalone_code(text):
    """The one standalone 6-digit run in `text` (not part of a longer number)."""
    (code,) = re.findall(r"(?<!\d)\d{6}(?!\d)", text)
    return code


def code_sent(provider):
    """The 6-digit code from the message the OTP service handed the provider."""
    message = provider.send.call_args.args[1]
    return standalone_code(message), message


def wrong_code(code):
    return "000000" if code != "000000" else "111111"


def request_otp(client, phone=PHONE):
    return client.post(OTP_REQUEST_URL, {"phone_number": phone}, format="json")


def verify(client, code, phone=PHONE, **extra):
    return client.post(
        OTP_VERIFY_URL, {"phone_number": phone, "code": code, **extra}, format="json"
    )


def run_retry_task(body, *, event="otp_code", user_id=None, recipient=PHONE):
    """Run retry_sms_notification eagerly (including its own retries)."""
    return retry_sms_notification.apply(
        kwargs={
            "recipient": recipient,
            "body": body,
            "event": event,
            "user_id": user_id,
        }
    )


def otp_rows():
    return list(OTPCode.objects.order_by("pk").values())


# ─── 1. The relocation really finished ──────────────────────────────────────


@pytest.mark.django_db
class TestSMSRelocationIsComplete:
    def test_the_old_accounts_sms_module_is_gone_and_not_shimmed(self):
        # A leftover accounts/sms re-export would let a stale test import
        # keep passing while testing a wrapper rather than the real module.
        assert importlib.util.find_spec("accounts.sms") is None

    def test_the_otp_service_uses_the_real_notifications_sms_factory(self):
        import accounts.services.otp as otp_module
        import notifications.sms.base as base

        assert otp_module.get_sms_provider is base.get_sms_provider

    def test_configured_provider_lives_under_notifications_sms(self, settings):
        from notifications.sms.base import SMSProvider, get_sms_provider

        assert settings.SMS_PROVIDER_CLASS.startswith("notifications.sms.")
        assert isinstance(get_sms_provider(), SMSProvider)

    def test_full_otp_login_through_the_real_unpatched_provider(self, caplog):
        """
        No mocks and no generate_otp() shortcut: request over HTTP, read the
        code from what the real (relocated) console provider logged, verify
        over HTTP. Proves the whole post-move path, logger name included.
        """
        caplog.set_level(logging.INFO, logger="notifications.sms")
        client = APIClient()

        assert request_otp(client).status_code == status.HTTP_200_OK

        records = [r for r in caplog.records if r.name == "notifications.sms"]
        assert len(records) == 1
        code = standalone_code(records[0].getMessage())
        res = verify(client, code)
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data["is_new_user"] is True


# ─── 2. A failed OTP delivery is never retried ──────────────────────────────


@pytest.mark.django_db
class TestFailedOTPDeliveryIsNeverRetried:
    @pytest.mark.parametrize("behaviour", ["false", "raises"])
    def test_failure_queues_nothing_and_logs_no_notification(
        self, behaviour, retry_queue
    ):
        patcher, provider = otp_provider(behaviour)
        with patcher:
            res = request_otp(APIClient())

        # Still the generic success body (no reachability oracle) ...
        assert res.status_code == status.HTTP_200_OK
        assert res.data == {"detail": "Verification code sent."}
        # ... one send attempt, never retried or queued ...
        assert provider.send.call_count == 1
        retry_queue.assert_not_called()
        assert NotificationLog.objects.count() == 0
        # ... and the code row is intact and untouched by the failure.
        (row,) = OTPCode.objects.all()
        assert (row.attempts, row.is_used) == (0, False)

    def test_failure_response_is_indistinguishable_from_success(self, retry_queue):
        ok_patcher, _ = otp_provider("ok")
        with ok_patcher:
            ok = request_otp(APIClient(), "09127770002")
        failing_patcher, _ = otp_provider("false")
        with failing_patcher:
            failed = request_otp(APIClient(), "09127770003")

        assert (ok.status_code, ok.data) == (failed.status_code, failed.data)

    def test_the_failed_code_is_still_a_normal_code_with_its_own_ttl(self):
        patcher, provider = otp_provider("false")
        with patcher:
            request_otp(APIClient())
        code, _ = code_sent(provider)

        # The user never got the SMS, but a code that reaches them by some
        # other route behaves exactly like any other code.
        assert verify(APIClient(), code).status_code == status.HTTP_201_CREATED


# ─── 3. Even a retried OTP-shaped message cannot affect verification ────────


@pytest.mark.django_db
class TestRetryTaskNeverTouchesOTPVerification:
    def issue_code(self):
        patcher, provider = otp_provider("ok")
        with patcher:
            request_otp(APIClient())
        return code_sent(provider)

    def deliver_via_retry(self, message, *, delivered=True):
        """Run the retry task with the OTP message; returns the send mock."""
        provider = MagicMock()
        provider.send.return_value = delivered
        with patch(NOTIFY_PROVIDER, return_value=provider):
            run_retry_task(message)
        return provider

    def test_task_changes_no_otp_field_and_never_queries_the_otp_table(self):
        code, message = self.issue_code()
        before = otp_rows()

        with CaptureQueriesContext(connection) as queries:
            provider = self.deliver_via_retry(message)

        provider.send.assert_called_once_with(PHONE, message)
        assert otp_rows() == before  # every column, incl. expires_at & attempts
        assert not any("accounts_otpcode" in q["sql"] for q in queries.captured_queries)

    def test_a_failing_retry_run_to_exhaustion_also_leaves_otp_untouched(self):
        code, message = self.issue_code()
        before = otp_rows()

        provider = self.deliver_via_retry(message, delivered=False)

        assert provider.send.call_count == 4  # 1 run + max_retries (3), then stops
        assert (
            NotificationLog.objects.filter(status=NotificationLog.Status.FAILED).count()
            == 1
        )
        assert otp_rows() == before

    def test_retry_does_not_extend_the_lifetime_of_an_expired_code(self):
        """
        The scenario that matters: delivery fails, the code's TTL runs out,
        and only THEN does a retry finally deliver the message.
        """
        patcher, provider = otp_provider("false")  # first send fails
        with patcher:
            request_otp(APIClient())
        code, message = code_sent(provider)

        past = timezone.now() - timedelta(seconds=1)
        OTPCode.objects.update(
            expires_at=past, created_at=past - timedelta(seconds=120)
        )
        expired_state = otp_rows()

        late = self.deliver_via_retry(message)  # the late delivery succeeds
        late.send.assert_called_once()

        assert otp_rows() == expired_state  # delivery revived nothing
        res = verify(APIClient(), code)  # the correct, now-delivered code
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "expired" in str(res.data["code"]).lower()
        assert not User.objects.filter(phone_number=PHONE).exists()
        (row,) = OTPCode.objects.all()
        assert (row.is_used, row.attempts) == (False, 0)

    def test_after_an_expired_late_delivery_a_fresh_code_works_normally(self):
        patcher, provider = otp_provider("false")
        with patcher:
            request_otp(APIClient())
        _, stale_message = code_sent(provider)
        past = timezone.now() - timedelta(seconds=1)
        OTPCode.objects.update(
            expires_at=past, created_at=past - timedelta(seconds=120)
        )
        self.deliver_via_retry(stale_message)

        fresh_patcher, fresh_provider = otp_provider("ok")
        with fresh_patcher:
            assert request_otp(APIClient()).status_code == status.HTTP_200_OK
        fresh_code, _ = code_sent(fresh_provider)

        assert verify(APIClient(), fresh_code).status_code == status.HTTP_201_CREATED

    def test_redelivery_does_not_reset_a_code_that_hit_its_attempt_limit(
        self, settings
    ):
        code, message = self.issue_code()
        bad = wrong_code(code)
        client = APIClient()
        for _ in range(settings.OTP_MAX_VERIFICATION_ATTEMPTS):
            assert verify(client, bad).status_code == status.HTTP_400_BAD_REQUEST
        assert OTPCode.objects.get().attempts == settings.OTP_MAX_VERIFICATION_ATTEMPTS

        self.deliver_via_retry(message)  # "re-delivers" the real code

        res = verify(client, code)  # the CORRECT code, after redelivery
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "too many incorrect attempts" in str(res.data["code"]).lower()
        assert not User.objects.filter(phone_number=PHONE).exists()
        assert OTPCode.objects.get().is_used is False

    def test_redelivery_does_not_refund_attempts_already_spent(self):
        code, message = self.issue_code()
        client = APIClient()
        verify(client, wrong_code(code))
        verify(client, wrong_code(code))
        assert OTPCode.objects.get().attempts == 2

        self.deliver_via_retry(message)

        assert OTPCode.objects.get().attempts == 2  # not reset, not bumped

    def test_redelivery_does_not_revive_a_code_that_was_already_used(self):
        code, message = self.issue_code()
        assert verify(APIClient(), code).status_code == status.HTTP_201_CREATED
        used_state = otp_rows()

        self.deliver_via_retry(message)

        assert otp_rows() == used_state
        replay = verify(APIClient(), code)  # one-time means one-time
        assert replay.status_code == status.HTTP_400_BAD_REQUEST

    def test_verifying_never_sends_an_sms_or_queues_a_retry(self, retry_queue):
        code, _ = self.issue_code()
        provider = MagicMock()
        with patch(OTP_PROVIDER, return_value=provider), patch(
            NOTIFY_PROVIDER, return_value=provider
        ):
            verify(APIClient(), wrong_code(code))
            verify(APIClient(), code)

        provider.send.assert_not_called()
        retry_queue.assert_not_called()


# ─── 4. A failing provider can't buy extra SMS sends ────────────────────────


@pytest.mark.django_db
class TestFailingDeliveryCannotExceedTheRequestThrottle:
    """
    PhoneOTPRequestThrottle allows 3 requests per phone per 10 minutes. These
    tests switch the service-level resend cooldown OFF so the throttle is the
    only thing between an attacker and the provider, then count the messages
    the provider is actually asked to send.
    """

    ALLOWED = 3

    @pytest.fixture(autouse=True)
    def only_the_throttle(self, settings):
        settings.OTP_RESEND_COOLDOWN_SECONDS = 0

    def flood(self, phones, behaviour):
        patcher, provider = otp_provider(behaviour)
        client = APIClient()
        with patcher:
            statuses = [request_otp(client, p).status_code for p in phones]
        return statuses, provider

    @pytest.mark.parametrize("behaviour", ["ok", "false", "raises"])
    def test_provider_failure_does_not_change_how_many_sends_are_allowed(
        self, behaviour, retry_queue
    ):
        statuses, provider = self.flood([PHONE] * 15, behaviour)

        assert statuses == [200] * self.ALLOWED + [429] * (15 - self.ALLOWED)
        assert provider.send.call_count == self.ALLOWED
        retry_queue.assert_not_called()  # no side channel for extra sends
        assert NotificationLog.objects.count() == 0

    def test_a_failing_provider_gets_exactly_the_same_budget_as_a_working_one(self):
        ok_statuses, ok_provider = self.flood([PHONE] * 10, "ok")
        cache.clear()
        OTPCode.objects.all().delete()
        bad_statuses, bad_provider = self.flood([PHONE] * 10, "false")

        assert bad_statuses == ok_statuses
        assert bad_provider.send.call_count == ok_provider.send.call_count

    def test_other_numbers_are_unaffected_by_one_numbers_throttle(self):
        patcher, provider = otp_provider("false")
        client = APIClient()
        with patcher:
            for _ in range(5):
                request_otp(client, PHONE)
            other = request_otp(client, "09127770009")

        assert other.status_code == status.HTTP_200_OK

    # Every one of these is accepted by OTPRequestSerializer and normalizes to
    # the SAME number, 09127770001.
    EQUIVALENT_SPELLINGS = [
        "09127770001",
        "+989127770001",
        "00989127770001",
        "9127770001",
        " 09127770001",
        "09127770001 ",
        "09127770001\n",
        9127770001,  # a JSON number: DRF's CharField coerces it to a string
    ]

    @pytest.mark.parametrize("behaviour", ["ok", "false"])
    def test_rewriting_the_number_does_not_buy_a_fresh_throttle_allowance(
        self, behaviour, retry_queue
    ):
        statuses, provider = self.flood(self.EQUIVALENT_SPELLINGS * 2, behaviour)

        assert provider.send.call_count == self.ALLOWED, statuses
        assert statuses.count(200) == self.ALLOWED
        sent_to = {call.args[0] for call in provider.send.call_args_list}
        assert sent_to == {PHONE}  # all of it really did target one victim
        retry_queue.assert_not_called()

    def test_padding_the_number_with_whitespace_is_not_an_unlimited_allowance(self):
        padded = [" " * n + PHONE for n in range(30)]

        statuses, provider = self.flood(padded, "false")

        assert provider.send.call_count == self.ALLOWED
        assert statuses.count(200) == self.ALLOWED

    def test_default_cooldown_still_applies_on_top_of_the_throttle(self, settings):
        settings.OTP_RESEND_COOLDOWN_SECONDS = 60
        patcher, provider = otp_provider("false")
        client = APIClient()
        with patcher:
            first = request_otp(client)
            second = request_otp(client)

        # A failed delivery still created a live code, so an immediate
        # re-request is refused by the cooldown rather than sending again.
        assert first.status_code == status.HTTP_200_OK
        assert second.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert provider.send.call_count == 1


# ─── bounded retries ────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestRetryTaskItselfIsBounded:
    def test_a_persistently_failing_provider_gets_a_bounded_number_of_sends(self):
        provider = MagicMock()
        provider.send.return_value = False
        with patch(NOTIFY_PROVIDER, return_value=provider):
            run_retry_task("order update", event="order_status_changed")

        # 1 run + max_retries (3). Not 5, not unbounded.
        assert provider.send.call_count == 1 + retry_sms_notification.max_retries
