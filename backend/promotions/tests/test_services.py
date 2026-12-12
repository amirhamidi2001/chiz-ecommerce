from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.utils import timezone

from promotions.models import Coupon
from promotions.services import CouponLine, CouponValidationResult, validate_coupon

from .factories import (
    make_cart,
    make_category,
    make_completed_redemption,
    make_in_progress_redemption,
    make_priced_cart,
    make_saved_coupon,
    make_user,
    make_variant,
)

SUBTOTAL = 1_000_000


class ValidateCouponTestBase(TestCase):
    def setUp(self):
        self.user = make_user()
        # Default cart: one item, subtotal SUBTOTAL (1,000,000 Rial).
        self.cart = make_priced_cart(self.user, SUBTOTAL)

    def cart_of(self, amount):
        """Rebuild the user's cart as a single item worth exactly `amount`."""
        return make_priced_cart(self.user, amount)


class RejectionTests(ValidateCouponTestBase):
    def assertRejected(self, result, error):
        self.assertIsInstance(result, CouponValidationResult)
        self.assertFalse(result.valid)
        self.assertEqual(result.error, error)
        self.assertEqual(result.discount_amount, 0)
        self.assertIsNone(result.coupon)

    def test_nonexistent_code(self):
        result = validate_coupon("NOPE", self.user, self.cart)
        self.assertRejected(result, "Invalid coupon code.")

    def test_inactive_coupon(self):
        make_saved_coupon(is_active=False)
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertRejected(result, "This coupon is no longer active.")

    def test_not_yet_valid(self):
        now = timezone.now()
        make_saved_coupon(
            valid_from=now + timedelta(days=1), valid_until=now + timedelta(days=10)
        )
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertRejected(result, "This coupon is not yet valid.")

    def test_expired(self):
        now = timezone.now()
        make_saved_coupon(
            valid_from=now - timedelta(days=10), valid_until=now - timedelta(days=1)
        )
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertRejected(result, "This coupon has expired.")

    def test_subtotal_below_min_order_amount(self):
        make_saved_coupon(min_order_amount=1_500_000)
        result = validate_coupon("SUMMER20", self.user, self.cart_of(1_499_900))
        self.assertRejected(
            result, "This coupon requires a minimum order of 150,000 Toman."
        )

    def test_subtotal_exactly_at_min_order_amount_is_accepted(self):
        make_saved_coupon(min_order_amount=1_500_000)
        result = validate_coupon("SUMMER20", self.user, self.cart_of(1_500_000))
        self.assertTrue(result.valid)

    def test_max_uses_reached_by_completed_redemptions(self):
        coupon = make_saved_coupon(max_uses=2, uses_per_user=5)
        make_completed_redemption(coupon, self.user)
        make_completed_redemption(coupon, make_user(email="other@example.com"))
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertRejected(result, "This coupon has reached its usage limit.")

    def test_in_progress_redemptions_do_not_count_toward_max_uses(self):
        coupon = make_saved_coupon(max_uses=1)
        make_in_progress_redemption(coupon, make_user(email="other@example.com"))
        make_in_progress_redemption(coupon, make_user(email="third@example.com"))
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertTrue(result.valid)

    def test_max_uses_none_means_unlimited(self):
        coupon = make_saved_coupon(max_uses=None, uses_per_user=100)
        for _ in range(3):
            make_completed_redemption(coupon, self.user)
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertTrue(result.valid)

    def test_user_none_requires_login(self):
        make_saved_coupon()
        result = validate_coupon("SUMMER20", None, self.cart)
        self.assertRejected(result, "Please log in to use a coupon code.")

    def test_anonymous_user_requires_login(self):
        make_saved_coupon()
        result = validate_coupon("SUMMER20", AnonymousUser(), self.cart)
        self.assertRejected(result, "Please log in to use a coupon code.")

    def test_uses_per_user_reached(self):
        coupon = make_saved_coupon(uses_per_user=1)
        make_completed_redemption(coupon, self.user)
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertRejected(result, "You have already used this coupon.")

    def test_a_different_user_can_still_use_the_coupon(self):
        coupon = make_saved_coupon(uses_per_user=1)
        make_completed_redemption(coupon, self.user)
        other = make_user(email="other@example.com")
        result = validate_coupon("SUMMER20", other, self.cart)
        self.assertTrue(result.valid)

    def test_in_progress_redemption_does_not_consume_users_single_use(self):
        coupon = make_saved_coupon(uses_per_user=1)
        make_in_progress_redemption(coupon, self.user)
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertTrue(result.valid)


