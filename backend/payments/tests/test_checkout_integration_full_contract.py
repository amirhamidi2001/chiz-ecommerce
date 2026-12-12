"""
End-to-end checkout -> payment -> confirmation tests against the FULL, CURRENT
checkout contract (Epics 5, 7, 9, 14, 16), through the real HTTP API with only
ZarinPal's outbound HTTP mocked (`responses`).

test_checkout_integration.py (Task 6.2.1.7) proves the payment mechanics of a
bare manual-address checkout. This module covers what was added afterwards,
and the combinations of it:

  1. Saved-address checkout (`address_id`, Epic 5 Task 5.2.1.3)
  2. Coupon-applied checkout (Epic 9) — incl. the amount sent to the gateway
  3. Everything at once: saved address + coupon + a non-default carrier
  4. Guest checkout (Epic 5 Feature 5.1.1) — see GuestCheckoutTests for what
     is and is NOT implemented today

All money is integer Rial (Epic 14); expected values are hand-derived literals.
"""

import json
from datetime import timedelta
from unittest import expectedFailure
from unittest.mock import patch

import responses
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from cart.models import Cart
from dashboard.models import Address
from notifications.models import NotificationLog
from order.models import Order, OrderItem
from order.tests.factories import (
    make_cart_with_items,
    make_product,
    make_shipping_carrier,
    make_shipping_rate,
    make_variant,
)
from payments.gateways.zarinpal import ZarinPalGateway
from payments.models import PaymentTransaction
from promotions.models import Coupon, CouponRedemption
from shipping.models import ShippingCarrier
from shop.models import StockMovement

from .checkout_helpers import (
    APPLY_COUPON_URL,
    CART_URL,
    INITIATE_URL,
    MANUAL_ADDRESS,
    ORDERS_URL,
    SHIPPING,
    SUBTOTAL,
    TAX,
    TOTAL,
    checkout_payload,
)
from .test_checkout_integration import (
    callback_url,
    zarinpal_success_response,
    zarinpal_verify_success_response,
)

User = get_user_model()

AUTHORITY = "A00000000000000000000000000000000wFULLCT"


def percent_coupon(code="SAVE20", percent=20):
    now = timezone.now()
    return Coupon.objects.create(
        code=code,
        discount_type=Coupon.DiscountType.PERCENT,
        percent_off=percent,
        valid_from=now - timedelta(days=1),
        valid_until=now + timedelta(days=30),
    )


def fixed_coupon(code="MINUS150K", amount=150_000):
    now = timezone.now()
    return Coupon.objects.create(
        code=code,
        discount_type=Coupon.DiscountType.FIXED,
        fixed_amount=amount,
        valid_from=now - timedelta(days=1),
        valid_until=now + timedelta(days=30),
    )


def spy_on_request_payment():
    """Wrap (not replace) ZarinPalGateway.request_payment so the real code and
    the mocked HTTP still run, while the call's `amount` can be inspected."""
    return patch.object(
        ZarinPalGateway,
        "request_payment",
        autospec=True,
        side_effect=ZarinPalGateway.request_payment,
    )


