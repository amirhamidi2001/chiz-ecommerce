"""
Elevated Sentry alerting for payment failures (payments/alerting.py).

sentry_sdk.capture_message is mocked, so these assert exactly what would be sent. The cache is
local-memory so the failure window can be advanced past its TTL without waiting ten minutes.
"""

import itertools
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from payments import alerting
from payments.alerting import (
    CUSTOMER_CANCELLED,
    RECONCILIATION,
    VERIFICATION_FAILED,
    PaymentFailure,
)
from payments.gateways.base import PaymentRequestResult, PaymentVerifyResult
from payments.models import PaymentGatewayConfig, PaymentTransaction
from payments.services import process_verification_result
from payments.tasks import reconcile_stuck_payment_transactions

from .test_tasks import make_stuck_transaction
from .test_views import make_order, make_user

LOCMEM = {  # every configured alias (default, sessions) in local memory
    alias: {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": f"payment-alerting-tests-{alias}",
    }
    for alias in settings.CACHES
}

# Deliberately unusual values, so finding one in a Sentry payload cannot be a coincidence.
CUSTOMER = dict(
    first_name="Zhaleh",
    last_name="Quasimodo",
    email="zhaleh.q@example.org",
    phone="09191234567",
    shipping_address="17 Qomi Alley",
    shipping_apartment="Unit 9Q",
    shipping_city="Tabriz",
    shipping_zip="5166612345",
)
CUSTOMER_STRINGS = [str(v) for v in CUSTOMER.values()]

_authorities = itertools.count(1)


@contextmanager
def clock_advanced(seconds):
    real_time = time.time
    with patch(
        "django.core.cache.backends.locmem.time.time",
        side_effect=lambda: real_time() + seconds,
    ):
        yield


def calls_at_level(mock_capture, level):
    return [c for c in mock_capture.call_args_list if c.kwargs.get("level") == level]


@override_settings(CACHES=LOCMEM)
class AlertingTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.user = make_user()
        patcher = patch("sentry_sdk.capture_message")
        self.capture = patcher.start()
        self.addCleanup(patcher.stop)

    def new_transaction(self, gateway="zarinpal", **order_fields):
        order = make_order(self.user, total=1_000_000, **{**CUSTOMER, **order_fields})
        return PaymentTransaction.objects.create(
            order=order,
            gateway=gateway,
            authority=f"AUTH{next(_authorities):030d}",
            amount=order.total,
            status=PaymentTransaction.Status.PENDING,
        )

    def fail(self, txn=None, failure=None, gateway="zarinpal"):
        """Fail one transaction the way the callback view does, running on_commit hooks."""
        txn = txn or self.new_transaction(gateway)
        failure = failure or PaymentFailure(VERIFICATION_FAILED, "not verified")
        with self.captureOnCommitCallbacks(execute=True):
            process_verification_result(
                txn.gateway, txn.authority, success=False, failure=failure
            )
        return txn

    def fail_n(self, n, gateway="zarinpal"):
        for _ in range(n):
            self.fail(gateway=gateway)


class SingleFailureTests(AlertingTestCase):
    def test_a_failure_captures_a_warning_with_non_pii_context(self):
        txn = self.fail(failure=PaymentFailure(VERIFICATION_FAILED, "not verified"))

        [warning] = calls_at_level(self.capture, "warning")
        order_number = txn.order.order_number
        self.assertEqual(
            warning.args,
            (f"Payment verification failed for order {order_number} via zarinpal",),
        )
        self.assertEqual(
            warning.kwargs["contexts"],
            {
                "payment": {
                    "gateway": "zarinpal",
                    "transaction_id": txn.pk,
                    "amount": txn.amount,
                    "order_number": order_number,
                    "reason": VERIFICATION_FAILED,
                    "gateway_unreachable": False,
                    "gateway_error": "not verified",
                }
            },
        )
        # One Sentry issue per gateway, not one per order number in the message.
        self.assertEqual(
            warning.kwargs["fingerprint"], ["payment-verification-failed", "zarinpal"]
        )
        self.assertEqual(calls_at_level(self.capture, "error"), [])

    def test_a_customer_cancelling_is_not_reported_or_counted(self):
        for _ in range(8):
            self.fail(failure=PaymentFailure(CUSTOMER_CANCELLED))
        self.capture.assert_not_called()
        self.assertIsNone(cache.get("payment_failures:zarinpal"))

    def test_the_gateway_error_text_is_truncated(self):
        self.fail(failure=PaymentFailure(VERIFICATION_FAILED, "x" * 5000))
        [warning] = calls_at_level(self.capture, "warning")
        self.assertEqual(
            len(warning.kwargs["contexts"]["payment"]["gateway_error"]), 200
        )

    def test_a_duplicate_callback_for_the_same_transaction_counts_once(self):
        txn = self.new_transaction()
        self.fail(txn)
        self.fail(
            txn
        )  # lost the race: the row is no longer PENDING, nothing is applied
        self.assertEqual(len(calls_at_level(self.capture, "warning")), 1)
        self.assertEqual(cache.get("payment_failures:zarinpal"), 1)

    def test_a_failure_that_rolls_back_is_not_reported(self):
        txn = self.new_transaction()
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            try:
                from django.db import transaction

                with transaction.atomic():
                    process_verification_result(
                        txn.gateway,
                        txn.authority,
                        success=False,
                        failure=PaymentFailure(VERIFICATION_FAILED),
                    )
                    raise RuntimeError("rolled back after the failure was applied")
            except RuntimeError:
                pass
        self.assertEqual(callbacks, [])
        self.capture.assert_not_called()


