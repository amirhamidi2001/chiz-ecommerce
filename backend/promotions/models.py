from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.fields import RialField, whole_toman_constraint


class Coupon(models.Model):
    class DiscountType(models.TextChoices):
        PERCENT = "percent", _("Percentage")
        FIXED = "fixed", _("Fixed Amount")

    code = models.CharField(max_length=32, unique=True, db_index=True)
    discount_type = models.CharField(max_length=10, choices=DiscountType.choices)
    # Percentage and fixed amount live in SEPARATE columns (ADR 0001 §7.3): a
    # single column cannot be both an integer Rial amount and a 2-decimal
    # percentage without bringing back the unit ambiguity the ADR removes.
    percent_off = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(Decimal("0.01")),
            MaxValueValidator(Decimal("100")),
        ],
        help_text=_("Percentage (0.01-100); used only when discount_type=percent."),
    )
    fixed_amount = RialField(
        null=True,
        blank=True,
        help_text=_(
            "Fixed discount in Rial (a multiple of 10); used only when "
            "discount_type=fixed."
        ),
    )
    min_order_amount = RialField(
        default=0,
        help_text=_(
            "Cart subtotal must be at least this amount for the coupon to apply."
        ),
    )
    max_uses = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            _(
                "Total number of times this coupon can be redeemed across all "
                "users. Leave blank for unlimited."
            )
        ),
    )
    uses_per_user = models.PositiveIntegerField(
        default=1,
        help_text=_("Maximum number of times a single user can redeem this coupon."),
    )
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    # Optional scope restriction (Task 9.1.1.7). With neither set, the coupon
    # applies cart-wide; with either/both set, only items matching ANY of
    # them are eligible (category OR product).
    categories = models.ManyToManyField(
        "shop.Category",
        blank=True,
        help_text=(
            _(
                "If set, this coupon only applies to items in these categories. "
                "Leave empty to apply to all categories. Matching is exact: a "
                "product in a sub-category does NOT match its parent category, "
                "so select the sub-categories you want as well."
            )
        ),
    )
    products = models.ManyToManyField(
        "shop.Product",
        blank=True,
        help_text=(
            _(
                "If set, this coupon only applies to these specific products. "
                "Leave empty (with no category restriction either) to apply "
                "cart-wide."
            )
        ),
    )
    # ── Campaign templates & personal coupons ─────────────────────────────
    # A template coupon is configuration, not something to redeem: its discount
    # parameters are cloned into a fresh single-use PERSONAL coupon for each
    # user (promotions.services.issue_*_coupon). Templates are therefore never
    # accepted at checkout themselves (validate_coupon).
    is_welcome_coupon = models.BooleanField(
        default=False,
        help_text=_(
            "Template for the welcome coupon: its discount settings are copied into "
            "a unique, single-use coupon issued to every new user at signup. "
            "Only one coupon may have this flag. The template itself can never be "
            "redeemed."
        ),
    )
    is_referral_reward_coupon = models.BooleanField(
        default=False,
        help_text=_(
            "Template for the referral reward: its discount settings are copied into "
            "a unique, single-use coupon issued to a customer when someone signs up "
            "with their referral code. Only one coupon may have this flag. The "
            "template itself can never be redeemed."
        ),
    )
    # Personal coupons (cloned from a template) belong to exactly one user. The
    # flag is separate from the FK on purpose: if the user is later deleted the
    # FK is nulled, and a coupon that merely looked "unassigned" would become
    # redeemable by anyone. is_personal keeps it unusable instead.
    is_personal = models.BooleanField(
        default=False,
        editable=False,
        help_text=_("Issued to one specific user; only that user can redeem it."),
    )
    assigned_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="personal_coupons",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # clean() gives admins a friendly message, but save() never calls
            # it; these make "at most one template" true under any write path.
            models.UniqueConstraint(
                fields=["is_welcome_coupon"],
                condition=models.Q(is_welcome_coupon=True),
                name="promotions_coupon_single_welcome_template",
            ),
            models.UniqueConstraint(
                fields=["is_referral_reward_coupon"],
                condition=models.Q(is_referral_reward_coupon=True),
                name="promotions_coupon_single_referral_template",
            ),
            whole_toman_constraint("min_order_amount"),
            whole_toman_constraint("fixed_amount"),
            models.CheckConstraint(
                name="promotions_coupon_discount_fields_match_type",
                condition=(
                    models.Q(
                        discount_type="percent",
                        percent_off__gt=0,
                        percent_off__lte=100,
                        fixed_amount__isnull=True,
                    )
                    | models.Q(
                        discount_type="fixed",
                        fixed_amount__gt=0,
                        percent_off__isnull=True,
                    )
                ),
            ),
        ]

    def __str__(self):
        return self.code

    def clean(self):
        super().clean()
        # Normalize here as well as in save(): full_clean() runs clean()
        # BEFORE validate_unique(), so without this an admin-form entry like
        # "summer20" would pass the uniqueness check against an existing
        # "SUMMER20" and then blow up with an IntegrityError in save().
        if self.code:
            self.code = self.code.upper().strip()
        # None-guards: full_clean() still calls clean() when a required field
        # failed clean_fields() and is left unset, so comparing None values
        # here would raise TypeError instead of surfacing the field error.
        if (
            self.valid_from is not None
            and self.valid_until is not None
            and self.valid_until <= self.valid_from
        ):
            raise ValidationError({"valid_until": _("Must be after valid_from.")})
        if self.discount_type == self.DiscountType.PERCENT:
            if self.percent_off is None or not (0 < self.percent_off <= 100):
                raise ValidationError(
                    {"percent_off": _("Percentage discount must be between 0 and 100.")}
                )
            if self.fixed_amount is not None:
                raise ValidationError(
                    {"fixed_amount": _("Must be empty for percentage coupons.")}
                )
        elif self.discount_type == self.DiscountType.FIXED:
            if self.fixed_amount is None or self.fixed_amount <= 0:
                raise ValidationError(
                    {"fixed_amount": _("Fixed discount amount must be greater than 0.")}
                )
            if self.percent_off is not None:
                raise ValidationError(
                    {"percent_off": _("Must be empty for fixed-amount coupons.")}
                )
        if self.is_welcome_coupon and self.is_referral_reward_coupon:
            raise ValidationError(
                _("A coupon cannot be both the welcome and the referral template.")
            )
        # At most one template per campaign: two flagged coupons would leave it
        # ambiguous which one's discount new users get.
        if self.is_welcome_coupon:
            if (
                Coupon.objects.filter(is_welcome_coupon=True)
                .exclude(pk=self.pk)
                .exists()
            ):
                raise ValidationError(
                    {
                        "is_welcome_coupon": _(
                            "Another coupon is already set as the welcome coupon."
                        )
                    }
                )
        if self.is_referral_reward_coupon:
            if (
                Coupon.objects.filter(is_referral_reward_coupon=True)
                .exclude(pk=self.pk)
                .exists()
            ):
                raise ValidationError(
                    {
                        "is_referral_reward_coupon": _(
                            "Another coupon is already set as the referral reward coupon."
                        )
                    }
                )

    def save(self, *args, **kwargs):
        self.code = self.code.upper().strip()
        super().save(*args, **kwargs)


