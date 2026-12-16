"""
payments/alerting.py
────────────────────
Elevated Sentry alerting for payment-gateway failures, above the general error logging.

Two levels:

* every failure worth a human's attention is sent to Sentry as a WARNING event with
  non-PII context (see report_payment_failure). One of these pages nobody.
* a CLUSTER of them for one gateway inside a short window is sent once as an ERROR event
  tagged ``alert=payment_gateway_outage`` (see check_payment_failure_rate). Sentry sends
  nothing to a phone by itself: an alert rule on that tag decides who is told and how
  (docs/runbooks/payment-alerting.md).

Nothing here may break payment handling. Alerting runs after the failure has been committed
and swallows its own errors (Redis down, Sentry misbehaving).

PRIVACY: only gateway, transaction id, amount, order number and the gateway's own error text
leave the system. Never customer names, addresses, phone numbers or emails (Task 26.1.1.1).
"""

import logging
from dataclasses import dataclass

import sentry_sdk
from django.core.cache import cache

logger = logging.getLogger(__name__)

FAILURE_THRESHOLD = 5
FAILURE_WINDOW_SECONDS = 600  # 10 minutes

# Why a transaction ended FAILED. Only some reasons indicate a problem worth reporting.
CUSTOMER_CANCELLED = "customer_cancelled"  # customer backed out at the gateway: normal
VERIFICATION_FAILED = "verification_failed"  # customer came back, verify call said no
RECONCILIATION = "reconciliation"  # stuck PENDING, re-verified by the periodic task

_MAX_ERROR_CHARS = 200


@dataclass(frozen=True)
class PaymentFailure:
    reason: str
    error_message: str = ""
    # True when verify_payment() never got an answer from the gateway (timeout, HTTP error,
    # unparseable body: every gateway signals this with raw_response=None) as opposed to the
    # gateway answering "not paid".
    gateway_unreachable: bool = False


def is_worth_reporting(failure: PaymentFailure) -> bool:
    if failure.reason == CUSTOMER_CANCELLED:
        return (
            False  # a customer changing their mind is background noise, never a signal
        )
    if failure.reason == RECONCILIATION:
        # Reconciliation fails every abandoned checkout ("gateway says not paid"), dozens a
        # day on a healthy shop. Only a gateway that could not be reached is an incident.
        return failure.gateway_unreachable
    return True


def report_payment_failure(*, gateway, transaction_id, amount, order_number, failure):
    """Warning event for one failure, then feed the per-gateway outage counter."""
    if not is_worth_reporting(failure):
        return
    try:
        sentry_sdk.capture_message(
            f"Payment verification failed for order {order_number} via {gateway}",
            level="warning",
            tags={"payment_alert": "verification_failed", "gateway": gateway},
            contexts={
                "payment": {
                    "gateway": gateway,
                    "transaction_id": transaction_id,
                    "amount": amount,
                    "order_number": order_number,
                    "reason": failure.reason,
                    "gateway_unreachable": failure.gateway_unreachable,
                    "gateway_error": failure.error_message[:_MAX_ERROR_CHARS],
                }
            },
            # One Sentry issue per gateway, not one per order number in the message.
            fingerprint=["payment-verification-failed", gateway],
        )
        check_payment_failure_rate(gateway)
    except Exception:  # noqa: BLE001 - alerting must never break payment handling
        logger.exception("Payment failure alerting failed for gateway %r", gateway)


def check_payment_failure_rate(gateway: str) -> int:
    """
    Count failures for `gateway` in a fixed 10-minute window that starts at its first failure,
    and send ONE error-level event when the count reaches FAILURE_THRESHOLD. Returns the count.

    The count is incremented atomically (add + incr), so of any number of concurrent failures
    exactly one sees the threshold value, and the alert fires once per window, not once per
    failure. A read-then-set sequence would let two workers both read 4 and both write 5.
    The window is fixed rather than sliding on purpose: resetting the expiry on every failure
    would make a slow trickle (one decline every 9 minutes) add up to an "outage", and would
    keep an ongoing outage's window open forever. An outage lasting more than 10 minutes
    therefore re-alerts at most once per window, which works as a reminder.
    """
    key = f"payment_failures:{gateway}"
    cache.add(key, 0, FAILURE_WINDOW_SECONDS)  # no-op while the window is open
    try:
        count = cache.incr(key)
    except ValueError:  # the window expired between add() and incr()
        cache.set(key, 1, FAILURE_WINDOW_SECONDS)
        count = 1

    if (
        count == FAILURE_THRESHOLD
    ):  # equality: fire once on crossing, not on every failure after
        window_minutes = FAILURE_WINDOW_SECONDS // 60
        sentry_sdk.capture_message(
            f"Payment gateway '{gateway}' has had {FAILURE_THRESHOLD}+ failures in "
            f"{window_minutes} minutes: possible outage.",
            level="error",
            tags={"alert": "payment_gateway_outage", "gateway": gateway},
            contexts={
                "payment_gateway_outage": {
                    "gateway": gateway,
                    "failures_in_window": count,
                    "threshold": FAILURE_THRESHOLD,
                    "window_minutes": window_minutes,
                }
            },
            fingerprint=["payment-gateway-outage", gateway],
        )
    return count