class SuccessTests(ValidateCouponTestBase):
    def test_success_returns_coupon_and_empty_error(self):
        coupon = make_saved_coupon()
        result = validate_coupon("SUMMER20", self.user, self.cart)
        self.assertTrue(result.valid)
        self.assertEqual(result.coupon, coupon)
        self.assertEqual(result.error, "")

    def test_code_lookup_is_case_and_whitespace_insensitive(self):
        make_saved_coupon(code="SUMMER20")
        result = validate_coupon("  summer20 ", self.user, self.cart)
        self.assertTrue(result.valid)

    def test_percent_discount_is_rounded_to_a_whole_toman_ties_up(self):
        make_saved_coupon(
            discount_type=Coupon.DiscountType.PERCENT, percent_off=Decimal("15.00")
        )
        # 999,900 Rial * 15% = 149,985 Rial = 14,998.5 Toman, an exact tie ->
        # ROUND_HALF_UP gives 14,999 Toman = 149,990 Rial (HALF_EVEN would
        # give 149,980).
        result = validate_coupon("SUMMER20", self.user, self.cart_of(999_900))
        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 149_990)
        # a plain int, and a whole number of Toman — nothing left to round at display
        self.assertIs(type(result.discount_amount), int)
        self.assertEqual(result.discount_amount % 10, 0)

    def test_percent_discount_rounds_down_when_below_half_a_toman(self):
        make_saved_coupon(
            discount_type=Coupon.DiscountType.PERCENT, percent_off=Decimal("10.00")
        )
        # 333,330 Rial * 10% = 33,333 Rial = 3,333.3 Toman -> 3,333 Toman
        result = validate_coupon("SUMMER20", self.user, self.cart_of(333_330))
        self.assertEqual(result.discount_amount, 33_330)

    def test_fixed_discount_below_subtotal(self):
        make_saved_coupon(discount_type=Coupon.DiscountType.FIXED, fixed_amount=100_000)
        result = validate_coupon("SUMMER20", self.user, self.cart_of(1_000_000))
        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 100_000)

    def test_fixed_discount_is_capped_at_subtotal(self):
        make_saved_coupon(discount_type=Coupon.DiscountType.FIXED, fixed_amount=500_000)
        result = validate_coupon("SUMMER20", self.user, self.cart_of(200_000))
        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 200_000)