class CheckoutFlowMixin:
    """Shared HTTP steps for an authenticated customer. Needs self.client."""

    def checkout(self, payload):
        response = self.client.post(ORDERS_URL, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        return Order.objects.get(pk=response.data["id"])

    def apply_coupon(self, code):
        response = self.client.post(APPLY_COUPON_URL, {"code": code}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        # TEST-ONLY: force_authenticate() hands every request the SAME Python
        # User object, and a reverse-OneToOne `user.cart` cached on it earlier
        # goes stale once the coupon is saved on a different Cart instance. A
        # real request loads a fresh user, so re-authenticate with one here.
        user = User.objects.get(pk=self.client.handler._force_user.pk)
        self.client.force_authenticate(user=user)
        return response.data

    def initiate(self, order, authority=AUTHORITY):
        responses.add(
            responses.POST,
            ZarinPalGateway.REQUEST_URL,
            json=zarinpal_success_response(authority),
            status=200,
        )
        with spy_on_request_payment() as spy:
            response = self.client.post(
                INITIATE_URL, {"order_id": order.id}, format="json"
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return spy

    def pay_successfully(self, authority=AUTHORITY):
        responses.add(
            responses.POST,
            ZarinPalGateway.VERIFY_URL,
            json=zarinpal_verify_success_response(),
            status=200,
        )
        return self.client.get(callback_url(), {"Authority": authority, "Status": "OK"})

    def outbound_amounts(self, url):
        return [
            json.loads(call.request.body)["amount"]
            for call in responses.calls
            if call.request.url == url
        ]


# ── 1. Saved address (address_id) ───────────────────────────────────────────


class SavedAddressCheckoutTests(CheckoutFlowMixin, APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="buyer@example.com", password="TestPass123!"
        )
        self.variant = make_variant(
            product=make_product(name="Face Cream", slug="face-cream", price=500_000),
            stock=10,
        )
        make_cart_with_items(self.user, [{"variant": self.variant, "quantity": 2}])
        self.client.force_authenticate(user=self.user)
        # Deliberately NOT Tehran, so a snapshot copied from the wrong source
        # (e.g. the payload defaults) cannot match by accident.
        self.address = Address.objects.create(
            user=self.user,
            first_name="Reza",
            last_name="Karimi",
            phone="09351234567",
            address_line="Chahar Bagh Abbasi St, No. 7",
            apartment="Floor 2",
            city="Isfahan",
            province="isfahan",
            postal_code="8134567890",
            country="IR",
        )
        self.rate = make_shipping_rate(province="isfahan")

    def payload(self, address_id=None, **overrides):
        return checkout_payload(
            rate=self.rate, address_id=address_id or self.address.id, **overrides
        )

    def assert_snapshot_matches_saved_address(self, order):
        self.assertEqual(order.first_name, "Reza")
        self.assertEqual(order.last_name, "Karimi")
        self.assertEqual(order.phone, "09351234567")
        self.assertEqual(order.shipping_address, "Chahar Bagh Abbasi St, No. 7")
        self.assertEqual(order.shipping_apartment, "Floor 2")
        self.assertEqual(order.shipping_city, "Isfahan")
        self.assertEqual(order.shipping_state, "isfahan")
        self.assertEqual(order.shipping_zip, "8134567890")
        self.assertEqual(order.shipping_country, "IR")

    @responses.activate
    def test_full_flow_with_saved_address_snapshots_address_and_confirms(self):
        order = self.checkout(self.payload())

        self.assertEqual(order.discount, 0)  # no coupon in this flow
        self.assert_snapshot_matches_saved_address(order)
        self.assertEqual(order.email, "sara@example.com")  # contact email: payload
        self.assertEqual(order.shipping_carrier_id, self.rate.carrier_id)
        self.assertEqual(
            (order.subtotal, order.shipping_cost, order.tax, order.total),
            (SUBTOTAL, SHIPPING, TAX, TOTAL),
        )
        # Using a saved address must not create a duplicate.
        self.assertEqual(Address.objects.filter(user=self.user).count(), 1)

        self.initiate(order)
        response = self.pay_successfully()
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PROCESSING)
        # The snapshot is immutable: editing the saved address later must not
        # rewrite history.
        self.address.city = "Shiraz"
        self.address.save()
        order.refresh_from_db()
        self.assertEqual(order.shipping_city, "Isfahan")

    def test_address_id_takes_precedence_over_conflicting_manual_fields(self):
        order = self.checkout(
            self.payload(**MANUAL_ADDRESS, save_address=True)  # Tehran data too
        )
        self.assert_snapshot_matches_saved_address(order)
        self.assertEqual(Address.objects.filter(user=self.user).count(), 1)

    def test_another_users_address_id_is_rejected(self):
        other = User.objects.create_user(email="other@example.com", password="x")
        foreign = Address.objects.create(
            user=other,
            first_name="X",
            last_name="Y",
            phone="09120000000",
            address_line="Secret St",
            city="Tehran",
            province="tehran",
            postal_code="1111111111",
        )
        response = self.client.post(
            ORDERS_URL, self.payload(address_id=foreign.id), format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("address_id", response.data)
        self.assertEqual(Order.objects.count(), 0)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 10)

    def test_rate_for_a_different_province_than_saved_address_is_rejected(self):
        tehran_rate = make_shipping_rate(province="tehran")
        response = self.client.post(
            ORDERS_URL,
            checkout_payload(rate=tehran_rate, address_id=self.address.id),
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("shipping_rate_id", response.data)


# ── 2. Coupon applied ───────────────────────────────────────────────────────


class CouponCheckoutTests(CheckoutFlowMixin, APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="buyer@example.com", password="TestPass123!"
        )
        self.variant = make_variant(
            product=make_product(name="Face Cream", slug="face-cream", price=500_000),
            stock=10,
        )
        make_cart_with_items(self.user, [{"variant": self.variant, "quantity": 2}])
        self.client.force_authenticate(user=self.user)
        self.coupon = percent_coupon()  # 20% of 1,000,000 = 200,000

    @responses.activate
    def test_gateway_is_charged_the_post_discount_total(self):
        applied = self.apply_coupon("SAVE20")
        self.assertEqual(applied["discount_amount"], 200_000)

        order = self.checkout(checkout_payload())

        # 1,000,000 + 99,900 + 100,000 - 200,000
        self.assertEqual(order.subtotal, 1_000_000)
        self.assertEqual(order.discount, 200_000)
        self.assertEqual(order.total, 999_900)
        redemption = CouponRedemption.objects.get(order=order)
        self.assertEqual(redemption.coupon, self.coupon)
        self.assertEqual(redemption.user, self.user)
        self.assertEqual(redemption.discount_amount, 200_000)

        spy = self.initiate(order)

        # THE financially important assertion: the gateway is asked to charge
        # the DISCOUNTED total, never the pre-discount figure.
        spy.assert_called_once()
        sent_amount = spy.call_args.kwargs["amount"]
        self.assertEqual(sent_amount, 999_900)
        self.assertNotEqual(sent_amount, TOTAL)  # pre-discount: 1,199,900
        self.assertNotEqual(sent_amount, SUBTOTAL)
        self.assertEqual(self.outbound_amounts(ZarinPalGateway.REQUEST_URL), [999_900])
        self.assertEqual(PaymentTransaction.objects.get(order=order).amount, 999_900)

        response = self.pay_successfully()
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertEqual(self.outbound_amounts(ZarinPalGateway.VERIFY_URL), [999_900])

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PROCESSING)
        # The redemption stays, the cart is emptied and its coupon detached.
        self.assertTrue(CouponRedemption.objects.filter(order=order).exists())
        cart = Cart.objects.get(user=self.user)
        self.assertEqual(cart.items.count(), 0)
        self.assertIsNone(cart.coupon_id)

    @responses.activate
    def test_failed_payment_releases_the_coupon_redemption_and_stock(self):
        self.apply_coupon("SAVE20")
        order = self.checkout(checkout_payload())
        self.initiate(order)

        responses.add(
            responses.POST,
            ZarinPalGateway.VERIFY_URL,
            json={"data": [], "errors": {"code": -21, "message": "failed"}},
            status=200,
        )
        self.client.get(callback_url(), {"Authority": AUTHORITY, "Status": "OK"})

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertFalse(CouponRedemption.objects.filter(order=order).exists())
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 10)

    def test_coupon_that_expires_after_being_applied_is_rejected_at_checkout(self):
        self.apply_coupon("SAVE20")
        Coupon.objects.filter(pk=self.coupon.pk).update(
            valid_until=timezone.now() - timedelta(minutes=1)
        )
        response = self.client.post(ORDERS_URL, checkout_payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("coupon", response.data)
        self.assertEqual(Order.objects.count(), 0)


# ── 3. Everything at once ───────────────────────────────────────────────────


class CombinedCheckoutTests(CheckoutFlowMixin, APITestCase):
    """Saved address + fixed coupon + a non-default carrier + 2 line items."""

    @responses.activate
    def test_saved_address_coupon_and_specific_carrier_together(self):
        user = User.objects.create_user(email="buyer@example.com", password="x")
        cream = make_variant(
            product=make_product(name="Face Cream", slug="face-cream", price=500_000),
            stock=5,
        )
        serum = make_variant(
            product=make_product(name="Serum", slug="serum", price=300_000),
            stock=5,
        )
        make_cart_with_items(
            user,
            [{"variant": cream, "quantity": 1}, {"variant": serum, "quantity": 2}],
        )
        self.client.force_authenticate(user=user)

        address = Address.objects.create(
            user=user,
            first_name="Reza",
            last_name="Karimi",
            phone="09351234567",
            address_line="Chahar Bagh Abbasi St, No. 7",
            city="Isfahan",
            province="isfahan",
            postal_code="8134567890",
            country="IR",
        )
        # A carrier/rate that is NOT the factory default (POST @ 99,900).
        tipax = make_shipping_carrier(code=ShippingCarrier.Code.TIPAX)
        make_shipping_rate(carrier=tipax, province="isfahan", price=250_000)
        post_rate = make_shipping_rate(province="isfahan")  # decoy, cheaper
        tipax_rate = tipax.rates.get(province="isfahan")
        self.assertNotEqual(post_rate.carrier_id, tipax_rate.carrier_id)

        fixed_coupon()  # 150,000 off
        self.apply_coupon("MINUS150K")

        order = self.checkout(checkout_payload(rate=tipax_rate, address_id=address.id))

        # Subtotal 500,000 + 2 x 300,000 = 1,100,000; tax 10% = 110,000.
        # Total = 1,100,000 + 250,000 + 110,000 - 150,000 = 1,310,000.
        self.assertEqual(order.shipping_carrier_id, tipax.id)
        self.assertEqual(order.shipping_state, "isfahan")
        self.assertEqual(order.first_name, "Reza")
        self.assertEqual(
            (
                order.subtotal,
                order.shipping_cost,
                order.tax,
                order.discount,
                order.total,
            ),
            (1_100_000, 250_000, 110_000, 150_000, 1_310_000),
        )
        self.assertEqual(order.items.count(), 2)
        redemption = CouponRedemption.objects.get(order=order)
        self.assertEqual(redemption.discount_amount, 150_000)

        # Stock reserved for BOTH lines, each with its own audit movement.
        cream.refresh_from_db()
        serum.refresh_from_db()
        self.assertEqual((cream.stock, serum.stock), (4, 3))
        self.assertEqual(
            StockMovement.objects.filter(
                related_order=order, reason=StockMovement.Reason.SALE
            ).count(),
            2,
        )

        spy = self.initiate(order)
        self.assertEqual(spy.call_args.kwargs["amount"], 1_310_000)
        self.assertEqual(
            self.outbound_amounts(ZarinPalGateway.REQUEST_URL), [1_310_000]
        )

        response = self.pay_successfully()
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertIn(f"/order-confirmation/{order.id}", response.url)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PROCESSING)
        self.assertEqual(
            PaymentTransaction.objects.get(order=order).status,
            PaymentTransaction.Status.SUCCESS,
        )
        # Payment success does not touch stock again.
        cream.refresh_from_db()
        self.assertEqual(cream.stock, 4)
        self.assertEqual(OrderItem.objects.filter(order=order).count(), 2)


# ── 4. Guest checkout ───────────────────────────────────────────────────────


class GuestCheckoutTests(APITestCase):
    """
    STATE OF THE CODEBASE (verified while writing these tests):
    guests can build a session cart (Epic 5.1.1) but CANNOT check out over the
    API: POST /api/orders/ and POST /api/payments/initiate/ are IsAuthenticated,
    OrderCreateSerializer reads `request.user.cart`, and the initiate view looks
    the order up by `user=request.user`. Only the downstream half is guest-aware
    (Order.user is nullable; the payment-success notification passes the
    checkout contact details when order.user is None, Epic 16.2.1.2).

    So this class pins what works today, documents the gap with an
    expectedFailure that turns into an "unexpected success" (forcing removal of
    the marker) the day guest checkout ships, and covers the guest
    confirmation-notification path through a real gateway callback.
    """

    def setUp(self):
        self.variant = make_variant(
            product=make_product(name="Face Cream", slug="face-cream", price=500_000),
            stock=10,
        )
        self.rate = make_shipping_rate(province="tehran")

    def add_to_guest_cart(self):
        response = self.client.post(
            CART_URL, {"variant_id": self.variant.id, "quantity": 2}, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)

    def test_guest_can_build_a_session_cart(self):
        self.add_to_guest_cart()
        cart = Cart.objects.get(user__isnull=True)
        self.assertTrue(cart.session_key)
        self.assertEqual(cart.items.get().quantity, 2)

    def test_guest_cannot_apply_a_coupon(self):
        percent_coupon()
        self.add_to_guest_cart()
        response = self.client.post(APPLY_COUPON_URL, {"code": "SAVE20"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("coupon", response.data)

    def test_guest_order_creation_is_currently_rejected_and_reserves_nothing(self):
        self.add_to_guest_cart()
        response = self.client.post(ORDERS_URL, checkout_payload(), format="json")
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        self.assertEqual(Order.objects.count(), 0)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 10)

    @expectedFailure
    @responses.activate
    def test_full_guest_checkout_flow(self):  # pragma: no cover - documents the gap
        self.add_to_guest_cart()
        response = self.client.post(ORDERS_URL, checkout_payload(), format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        order = Order.objects.get(pk=response.data["id"])
        self.assertIsNone(order.user)
        self.assertEqual(order.phone, MANUAL_ADDRESS["phone"])
        self.assertEqual(order.total, TOTAL)

    @responses.activate
    def test_guest_order_confirmation_uses_checkout_contact_details(self):
        order = Order.objects.create(
            user=None,
            first_name=MANUAL_ADDRESS["first_name"],
            last_name=MANUAL_ADDRESS["last_name"],
            email="sara@example.com",
            phone=MANUAL_ADDRESS["phone"],
            shipping_address=MANUAL_ADDRESS["address"],
            shipping_apartment=MANUAL_ADDRESS["apartment"],
            shipping_city=MANUAL_ADDRESS["city"],
            shipping_state=MANUAL_ADDRESS["state"],
            shipping_zip=MANUAL_ADDRESS["zip"],
            shipping_country=MANUAL_ADDRESS["country"],
            shipping_carrier=self.rate.carrier,
            subtotal=SUBTOTAL,
            shipping_cost=SHIPPING,
            tax=TAX,
            discount=0,
            total=TOTAL,
            status=Order.Status.PENDING,
        )
        PaymentTransaction.objects.create(
            order=order,
            gateway="zarinpal",
            authority=AUTHORITY,
            amount=order.total,
            status=PaymentTransaction.Status.PENDING,
        )
        responses.add(
            responses.POST,
            ZarinPalGateway.VERIFY_URL,
            json=zarinpal_verify_success_response(),
            status=200,
        )

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.get(
                callback_url(), {"Authority": AUTHORITY, "Status": "OK"}
            )

        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PROCESSING)
        self.assertIsNone(order.user)

        logs = NotificationLog.objects.filter(event="order_confirmed")
        self.assertTrue(logs.exists())
        self.assertFalse(logs.exclude(user=None).exists())
        recipients = {log.channel: log.recipient for log in logs}
        self.assertEqual(recipients.get("sms"), MANUAL_ADDRESS["phone"])
        self.assertEqual(recipients.get("email"), "sara@example.com")
