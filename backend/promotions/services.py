import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from core.money import percent_of, rial_to_toman

from .models import Coupon, CouponRedemption


@dataclass
class CouponValidationResult:
    valid: bool
    coupon: Coupon | None = None
    discount_amount: int = 0  # Rial
    error: str = ""


@dataclass(frozen=True)
class CouponLine:
    """
    One priced line of a cart, reduced to what coupon eligibility needs:
    which product / category it belongs to and its line amount
    (unit price x quantity).
    """

    product_id: int | None
    category_id: int | None
    amount: int  # Rial


def cart_lines(cart) -> list[CouponLine]:
    """Build CouponLines from the cart's current items (live prices)."""
    return [
        CouponLine(
            product_id=item.variant.product_id,
            category_id=item.variant.product.category_id,
            amount=item.subtotal,
        )
        for item in cart.items.select_related("variant__product")
    ]


def validate_coupon(
    code: str, user, cart, *, lines: list[CouponLine] | None = None
) -> CouponValidationResult:
    """
    Check `code` against every Coupon constraint for `user` and `cart`.

    Returns a CouponValidationResult: valid=True with the coupon and the
    computed discount_amount, or valid=False with a specific `error`.

    Restrictions: if the coupon has categories and/or products set, only
    cart lines whose product is in `products` OR whose product's category
    is in `categories` are eligible, and the discount and
    min_order_amount are evaluated against the ELIGIBLE subtotal only.
    Category matching is exact — sub-categories are not included
    implicitly. With no restrictions, every line is eligible.

    `lines` is for checkout: order creation prices every item once, from
    the locked variant rows, and derives the whole order from that single
    snapshot. It passes that same snapshot here so the discount can't
    disagree with Order.subtotal because of a second, independent read of
    prices or cart items. Everywhere else leave it None and the lines are
    read from `cart`.

    Design notes:
    - Only COMPLETED redemptions (order__isnull=False) count toward
      max_uses / uses_per_user. An "applied to cart but never checked out"
      redemption row must not permanently consume a use.
    - Coupon redemption is authenticated-only (decision recorded on
      CouponRedemption, Task 9.1.1.3): uses_per_user has no meaning for an
      anonymous user, so guests are rejected here rather than given a
      limit that is trivially bypassable. This is the FIRST check, so a
      guest's answer never depends on whether the code exists or what state
      it is in (see the comment at the check).
    - Fixed-amount discounts are capped at the eligible subtotal so a
      coupon can never discount more than the items it applies to.
    - This is a read-only pre-check and is NOT sufficient on its own to
      enforce the usage limits under concurrency: two checkouts can both
      pass this check before either records its redemption. The code that
      creates the completed redemption (order creation) locks the Coupon
      row (select_for_update) and re-runs this validation inside the same
      transaction.
    """
    # Authentication is checked FIRST, before the code is even looked up. The
    # cart endpoint is AllowAny (so guests get this message instead of a bare
    # 401), which makes this function reachable by anonymous callers: if it
    # first said "invalid" / "expired" / "usage limit reached" and only then
    # "log in", a guest could tell live codes from dead ones, and learn each
    # one's state, without an account. Every code gets the same answer.
    if user is None or not user.is_authenticated:
        return CouponValidationResult(
            valid=False, error=_("Please log in to use a coupon code.")
        )

    try:
        coupon = Coupon.objects.get(code=code.upper().strip())
    except Coupon.DoesNotExist:
        return CouponValidationResult(valid=False, error=_("Invalid coupon code."))

    # Campaign templates (welcome / referral reward) only hold the discount
    # settings that personal coupons are cloned from; they are not redeemable.
    # A personal coupon is redeemable only by the user it was issued to. Both
    # get the SAME answer as an unknown code, so a leaked or guessed personal
    # code reveals nothing about whose it is or that it exists.
    if coupon.is_welcome_coupon or coupon.is_referral_reward_coupon:
        return CouponValidationResult(valid=False, error=_("Invalid coupon code."))
    if coupon.is_personal and coupon.assigned_user_id != user.id:
        return CouponValidationResult(valid=False, error=_("Invalid coupon code."))

    if not coupon.is_active:
        return CouponValidationResult(
            valid=False, error=_("This coupon is no longer active.")
        )

    now = timezone.now()
    if now < coupon.valid_from:
        return CouponValidationResult(
            valid=False, error=_("This coupon is not yet valid.")
        )
    if now > coupon.valid_until:
        return CouponValidationResult(valid=False, error=_("This coupon has expired."))

    if coupon.max_uses is not None:
        total_redemptions = CouponRedemption.objects.filter(
            coupon=coupon, order__isnull=False
        ).count()
        if total_redemptions >= coupon.max_uses:
            return CouponValidationResult(
                valid=False, error=_("This coupon has reached its usage limit.")
            )

    user_redemptions = CouponRedemption.objects.filter(
        coupon=coupon, user=user, order__isnull=False
    ).count()
    if user_redemptions >= coupon.uses_per_user:
        return CouponValidationResult(
            valid=False, error=_("You have already used this coupon.")
        )

    # ── Eligible portion of the cart ─────────────────────────────────────
    if lines is None:
        lines = cart_lines(cart)

    category_ids = set(coupon.categories.values_list("pk", flat=True))
    product_ids = set(coupon.products.values_list("pk", flat=True))
    restricted = bool(category_ids or product_ids)

    # `or` (not `and`): a line matching EITHER restriction is eligible, and
    # a line matching both is still counted once.
    eligible_subtotal = sum(
        (
            line.amount
            for line in lines
            if not restricted
            or line.product_id in product_ids
            or line.category_id in category_ids
        ),
        0,
    )

    if eligible_subtotal == 0:
        return CouponValidationResult(
            valid=False,
            error=_("This coupon does not apply to any items in your cart."),
        )

    if eligible_subtotal < coupon.min_order_amount:
        # "eligible" only means something to the customer when the coupon
        # is actually restricted.
        # Two complete messages rather than one sentence assembled from
        # translated fragments — word order differs between languages.
        if restricted:
            message = _(
                "This coupon requires a minimum eligible order of %(amount)s Toman."
            )
        else:
            message = _("This coupon requires a minimum order of %(amount)s Toman.")
        return CouponValidationResult(
            valid=False,
            # Customers read Toman (ADR 0001 §6); the stored unit is Rial.
            error=message % {"amount": f"{rial_to_toman(coupon.min_order_amount):,}"},
        )

    if coupon.discount_type == Coupon.DiscountType.PERCENT:
        # Rounded ONCE to a whole Toman (ADR 0001 I-3); a percentage of an
        # eligible subtotal can never exceed that subtotal, which is itself a
        # whole-Toman amount, so no clamp is needed here.
        discount_amount = percent_of(eligible_subtotal, coupon.percent_off)
    else:
        # Never discount more than the eligible items themselves.
        discount_amount = min(coupon.fixed_amount, eligible_subtotal)

    return CouponValidationResult(
        valid=True, coupon=coupon, discount_amount=discount_amount
    )