class CouponRedemption(models.Model):
    """
    Record of a coupon being applied to a cart / used on an order. This is
    what makes Coupon.max_uses and Coupon.uses_per_user enforceable, and
    what lets a redemption be traced to (and reversed with) its order.

    DESIGN DECISION — authenticated-only redemption (Task 9.1.1.3):
    coupons may only be applied by authenticated users. The coupon-
    application endpoint (Task 9.1.1.6) must reject anonymous/guest carts.
    Reason: uses_per_user is meaningless without a stable identity — a
    guest could trivially bypass it with another browser or session — and
    we'd rather not ship a limit that is bypassable by design. The
    alternative (guests allowed, only the global max_uses cap applying to
    them) was rejected for that reason.

    Consequence for the schema: because redemption requires a logged-in
    user, `user` is expected to be set on every redemption created through
    the application flow. It is nullable ONLY because of on_delete=SET_NULL
    (a deleted account must not delete the usage history that max_uses
    counting and reporting depend on) — NOT to represent guests. The
    "guest" branch in __str__ therefore only ever shows for such orphaned
    rows.

    LIFECYCLE: `order` is null while the coupon is merely applied to a
    cart (checkout not yet complete) and is set once the order is created.
    A OneToOneField permits any number of NULLs, so many in-progress
    redemptions can coexist, but a given order can carry at most one.
    """

    coupon = models.ForeignKey(
        Coupon, on_delete=models.CASCADE, related_name="redemptions"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="coupon_redemptions",
    )
    order = models.OneToOneField(
        "order.Order",
        on_delete=models.CASCADE,
        related_name="coupon_redemption",
        null=True,
        blank=True,
    )
    discount_amount = RialField(
        help_text=(
            _(
                "Actual currency amount discounted by this redemption "
                "(frozen at redemption time)."
            )
        ),
    )
    redeemed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-redeemed_at"]
        constraints = [whole_toman_constraint("discount_amount")]

    def __str__(self):
        return f"{self.coupon.code} redeemed by {self.user or 'guest'}"


class FlashSale(models.Model):
    """
    A time-boxed, automatically-applied percentage discount on specific
    products. Unlike a Coupon there is no code to enter: while the sale is
    active the discounted price is simply what customers see.

    This model only records WHAT is on sale, for how much, and WHEN. It does
    not itself change any price — resolving a product's effective price from
    its active sale(s) is separate work. Note nothing here prevents two
    active sales covering the same product, so that resolution step must
    define which discount wins.
    """

    name = models.CharField(max_length=200)
    products = models.ManyToManyField("shop.Product", related_name="flash_sales")
    discount_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0.01")),
            MaxValueValidator(Decimal("100")),
        ],
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-starts_at"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        # None-guards: full_clean() still calls clean() when a required
        # date failed clean_fields() and is unset; comparing None would
        # raise TypeError instead of surfacing that field's error.
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and self.ends_at <= self.starts_at
        ):
            raise ValidationError({"ends_at": _("Must be after starts_at.")})

    @property
    def is_currently_active(self):
        """True only while is_active is set AND now is within [starts_at, ends_at]."""
        now = timezone.now()
        return self.is_active and self.starts_at <= now <= self.ends_at
