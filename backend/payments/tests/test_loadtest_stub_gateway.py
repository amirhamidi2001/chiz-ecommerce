"""
loadtests/stub_gateway.py replaces the outbound payment call during load tests. It must honour the
real gateway interface (so PaymentInitiateView can use it unchanged), never touch the network, and
still let the REAL initiate view run all of its own code.
"""

import time
from unittest.mock import patch

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from loadtests.stub_gateway import InstantStubGateway
from order.models import Order
from order.tests.factories import make_variant
from payments.gateways.base import PaymentGateway
from payments.models import PaymentTransaction

from .test_views import make_order, make_order_item, make_user

STUB = "loadtests.stub_gateway.InstantStubGateway"


class TestInstantStubGateway:
    def test_implements_the_real_gateway_interface(self):
        assert issubclass(InstantStubGateway, PaymentGateway)
        InstantStubGateway()  # would raise if an abstract method were missing

    def test_request_payment_succeeds_with_unique_authorities_and_no_network(self):
        gateway = InstantStubGateway()
        with patch("socket.socket.connect", side_effect=AssertionError("network used")):
            first = gateway.request_payment(1_000_000, "https://shop.test/cb/")
            second = gateway.request_payment(1_000_000, "https://shop.test/cb/")
        assert first.success and second.success
        assert first.authority and first.authority != second.authority
        assert first.redirect_url.endswith(first.authority)

    def test_callback_params_are_normalised_like_the_real_gateways(self):
        class FakeRequest:
            GET = {"Authority": "LOADTEST-abc"}

        params = InstantStubGateway().extract_callback_params(FakeRequest())
        assert params == {"authority": "LOADTEST-abc", "is_customer_cancelled": False}

    def test_optional_delay_models_a_slow_gateway(self, monkeypatch):
        monkeypatch.setenv("STUB_GATEWAY_DELAY_MS", "120")
        started = time.perf_counter()
        InstantStubGateway().request_payment(10_000, "https://shop.test/cb/")
        assert time.perf_counter() - started >= 0.12

    def test_no_delay_by_default(self, monkeypatch):
        monkeypatch.delenv("STUB_GATEWAY_DELAY_MS", raising=False)
        started = time.perf_counter()
        InstantStubGateway().request_payment(10_000, "https://shop.test/cb/")
        assert time.perf_counter() - started < 0.1


@pytest.mark.django_db
class TestRealInitiateViewRunsAgainstTheStub:
    def test_initiate_does_its_own_work_and_only_the_gateway_call_is_stubbed(
        self, settings
    ):
        settings.PAYMENT_GATEWAY_CLASSES = {
            name: STUB for name in ("zarinpal", "zibal", "idpay")
        }
        user = make_user()
        order = make_order(user)
        make_order_item(order, make_variant())
        client = APIClient()
        client.force_authenticate(user=user)

        response = client.post(
            "/api/payments/initiate/", {"order_id": order.id}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["redirect_url"].startswith(
            "https://gateway.invalid/start/LOADTEST-"
        )
        txn = PaymentTransaction.objects.get(
            order=order
        )  # the view's own DB work happened
        assert txn.authority.startswith("LOADTEST-")
        assert txn.amount == order.total
        assert txn.status == PaymentTransaction.Status.PENDING
        order.refresh_from_db()
        assert order.status == Order.Status.PENDING
