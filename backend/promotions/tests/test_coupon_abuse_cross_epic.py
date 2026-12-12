"""
Coupon abuse scenarios that only exist because LATER epics landed on top of
Epic 9's coupon system. Epic 9's own suites (test_services.py,
cart/tests/test_apply_coupon.py, order/tests/test_coupon_checkout.py) cover
the coupon rules in isolation; these tests attack the SEAMS:

  1. Guest sessions (Epic 5) x coupons: authenticated-only must hold at the
     cart-application endpoint AND at checkout, for EVERY kind of code.
  2. (Concurrency on max_uses lives in test_coupon_concurrency.py, which must
     be a TransactionTestCase.)
  3. Percentage coupons x the integer-Rial currency model (Epic 14): the
     discount is a whole-Toman integer and agrees, to the Rial, between
     validate_coupon(), the cart API, Order.discount, CouponRedemption and
     order.services.pricing.calculate_order_totals().
  4. Order cancellation (Epic 8) x coupon release (Task 9.1.1.5): cancelling
     twice, or replaying a stale cancel, must never free a coupon use that
     now belongs to a DIFFERENT order.

All money is integer Rial; expected values are literals or come from an
integer-only formula written independently of core.money.
"""

import itertools
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from cart.models import Cart
from order.models import Order
from order.services.coupon import release_coupon_redemption
from order.services.pricing import calculate_order_totals
from order.tests.factories import SHIPPING_COST, valid_payload
from promotions.models import Coupon, CouponRedemption
from promotions.services import validate_coupon
from shop.models import StockMovement

from .factories import (
    make_cart,
    make_category,
    make_completed_redemption,
    make_priced_cart,
    make_saved_coupon,
    make_user,
    make_variant,
)

User = get_user_model()

CART_URL = "/api/cart/"
APPLY_URL = "/api/cart/apply-coupon/"
ORDERS_URL = "/api/orders/"
ADMIN_ORDER_URL = "/api/dashboard/admin/orders/{pk}/"

LOGIN_REQUIRED = "Please log in to use a coupon code."
_earlier = itertools.count(1)


def client_for(user):
    """
    A client authenticated as a FRESHLY LOADED copy of `user`.

    force_authenticate() hands every request the same Python User object, so
    a reverse-OneToOne `user.cart` cached by an earlier request goes stale
    once another request saves the cart. Real requests load a fresh user; so
    does this.
    """
    client = APIClient()
    client.force_authenticate(user=User.objects.get(pk=user.pk))
    return client


def coupon_in_state(state):
    """Create coupon SUMMER20 (or its inactive/expired/... variants)."""
    now = timezone.now()
    if state == "valid":
        return make_saved_coupon()
    if state == "inactive":
        return make_saved_coupon(is_active=False)
    if state == "expired":
        return make_saved_coupon(
            valid_from=now - timedelta(days=10), valid_until=now - timedelta(days=1)
        )
    if state == "not_yet_valid":
        return make_saved_coupon(
            valid_from=now + timedelta(days=1), valid_until=now + timedelta(days=9)
        )
    if state == "exhausted":
        coupon = make_saved_coupon(max_uses=1)
        make_completed_redemption(
            coupon, make_user(email=f"earlier{next(_earlier)}@example.com")
        )
        return coupon
    if state == "below_minimum":
        return make_saved_coupon(min_order_amount=900_000_000)
    if state == "matches_nothing_in_cart":
        coupon = make_saved_coupon()
        coupon.categories.add(make_category("Perfume"))
        return coupon
    raise AssertionError(state)


# Every state a code can be in. A guest must get the SAME answer for all of
# them (and for a code that doesn't exist at all).
GUEST_CODE_STATES = [
    "valid",
    "inactive",
    "expired",
    "not_yet_valid",
    "exhausted",
    "below_minimum",
    "matches_nothing_in_cart",
]


# ── 1. Guest sessions x coupons ─────────────────────────────────────────────