class RestrictedCouponTests(TestCase):
    """
    Category / product restrictions (Task 9.1.1.7).

    Shared cart (total 1,300,000 Rial):
        serum     (Skincare)  200,000 x 1 = 200,000
        cleanser  (Skincare)  300,000 x 2 = 600,000   -> Skincare subtotal 800,000
        lipstick  (Makeup)    500,000 x 1 = 500,000
    """

    def setUp(self):
        self.user = make_user()
        self.skincare = make_category("Skincare")
        self.makeup = make_category("Makeup")
        self.haircare = make_category("Haircare")
        self.serum = make_variant(200_000, self.skincare, name="Serum")
        self.cleanser = make_variant(300_000, self.skincare, name="Cleanser")
        self.lipstick = make_variant(500_000, self.makeup, name="Lipstick")
        self.cart = make_cart(
            self.user, (self.serum, 1), (self.cleanser, 2), (self.lipstick, 1)
        )

    def percent_coupon(self, value="20.00", **overrides):
        return make_saved_coupon(
            discount_type=Coupon.DiscountType.PERCENT,
            percent_off=Decimal(value),
            **overrides,
        )

    def validate(self, **kwargs):
        return validate_coupon("SUMMER20", self.user, self.cart, **kwargs)

    # 1. Regression: no restriction still discounts the full cart.
    def test_unrestricted_coupon_discounts_the_full_cart(self):
        self.percent_coupon()
        result = self.validate()
        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 260_000)  # 20% of 1,300,000

    # 2. Category restriction: only matching items count (mixed cart).
    def test_category_restricted_coupon_discounts_only_matching_items(self):
        coupon = self.percent_coupon()
        coupon.categories.add(self.skincare)

        result = self.validate()

        self.assertTrue(result.valid)
        # 20% of the Skincare items (200,000 + 600,000 = 800,000), NOT of 1,300,000.
        self.assertEqual(result.discount_amount, 160_000)

    # 3. Category the cart has nothing in.
    def test_category_with_no_items_in_cart_is_rejected(self):
        coupon = self.percent_coupon()
        coupon.categories.add(self.haircare)

        result = self.validate()

        self.assertFalse(result.valid)
        self.assertEqual(
            result.error, "This coupon does not apply to any items in your cart."
        )
        self.assertIsNone(result.coupon)
        self.assertEqual(result.discount_amount, 0)

    # 4. Product restriction, independent of the category path.
    def test_product_restricted_coupon_discounts_only_those_products(self):
        coupon = self.percent_coupon()
        coupon.products.add(self.lipstick.product)  # no categories set

        result = self.validate()

        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 100_000)  # 20% of 500,000

    def test_product_restriction_with_product_not_in_cart_is_rejected(self):
        other = make_variant(990_000, self.haircare, name="Shampoo")
        coupon = self.percent_coupon()
        coupon.products.add(other.product)

        result = self.validate()

        self.assertFalse(result.valid)
        self.assertEqual(
            result.error, "This coupon does not apply to any items in your cart."
        )

    # 5. Both restrictions: an item matching EITHER is eligible.
    def test_category_and_product_restrictions_are_a_union(self):
        coupon = self.percent_coupon()
        coupon.categories.add(self.skincare)  # serum + cleanser = 800,000
        coupon.products.add(self.lipstick.product)  # + 500,000 (via product)

        result = self.validate()

        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 260_000)  # 20% of 1,300,000

    def test_item_matching_both_restrictions_is_counted_once(self):
        coupon = self.percent_coupon()
        coupon.categories.add(self.skincare)  # includes the serum
        coupon.products.add(self.serum.product)  # ...which is also listed here

        result = self.validate()

        # Skincare only (800,000); the serum is not double-counted.
        self.assertEqual(result.discount_amount, 160_000)

    # ── Amount rules apply to the ELIGIBLE portion ───────────────────────────
    def test_fixed_discount_is_capped_at_the_eligible_subtotal(self):
        coupon = make_saved_coupon(
            discount_type=Coupon.DiscountType.FIXED, fixed_amount=1_000_000
        )
        coupon.categories.add(self.skincare)  # eligible 800,000 of a 1,300,000 cart

        result = self.validate()

        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 800_000)

    def test_min_order_amount_is_checked_against_the_eligible_subtotal(self):
        # Whole cart (1,300,000) clears the 1,000,000 minimum; Skincare (800,000) doesn't.
        coupon = self.percent_coupon(min_order_amount=1_000_000)
        coupon.categories.add(self.skincare)

        result = self.validate()

        self.assertFalse(result.valid)
        self.assertEqual(
            result.error,
            "This coupon requires a minimum eligible order of 100,000 Toman.",
        )

    def test_min_order_amount_met_by_the_eligible_subtotal_is_accepted(self):
        coupon = self.percent_coupon(min_order_amount=800_000)
        coupon.categories.add(self.skincare)
        self.assertTrue(self.validate().valid)

    def test_unrestricted_min_order_message_keeps_the_plain_wording(self):
        self.percent_coupon(min_order_amount=5_000_000)
        result = self.validate()
        self.assertEqual(
            result.error, "This coupon requires a minimum order of 500,000 Toman."
        )

    # ── Matching semantics worth pinning down ───────────────────────────────
    def test_category_match_is_exact_and_does_not_include_subcategories(self):
        beauty = make_category("Beauty")
        eyes = make_category("Eyes", parent=beauty)
        mascara = make_variant(150_000, eyes, name="Mascara")
        self.cart = make_cart(self.user, (mascara, 1))
        coupon = self.percent_coupon()
        coupon.categories.add(beauty)  # parent only

        result = self.validate()

        self.assertFalse(result.valid)
        self.assertEqual(
            result.error, "This coupon does not apply to any items in your cart."
        )
        # Selecting the sub-category as well makes it eligible.
        coupon.categories.add(eyes)
        self.assertEqual(self.validate().discount_amount, 30_000)

    def test_uncategorised_product_matches_by_product_only(self):
        loose = make_variant(400_000, None, name="Gift Card")
        self.cart = make_cart(self.user, (loose, 1))

        by_category = self.percent_coupon(code="BYCAT")
        by_category.categories.add(self.skincare)
        by_product = self.percent_coupon(code="BYPROD")
        by_product.products.add(loose.product)

        self.assertFalse(validate_coupon("BYCAT", self.user, self.cart).valid)
        result = validate_coupon("BYPROD", self.user, self.cart)
        self.assertTrue(result.valid)
        self.assertEqual(result.discount_amount, 80_000)

    # ── `lines` override (used by checkout's locked price snapshot) ─────────
    def test_explicit_lines_are_used_instead_of_the_carts_contents(self):
        self.percent_coupon()
        lines = [
            CouponLine(
                product_id=self.serum.product_id,
                category_id=self.skincare.pk,
                amount=400_000,
            )
        ]

        result = self.validate(lines=lines)

        self.assertEqual(result.discount_amount, 80_000)  # 20% of 400,000

    def test_explicit_lines_are_filtered_by_the_restrictions_too(self):
        coupon = self.percent_coupon()
        coupon.categories.add(self.skincare)
        lines = [
            CouponLine(
                product_id=self.serum.product_id,
                category_id=self.skincare.pk,
                amount=400_000,
            ),
            CouponLine(
                product_id=self.lipstick.product_id,
                category_id=self.makeup.pk,
                amount=5_000_000,
            ),
        ]

        result = self.validate(lines=lines)

        self.assertEqual(result.discount_amount, 80_000)

    def test_empty_cart_is_rejected_as_not_applicable(self):
        self.percent_coupon()
        self.cart = make_cart(self.user)  # no items

        result = self.validate()

        self.assertFalse(result.valid)
        self.assertEqual(
            result.error, "This coupon does not apply to any items in your cart."
        )
