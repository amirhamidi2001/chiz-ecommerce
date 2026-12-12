"""
Concurrency tests for Coupon.max_uses, mirroring the TransactionTestCase +
threading pattern of order/tests/test_stock_concurrency.py (Epic 1, Task
1.1.1.5). See that file's docstring for why this must be a
TransactionTestCase on a real PostgreSQL: select_for_update() only has teeth
across genuinely separate, concurrently open transactions on separate
connections.

THE RISK
validate_coupon() decides "is there a use left?" by COUNTING completed
redemptions — a check-then-act. Two checkouts can both read "2 of 3 used"
before either records its redemption, and both succeed, putting the coupon at
4 of 3. That is the same class of bug Task 1.1.1.2 fixed for stock.

THE GUARD UNDER TEST
OrderCreateSerializer.create() (Task 9.1.1.5) locks the Coupon row with
select_for_update() and re-runs validate_coupon() inside the same atomic
block, creating the redemption before the transaction commits. A second
checkout therefore blocks on the Coupon row until the first has committed,
then counts again and sees the new redemption.

WHY THE RACERS BUY DIFFERENT VARIANTS
Checkout also locks each purchased ProductVariant row. If both racers bought
the SAME variant, that lock would already serialize the two transactions and
this test would pass even with no coupon lock at all. Every racer here buys
its own variant, so the Coupon row lock is the ONLY thing that can order them.

WHY TWO FLAVOURS
  * natural:  plain threads, like the stock tests. The race window is a few
    milliseconds, so on its own this can pass by luck against a missing lock.
  * widened:  the authoritative in-transaction validate_coupon() call
    (identified by its `lines=` argument) is followed by a short barrier, so
    every racer that validates successfully is held in the exact check-then-
    act gap. Without the Coupon lock all of them get through the gap together
    and over-redeem, deterministically; with the lock only one racer is ever
    inside the gap and the barrier simply times out. (Verified by removing
    the lock: both widened tests fail, see the task notes.)
"""

import threading
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient

from cart.models import Cart
from order.models import Order, OrderItem
from order.tests.factories import valid_payload
from promotions.models import CouponRedemption
from promotions.services import validate_coupon as real_validate_coupon

from .factories import (
    make_cart,
    make_completed_redemption,
    make_saved_coupon,
    make_user,
    make_variant,
)

User = get_user_model()

LIMIT_MESSAGE = "This coupon has reached its usage limit."
BARRIER_TIMEOUT = 1.0  # seconds a validated racer is held in the race window


def _place_order(user, results, index, payload):
    """Thread worker: POST /api/orders/ as `user`; each thread has its own DB
    connection (Django's are thread-local), closed when done."""
    # A freshly loaded user, as a real request would have: the main thread's
    # `user` object caches `user.cart` from when the cart was created, which
    # would hide the coupon attached to the cart afterwards.
    client = APIClient()
    try:
        client.force_authenticate(user=User.objects.get(pk=user.pk))
        response = client.post("/api/orders/", payload, format="json")
        results[index] = (response.status_code, response.data)
    finally:
        connections.close_all()