class ThresholdTests(AlertingTestCase):
    def test_failures_below_the_threshold_do_not_escalate(self):
        self.fail_n(4)
        self.assertEqual(len(calls_at_level(self.capture, "warning")), 4)
        self.assertEqual(calls_at_level(self.capture, "error"), [])

    def test_the_fifth_failure_escalates_exactly_once(self):
        self.fail_n(4)
        self.assertEqual(calls_at_level(self.capture, "error"), [])
        self.fail_n(1)  # the 5th

        [escalation] = calls_at_level(self.capture, "error")
        self.assertEqual(
            escalation.args,
            (
                "Payment gateway 'zarinpal' has had 5+ failures in 10 minutes: possible outage.",
            ),
        )
        self.assertEqual(
            escalation.kwargs["tags"],
            {"alert": "payment_gateway_outage", "gateway": "zarinpal"},
        )
        self.assertEqual(
            escalation.kwargs["contexts"],
            {
                "payment_gateway_outage": {
                    "gateway": "zarinpal",
                    "failures_in_window": 5,
                    "threshold": 5,
                    "window_minutes": 10,
                }
            },
        )

        self.fail_n(5)  # 6th to 10th, same window: no repeat of the alert
        self.assertEqual(len(calls_at_level(self.capture, "error")), 1)
        self.assertEqual(len(calls_at_level(self.capture, "warning")), 10)

    def test_gateways_are_counted_separately(self):
        self.fail_n(3, gateway="zarinpal")
        self.fail_n(3, gateway="zibal")
        self.assertEqual(calls_at_level(self.capture, "error"), [])

    def test_a_new_window_starts_after_the_ttl_expires(self):
        self.fail_n(4)
        with clock_advanced(alerting.FAILURE_WINDOW_SECONDS + 1):
            self.fail_n(1)
            self.assertEqual(cache.get("payment_failures:zarinpal"), 1)  # fresh window
            self.assertEqual(calls_at_level(self.capture, "error"), [])
            self.fail_n(3)  # 4 in the new window: still below
            self.assertEqual(calls_at_level(self.capture, "error"), [])
            self.fail_n(1)  # the 5th of the NEW window
        self.assertEqual(len(calls_at_level(self.capture, "error")), 1)

    def test_a_slow_trickle_never_adds_up_to_an_outage(self):
        """
        One decline every 9 minutes, all afternoon, is normal. A window that restarted its
        expiry on every failure would count them all and cry outage at the fifth.
        """
        for minutes in range(0, 7 * 9, 9):
            with clock_advanced(minutes * 60):
                self.fail_n(1)
        self.assertEqual(len(calls_at_level(self.capture, "warning")), 7)
        self.assertEqual(calls_at_level(self.capture, "error"), [])

    def test_concurrent_failures_escalate_exactly_once(self):
        with ThreadPoolExecutor(max_workers=10) as pool:
            counts = list(
                pool.map(
                    lambda _: alerting.check_payment_failure_rate("zarinpal"), range(40)
                )
            )
        self.assertEqual(
            sorted(counts), list(range(1, 41))
        )  # no two callers saw the same count
        self.assertEqual(len(calls_at_level(self.capture, "error")), 1)