class GuestCouponEnforcementTests(TestCase):
    """
    Epic 5 (session carts) x Epic 9 (coupons are authenticated-only, Task
    9.1.1.3). The rule must be enforced at the CART endpoint (where AllowAny
    means a guest can reach validate_coupon) AND at checkout.

    Why every code state matters: if the login check runs AFTER the
    existence/active/date/usage checks, an anonymous caller gets "Invalid
    coupon code" for a bad code but "Please log in" for a good one — a free
    oracle for enumerating live coupon codes without an account.
    """

    def setUp(self):
        self.variant = make_variant(500_000, name="Face Cream")
        self.client = APIClient()  # anonymous
        res = self.client.post(
            CART_URL, {"variant_id": self.variant.id, "quantity": 2}, format="json"
        )
        self.assertIn(res.status_code, (status.HTTP_200_OK, status.HTTP_201_CREATED))
        self.guest_cart = Cart.objects.get(session_key=self.client.session.session_key)

    def test_guest_gets_log_in_message_for_every_kind_of_code(self):
        for state in GUEST_CODE_STATES:
            with self.subTest(state=state):
                Coupon.objects.all().delete()
                CouponRedemption.objects.all().delete()
                coupon_in_state(state)

                res = self.client.post(APPLY_URL, {"code": "SUMMER20"}, format="json")

                self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(res.data, {"coupon": [LOGIN_REQUIRED]})
                self.guest_cart.refresh_from_db()
                self.assertIsNone(self.guest_cart.coupon)

    def test_guest_gets_the_same_answer_for_a_code_that_does_not_exist(self):
        res = self.client.post(APPLY_URL, {"code": "NO-SUCH-CODE"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data, {"coupon": [LOGIN_REQUIRED]})

    def test_service_level_guest_rejection_does_not_depend_on_code_state(self):
        cart = make_priced_cart(make_user(email="cartowner@example.com"), 1_000_000)
        for state in GUEST_CODE_STATES:
            for guest in (None, AnonymousUser()):
                with self.subTest(state=state, guest=type(guest).__name__):
                    Coupon.objects.all().delete()
                    CouponRedemption.objects.all().delete()
                    coupon_in_state(state)
                    result = validate_coupon("SUMMER20", guest, cart)
                    self.assertFalse(result.valid)
                    self.assertEqual(result.error, LOGIN_REQUIRED)
                    self.assertEqual(result.discount_amount, 0)
                    self.assertIsNone(result.coupon)

    def test_a_guest_cannot_check_out_at_all_so_a_coupon_can_never_be_redeemed(self):
        # Second enforcement point. Checkout is IsAuthenticated, so even a
        # guest cart that somehow carried a coupon (not reachable through the
        # API; forced here) cannot turn it into an order or a redemption.
        coupon = make_saved_coupon()
        Cart.objects.filter(pk=self.guest_cart.pk).update(coupon=coupon)
        stock_before = self.variant.stock

        res = self.client.post(ORDERS_URL, valid_payload(), format="json")

        self.assertIn(
            res.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(CouponRedemption.objects.count(), 0)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, stock_before)

    def test_moving_the_login_check_first_changes_nothing_for_real_users(self):
        # Regression guard for the reorder: authenticated users still get the
        # specific reason for every failure, and a valid code still applies.
        user = make_user()
        make_cart(user, (self.variant, 2))
        client = client_for(user)

        res = client.post(APPLY_URL, {"code": "NOPE"}, format="json")
        self.assertEqual(res.data, {"coupon": ["Invalid coupon code."]})

        coupon_in_state("expired")
        res = client_for(user).post(APPLY_URL, {"code": "SUMMER20"}, format="json")
        self.assertEqual(res.data, {"coupon": ["This coupon has expired."]})

        Coupon.objects.all().delete()
        coupon_in_state("valid")
        res = client_for(user).post(APPLY_URL, {"code": "SUMMER20"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["discount_amount"], 200_000)  # 20% of 1,000,000


# ── 3. Percentage coupons x integer Rial ────────────────────────────────────


def expected_percent_discount(amount_rial, percent):
    """
    Independent oracle: pure integer arithmetic, no Decimal, no core.money.

    discount (Rial) = amount * percent / 100, rounded ONCE to the nearest
    whole Toman (10 Rial), ties up. With percent in hundredths (bp =
    percent * 100): Toman = amount * bp / 100_000, half-up =
    (2 * amount * bp + 100_000) // 200_000.
    """
    bp = int(Decimal(percent) * 100)
    tomans = (2 * amount_rial * bp + 100_000) // 200_000
    return tomans * 10


# (cart subtotal in Rial, percent_off). Chosen so the exact discount lands on
# a fractional Toman: ties, just below / above a tie, and a repeating decimal.
ROUNDING_CASES = [
    (999_900, "15.00"),  # 149,985 Rial = 14,998.5 Toman: exact tie -> up
    (333_330, "10.00"),  # 33,333 Rial  = 3,333.3 Toman: down
    (123_450, "33.33"),  # 41,146.185 Rial = 4,114.6185 Toman: up
    (777_770, "12.50"),  # 97,221.25 Rial  = 9,722.125 Toman: down
    (19_990, "50.00"),  # 9,995 Rial = 999.5 Toman: tie -> up to 10,000
]


class PercentCouponCurrencyTests(TestCase):
    def setUp(self):
        self.user = make_user()

    def test_oracle_agrees_with_hand_worked_examples(self):
        # Guards the oracle itself, so a bug in it can't "confirm" a bug in
        # production code.
        self.assertEqual(expected_percent_discount(999_900, "15.00"), 149_990)
        self.assertEqual(expected_percent_discount(333_330, "10.00"), 33_330)
        self.assertEqual(expected_percent_discount(19_990, "50.00"), 10_000)

    def test_discount_is_a_whole_toman_int_that_matches_the_oracle(self):
        for amount, percent in ROUNDING_CASES:
            with self.subTest(amount=amount, percent=percent):
                Coupon.objects.all().delete()
                make_saved_coupon(percent_off=Decimal(percent))
                cart = make_priced_cart(self.user, amount)

                result = validate_coupon("SUMMER20", self.user, cart)

                self.assertTrue(result.valid)
                self.assertIs(type(result.discount_amount), int)
                self.assertEqual(result.discount_amount % 10, 0)
                self.assertEqual(
                    result.discount_amount, expected_percent_discount(amount, percent)
                )
                # A percentage of the items can never exceed the items.
                self.assertLessEqual(result.discount_amount, amount)

    def test_pricing_service_takes_the_discount_verbatim_and_stays_whole_toman(self):
        for amount, percent in ROUNDING_CASES:
            with self.subTest(amount=amount, percent=percent):
                Coupon.objects.all().delete()
                make_saved_coupon(percent_off=Decimal(percent))
                cart = make_priced_cart(self.user, amount)
                discount = validate_coupon("SUMMER20", self.user, cart).discount_amount

                totals = calculate_order_totals(
                    subtotal=amount, shipping_cost=SHIPPING_COST, discount=discount
                )

                self.assertEqual(totals["discount"], discount)  # not re-rounded
                tax = totals["tax"]
                self.assertEqual(
                    totals["total"], amount + SHIPPING_COST + tax - discount
                )
                for name, value in totals.items():
                    self.assertIs(type(value), int, name)
                    self.assertEqual(value % 10, 0, name)

    def test_every_figure_agrees_end_to_end_through_checkout(self):
        for amount, percent in ROUNDING_CASES:
            with self.subTest(amount=amount, percent=percent):
                self._assert_end_to_end(amount, percent)

    def _assert_end_to_end(self, amount, percent):
        Order.objects.all().delete()
        Coupon.objects.all().delete()
        CouponRedemption.objects.all().delete()
        user = make_user(email=f"u{amount}-{percent}@example.com")
        coupon = make_saved_coupon(percent_off=Decimal(percent))
        make_priced_cart(user, amount)
        expected = expected_percent_discount(amount, percent)

        # (a) what the cart endpoint quotes ...
        applied = client_for(user).post(APPLY_URL, {"code": coupon.code}, format="json")
        self.assertEqual(applied.status_code, status.HTTP_200_OK, applied.data)
        self.assertEqual(applied.data["discount_amount"], expected)
        # (b) ... what the cart shows ...
        shown = client_for(user).get(CART_URL)
        self.assertEqual(shown.data["coupon_discount"], expected)
        # (c) ... and what checkout actually books.
        res = client_for(user).post(ORDERS_URL, valid_payload(), format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        order = Order.objects.get(pk=res.data["id"])
        redemption = CouponRedemption.objects.get(order=order)

        self.assertEqual(order.subtotal, amount)
        self.assertEqual(order.discount, expected)
        self.assertEqual(redemption.discount_amount, expected)
        self.assertEqual(
            order.total,
            order.subtotal + order.shipping_cost + order.tax - order.discount,
        )
        # Same numbers the pricing service independently produces.
        self.assertEqual(
            order.total,
            calculate_order_totals(amount, order.shipping_cost, expected)["total"],
        )
        for field in ("subtotal", "shipping_cost", "tax", "discount", "total"):
            value = getattr(order, field)
            self.assertIs(type(value), int, field)
            self.assertEqual(value % 10, 0, field)
        # The API response carries the same integer (no float / string drift).
        self.assertEqual(res.data["discount"], expected)
        self.assertEqual(res.data["total"], order.total)


# ── 4. Cancelling twice / replaying a cancel ────────────────────────────────


class DoubleCancelCouponTests(TestCase):
    """
    Epic 8's state machine treats CANCELLED -> CANCELLED as a harmless no-op
    (not an invalid transition) and cancel_order() is deliberately
    idempotent. These tests pin what that must mean for coupons: a repeated
    cancel does nothing, and — the actual abuse — replaying a stale cancel
    must never free the coupon use that now belongs to someone else's order.
    """

    def setUp(self):
        self.variant = make_variant(500_000, name="Face Cream")
        self.admin = User.objects.create_superuser(
            email="admin@example.com", password="TestPass123!"
        )

    def place_order(self, user, code):
        make_cart(user, (self.variant, 1))
        client = client_for(user)
        res = client.post(APPLY_URL, {"code": code}, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        res = client_for(user).post(ORDERS_URL, valid_payload(), format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        return Order.objects.get(pk=res.data["id"])

    def cancel(self, user, order):
        return client_for(user).patch(
            f"{ORDERS_URL}{order.pk}/", {"status": "cancelled"}, format="json"
        )

    def used(self, coupon):
        return CouponRedemption.objects.filter(
            coupon=coupon, order__isnull=False
        ).count()

    def test_second_cancel_is_a_noop_that_touches_neither_stock_nor_redemptions(self):
        coupon = make_saved_coupon(max_uses=5)
        user = make_user()
        order = self.place_order(user, coupon.code)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 99)

        first = self.cancel(user, order)
        self.assertEqual(first.status_code, status.HTTP_200_OK, first.data)
        self.assertEqual(self.used(coupon), 0)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 100)
        movements = StockMovement.objects.filter(related_order=order).count()

        with mock.patch(
            "order.services.cancellation.release_coupon_redemption",
            wraps=release_coupon_redemption,
        ) as release, mock.patch(
            "order.services.cancellation.release_reserved_stock"
        ) as restock:
            second = self.cancel(user, order)

        self.assertEqual(second.status_code, status.HTTP_200_OK, second.data)
        self.assertEqual(second.data["status"], "cancelled")
        release.assert_not_called()  # no second delete attempt
        restock.assert_not_called()  # stock is not restored twice
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 100)
        self.assertEqual(
            StockMovement.objects.filter(related_order=order).count(), movements
        )
        self.assertEqual(self.used(coupon), 0)

    def test_replaying_a_stale_cancel_cannot_free_a_later_orders_coupon_use(self):
        coupon = make_saved_coupon(max_uses=1, uses_per_user=1)
        alice, bob, carol = (make_user(email=f"{n}@example.com") for n in "abc")

        order_a = self.place_order(alice, coupon.code)
        self.assertEqual(self.cancel(alice, order_a).status_code, 200)
        self.assertEqual(self.used(coupon), 0)  # freed, correctly

        order_b = self.place_order(bob, coupon.code)  # takes the only use
        self.assertEqual(self.used(coupon), 1)

        # Alice replays her old cancel, over and over.
        for _ in range(3):
            self.assertEqual(self.cancel(alice, order_a).status_code, 200)

        self.assertEqual(self.used(coupon), 1)
        self.assertTrue(CouponRedemption.objects.filter(order=order_b).exists())
        # ... so the coupon is still exhausted for everyone else.
        make_cart(carol, (self.variant, 1))
        res = client_for(carol).post(APPLY_URL, {"code": coupon.code}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            res.data, {"coupon": ["This coupon has reached its usage limit."]}
        )
        order_b.refresh_from_db()
        self.assertEqual(order_b.status, Order.Status.PENDING)

    def test_cancelling_someone_elses_order_frees_nothing(self):
        coupon = make_saved_coupon(max_uses=1)
        alice, mallory = make_user(email="a@example.com"), make_user("m@example.com")
        order = self.place_order(alice, coupon.code)

        res = self.cancel(mallory, order)  # not her order

        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.used(coupon), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PENDING)

    def test_admin_path_is_just_as_idempotent(self):
        coupon = make_saved_coupon(max_uses=5)
        user = make_user()
        order = self.place_order(user, coupon.code)
        admin = client_for(self.admin)
        url = ADMIN_ORDER_URL.format(pk=order.pk)

        first = admin.patch(url, {"status": "cancelled"}, format="json")
        second = admin.patch(url, {"status": "cancelled"}, format="json")

        self.assertEqual(first.status_code, status.HTTP_200_OK, first.data)
        self.assertEqual(second.status_code, status.HTTP_200_OK, second.data)
        self.assertEqual(self.used(coupon), 0)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock, 100)

    def test_a_cancelled_order_cannot_be_revived_to_reuse_its_freed_coupon(self):
        # Epic 8's real guard: CANCELLED is terminal, so a cancelled order
        # can't be pushed back to PENDING/PROCESSING (which would resurrect
        # an order whose coupon use and stock were already given back).
        coupon = make_saved_coupon(max_uses=1)
        user = make_user()
        order = self.place_order(user, coupon.code)
        self.cancel(user, order)
        admin = client_for(self.admin)

        for target in ("pending", "processing", "shipped", "delivered"):
            with self.subTest(target=target):
                res = admin.patch(
                    ADMIN_ORDER_URL.format(pk=order.pk),
                    {"status": target},
                    format="json",
                )
                self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertEqual(self.used(coupon), 0)

    def test_release_service_is_idempotent_on_its_own(self):
        coupon = make_saved_coupon()
        user = make_user()
        order = self.place_order(user, coupon.code)

        self.assertEqual(release_coupon_redemption(order), 1)
        self.assertEqual(release_coupon_redemption(order), 0)
        self.assertEqual(release_coupon_redemption(order), 0)