# ─── Personal (per-user) coupons cloned from an admin-configured template ──────

WELCOME_COUPON_PREFIX = "WELCOME"
REFERRAL_REWARD_COUPON_PREFIX = "REFERRAL"
_CODE_ATTEMPTS = 5


def _issue_personal_coupon(user, *, template_flag: str, prefix: str):
    """
    Clone the active template coupon flagged `template_flag` into a brand-new
    coupon that only `user` can redeem, once, within
    settings.PERSONAL_COUPON_VALID_DAYS.

    The discount, minimum order and category/product scope are copied from the
    template, so a template limited to certain categories yields personal
    coupons limited to the same ones. Returns None, without raising, when no
    active template is configured: a campaign that isn't set up must not break
    the flow (signup) that triggers it.
    """
    template = Coupon.objects.filter(**{template_flag: True, "is_active": True}).first()
    if template is None:
        return None

    now = timezone.now()
    for _attempt in range(_CODE_ATTEMPTS):
        code = f"{prefix}-{secrets.token_hex(4).upper()}"
        try:
            # Savepoint, so a (vanishingly rare) code collision doesn't poison
            # a surrounding transaction.
            with transaction.atomic():
                coupon = Coupon.objects.create(
                    code=code,
                    discount_type=template.discount_type,
                    percent_off=template.percent_off,
                    fixed_amount=template.fixed_amount,
                    min_order_amount=template.min_order_amount,
                    max_uses=1,
                    uses_per_user=1,
                    valid_from=now,
                    valid_until=now
                    + timedelta(days=settings.PERSONAL_COUPON_VALID_DAYS),
                    is_active=True,
                    is_personal=True,
                    assigned_user=user,
                )
                coupon.categories.set(template.categories.all())
                coupon.products.set(template.products.all())
            return coupon
        except IntegrityError:
            continue
    return None


def issue_welcome_coupon(user):
    """Unique single-use welcome coupon for `user`, or None if no template is set."""
    return _issue_personal_coupon(
        user, template_flag="is_welcome_coupon", prefix=WELCOME_COUPON_PREFIX
    )


def issue_referral_reward_coupon(user):
    """Unique single-use referral reward for `user`, or None if no template is set."""
    return _issue_personal_coupon(
        user,
        template_flag="is_referral_reward_coupon",
        prefix=REFERRAL_REWARD_COUPON_PREFIX,
    )