class ReconciliationTests(AlertingTestCase):
    def run_reconciliation(self, verify_result):
        order = make_order(self.user, total=1_000_000, **CUSTOMER)
        make_stuck_transaction(
            order, age_minutes=45, authority=f"REC{next(_authorities):030d}"
        )
        with patch("payments.tasks.get_payment_gateway") as get_gateway:
            get_gateway.return_value.verify_payment.return_value = verify_result
            with self.captureOnCommitCallbacks(execute=True):
                reconcile_stuck_payment_transactions()
        return order

    def test_an_unreachable_gateway_is_reported_and_counted(self):
        order = self.run_reconciliation(
            PaymentVerifyResult(
                success=False, error_message="Connection timed out", raw_response=None
            )
        )
        [warning] = calls_at_level(self.capture, "warning")
        payment = warning.kwargs["contexts"]["payment"]
        self.assertEqual(payment["order_number"], order.order_number)
        self.assertEqual(payment["reason"], RECONCILIATION)
        self.assertTrue(payment["gateway_unreachable"])
        self.assertEqual(cache.get("payment_failures:zarinpal"), 1)

    def test_an_abandoned_checkout_is_not_an_incident(self):
        """The gateway answered 'not paid': this is every abandoned cart, not an outage."""
        self.run_reconciliation(
            PaymentVerifyResult(
                success=False, error_message="not paid", raw_response={"data": {}}
            )
        )
        self.capture.assert_not_called()
        self.assertIsNone(cache.get("payment_failures:zarinpal"))

    def test_a_recovered_payment_is_not_a_failure(self):
        self.run_reconciliation(
            PaymentVerifyResult(
                success=True, ref_id="1", raw_response={"data": {"code": 100}}
            )
        )
        self.capture.assert_not_called()


class CallbackViewTests(AlertingTestCase, APITestCase):
    def callback(self, verify_result, cancelled=False):
        txn = self.new_transaction()
        with patch("payments.views.get_payment_gateway") as get_gateway:
            gateway = get_gateway.return_value
            gateway.extract_callback_params.return_value = {
                "authority": txn.authority,
                "is_customer_cancelled": cancelled,
            }
            gateway.verify_payment.return_value = verify_result
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.get(
                    f"/api/payments/callback/zarinpal/?Authority={txn.authority}"
                )
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        return txn

    def test_failed_verification_in_the_callback_is_reported(self):
        txn = self.callback(
            PaymentVerifyResult(
                success=False, error_message="timeout", raw_response=None
            )
        )
        [warning] = calls_at_level(self.capture, "warning")
        self.assertEqual(
            warning.kwargs["contexts"]["payment"]["transaction_id"], txn.pk
        )
        self.assertTrue(warning.kwargs["contexts"]["payment"]["gateway_unreachable"])

    def test_customer_cancelling_at_the_gateway_is_not_reported(self):
        self.callback(PaymentVerifyResult(success=True), cancelled=True)
        self.capture.assert_not_called()

    def test_a_successful_payment_is_not_reported(self):
        self.callback(PaymentVerifyResult(success=True, ref_id="1", raw_response={}))
        self.capture.assert_not_called()


class NoPersonalDataTests(AlertingTestCase):
    def assert_no_customer_data(self):
        self.assertGreater(len(self.capture.call_args_list), 0)
        everything = json.dumps(
            [(c.args, c.kwargs) for c in self.capture.call_args_list], default=str
        )
        for value in CUSTOMER_STRINGS:
            self.assertNotIn(value, everything)

    def test_the_warning_carries_no_customer_data(self):
        self.fail()
        self.assertEqual(len(calls_at_level(self.capture, "warning")), 1)
        self.assert_no_customer_data()

    def test_the_escalated_alert_carries_no_customer_data(self):
        self.fail_n(5)
        self.assertEqual(len(calls_at_level(self.capture, "error")), 1)
        self.assert_no_customer_data()

    def test_the_reconciliation_report_carries_no_customer_data(self):
        order = make_order(self.user, total=1_000_000, **CUSTOMER)
        make_stuck_transaction(order, age_minutes=45)
        with patch("payments.tasks.get_payment_gateway") as get_gateway:
            get_gateway.return_value.verify_payment.return_value = PaymentVerifyResult(
                success=False, error_message="down", raw_response=None
            )
            with self.captureOnCommitCallbacks(execute=True):
                reconcile_stuck_payment_transactions()
        self.assert_no_customer_data()


