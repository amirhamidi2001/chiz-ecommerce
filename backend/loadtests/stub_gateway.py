"""
Instant, offline payment gateway for load tests (selected by core.settings.loadtest).

PaymentInitiateView resolves its gateway through settings.PAYMENT_GATEWAY_CLASSES,
so pointing every name at this class lets the load test exercise the REAL
initiate-payment code path, up to and including the PaymentTransaction insert,
without a single outbound HTTP request to ZarinPal/Zibal/IDPay. (A real sandbox
round-trip at load-test volume would measure the gateway's latency and rate
limits rather than this application, and could get the merchant account blocked.)

What this does NOT model: the real gateway's round-trip time (typically hundreds
of milliseconds). Set STUB_GATEWAY_DELAY_MS to add a fixed delay and see how that
latency affects the rest of the server; it defaults to 0.
"""

import itertools
import os
import time
import uuid

from payments.gateways.base import (
    PaymentGateway,
    PaymentRequestResult,
    PaymentVerifyResult,
)

_counter = itertools.count(1)


class InstantStubGateway(PaymentGateway):
    def request_payment(self, amount, callback_url, description=""):
        delay_ms = int(os.environ.get("STUB_GATEWAY_DELAY_MS", "0"))
        if delay_ms:
            time.sleep(delay_ms / 1000)
        authority = f"LOADTEST-{uuid.uuid4().hex}-{next(_counter)}"
        return PaymentRequestResult(
            success=True,
            authority=authority,
            redirect_url=f"https://gateway.invalid/start/{authority}",
        )

    def verify_payment(self, authority, amount):
        return PaymentVerifyResult(success=True, ref_id=f"LT-{authority[-12:]}")

    def extract_callback_params(self, request):
        return {
            "authority": request.GET.get("Authority", ""),
            "is_customer_cancelled": False,
        }