def _run_concurrently(users, payload):
    """
    One checkout per user, all started before any join. The payload (which
    get_or_creates the shipping carrier/rate) is built once on the main
    thread so it doesn't add a spurious race of its own.
    """
    results = [None] * len(users)
    threads = [
        threading.Thread(target=_place_order, args=(user, results, i, payload))
        for i, user in enumerate(users)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def _widen_race_window(parties):
    """
    Patch order.serializers.validate_coupon so that, after a SUCCESSFUL
    authoritative (in-transaction, `lines=`) validation, the caller waits on
    a barrier for the other racers. Returns the patcher (use as a context
    manager).
    """
    barrier = threading.Barrier(parties, timeout=BARRIER_TIMEOUT)

    def validate_then_wait(code, user, cart, **kwargs):
        result = real_validate_coupon(code, user, cart, **kwargs)
        if result.valid and "lines" in kwargs:
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                pass  # others never arrived (blocked on the lock): carry on
        return result

    return mock.patch(
        "order.serializers.validate_coupon", side_effect=validate_then_wait
    )


class CouponUsageLimitConcurrencyTests(TransactionTestCase):
    def build_racers(self, count):
        """`count` users, each with a cart holding the coupon and a DIFFERENT
        variant (see module docstring)."""
        users = []
        for i in range(count):
            user = make_user(email=f"racer{i}@example.com")
            make_cart(user, (make_variant(500_000, name=f"Item {i}"), 1))
            users.append(user)
        return users

    def attach_coupon(self, users, coupon):
        Cart.objects.filter(user__in=users).update(coupon=coupon)
        # Guard: a race test where the coupon was never attached would
        # "pass" or fail for reasons that have nothing to do with locking.
        self.assertEqual(
            Cart.objects.filter(user__in=users, coupon=coupon).count(), len(users)
        )

    def prior_redemptions(self, coupon, count):
        for i in range(count):
            make_completed_redemption(
                coupon, make_user(email=f"earlier{i}@example.com")
            )

    def completed(self, coupon):
        return CouponRedemption.objects.filter(
            coupon=coupon, order__isnull=False
        ).count()

    def assert_limit_held(self, results, coupon, users, *, winners, max_uses):
        statuses = [r[0] for r in results]
        self.assertEqual(
            statuses.count(status.HTTP_201_CREATED),
            winners,
            f"Expected exactly {winners} winner(s), got: {results}",
        )
        self.assertEqual(
            statuses.count(status.HTTP_400_BAD_REQUEST),
            len(users) - winners,
            f"Unexpected statuses: {results}",
        )
        # Losers fail on the coupon specifically, not something unrelated.
        for code, body in results:
            if code == status.HTTP_400_BAD_REQUEST:
                self.assertEqual([str(m) for m in body["coupon"]], [LIMIT_MESSAGE])

        # THE invariant: the limit is never exceeded.
        self.assertEqual(self.completed(coupon), max_uses)
        # Every redemption is a real order; every discounted order has one.
        redeemed_orders = Order.objects.filter(coupon_redemption__coupon=coupon)
        racing = redeemed_orders.filter(user__in=users)
        self.assertEqual(racing.count(), winners)
        self.assertEqual(
            Order.objects.filter(user__in=users).count(),
            winners,
            "a losing checkout left an order behind",
        )
        for order in racing:
            self.assertGreater(order.discount, 0)
        for order in Order.objects.filter(user__in=users).exclude(
            pk__in=racing.values("pk")
        ):
            self.fail(f"order {order.pk} exists without a redemption")

        # Losers roll back completely: stock untouched, no order items.
        won_users = set(racing.values_list("user_id", flat=True))
        for user in users:
            variant_stock = make_variant_stock(user)
            if user.pk in won_users:
                self.assertEqual(variant_stock, 99)
            else:
                self.assertEqual(variant_stock, 100)
        self.assertEqual(OrderItem.objects.count(), winners)

    # ── the last remaining use, two different users ────────────────────────

    def test_two_users_racing_for_the_last_use_only_one_wins(self):
        coupon = make_saved_coupon(max_uses=3, uses_per_user=1)
        self.prior_redemptions(coupon, 2)  # 2 of 3 used: one use left
        users = self.build_racers(2)
        self.attach_coupon(users, coupon)

        results = _run_concurrently(users, valid_payload())

        self.assert_limit_held(results, coupon, users, winners=1, max_uses=3)

    def test_two_users_racing_for_the_last_use_with_the_window_held_open(self):
        coupon = make_saved_coupon(max_uses=3, uses_per_user=1)
        self.prior_redemptions(coupon, 2)
        users = self.build_racers(2)
        self.attach_coupon(users, coupon)

        with _widen_race_window(parties=2):
            results = _run_concurrently(users, valid_payload())

        self.assert_limit_held(results, coupon, users, winners=1, max_uses=3)

    # ── more racers than uses ──────────────────────────────────────────────

    def test_four_users_racing_for_two_remaining_uses_only_two_win(self):
        coupon = make_saved_coupon(max_uses=3, uses_per_user=1)
        self.prior_redemptions(coupon, 1)  # 1 of 3 used: two uses left
        users = self.build_racers(4)
        self.attach_coupon(users, coupon)

        with _widen_race_window(parties=4):
            results = _run_concurrently(users, valid_payload())

        self.assert_limit_held(results, coupon, users, winners=2, max_uses=3)

    # ── nothing left at all ────────────────────────────────────────────────

    def test_racing_for_an_already_exhausted_coupon_nobody_wins(self):
        coupon = make_saved_coupon(max_uses=1)
        self.prior_redemptions(coupon, 1)
        users = self.build_racers(2)
        self.attach_coupon(users, coupon)

        results = _run_concurrently(users, valid_payload())

        self.assert_limit_held(results, coupon, users, winners=0, max_uses=1)


def make_variant_stock(user):
    """Current stock of the single variant in `user`'s cart."""
    item = user.cart.items.select_related("variant").get()
    item.variant.refresh_from_db()
    return item.variant.stock