class AlertingNeverBreaksPaymentsTests(AlertingTestCase):
    def test_a_sentry_error_does_not_stop_the_failure_being_recorded(self):
        self.capture.side_effect = RuntimeError("sentry is misbehaving")
        txn = self.fail()
        txn.refresh_from_db()
        self.assertEqual(txn.status, PaymentTransaction.Status.FAILED)

    def test_a_cache_outage_does_not_stop_the_failure_being_recorded(self):
        with patch("payments.alerting.cache.add", side_effect=ConnectionError):
            txn = self.fail()
        txn.refresh_from_db()
        self.assertEqual(txn.status, PaymentTransaction.Status.FAILED)

    def test_the_admins_manual_mark_failed_is_not_alerted_on(self):
        from payments.services import finalize_transaction_failure

        txn = self.new_transaction()
        with self.captureOnCommitCallbacks(execute=True):
            finalize_transaction_failure(txn)  # no `failure` given
        self.capture.assert_not_called()


class FallbackDistinctionTests(APITestCase):
    URL = "/api/payments/initiate/"

    def setUp(self):
        self.user = make_user()
        self.order = make_order(self.user, **CUSTOMER)
        self.client.force_authenticate(user=self.user)
        PaymentGatewayConfig.objects.create(
            active_gateway=PaymentTransaction.Gateway.ZARINPAL,
            fallback_order=["zibal"],
        )

    @staticmethod
    def gateway(result):
        gw = type("G", (), {})()
        gw.request_payment = lambda **kw: result
        return gw

    def initiate(self, **results):
        gateways = {name: self.gateway(r) for name, r in results.items()}
        with patch("payments.views.get_payment_gateway", side_effect=gateways.get):
            return self.client.post(
                self.URL, {"order_id": self.order.id}, format="json"
            )

    def test_primary_down_but_fallback_works_is_only_informational(self):
        with patch("sentry_sdk.capture_message") as capture, patch(
            "sentry_sdk.set_tag"
        ) as set_tag:
            response = self.initiate(
                zarinpal=PaymentRequestResult(success=False, error_message="down"),
                zibal=PaymentRequestResult(
                    success=True,
                    authority="ZB1",
                    redirect_url="https://zibal.example/1",
                ),
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        [info] = capture.call_args_list
        self.assertEqual(info.kwargs["level"], "info")
        self.assertEqual(
            info.kwargs["contexts"]["payment_initiation"],
            {
                "order_number": self.order.order_number,
                "amount": self.order.total,
                "failed_gateways": ["zarinpal"],
                "succeeded_with": "zibal",
            },
        )
        self.assertEqual(
            info.kwargs["tags"],
            {"payment_alert": "fallback_used", "gateway": "zarinpal"},
        )
        # Not flagged as the urgent case (the request-id middleware also calls set_tag).
        self.assertNotIn("payment_alert", [c.args[0] for c in set_tag.call_args_list])
        self.assertNotIn(self.order.first_name, json.dumps(info.kwargs, default=str))

    def test_every_gateway_down_is_tagged_as_the_urgent_case_without_a_second_event(
        self,
    ):
        with patch("sentry_sdk.capture_message") as capture, patch(
            "sentry_sdk.set_tag"
        ) as set_tag, patch("sentry_sdk.set_context") as set_context:
            response = self.initiate(
                zarinpal=PaymentRequestResult(success=False, error_message="down"),
                zibal=PaymentRequestResult(success=False, error_message="down too"),
            )
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        # The existing logger.error is the event (LoggingIntegration); a capture_message here
        # would report the same failure twice.
        capture.assert_not_called()
        set_tag.assert_any_call("payment_alert", "all_gateways_failed")
        name, context = set_context.call_args.args
        self.assertEqual(name, "payment_initiation")
        self.assertEqual(context["attempted"], ["zarinpal", "zibal"])
        self.assertNotIn(self.order.first_name, json.dumps(context, default=str))

    def test_primary_working_sends_nothing(self):
        with patch("sentry_sdk.capture_message") as capture:
            self.initiate(
                zarinpal=PaymentRequestResult(
                    success=True, authority="ZP1", redirect_url="https://zp.example/1"
                )
            )
        capture.assert_not_called()
