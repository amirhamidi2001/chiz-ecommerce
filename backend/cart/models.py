from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class Cart(models.Model):
    """
    One cart per authenticated user, OR one cart per anonymous session —
    never both, never neither (enforced by the CheckConstraint below).
    Anonymous session-based carts are schema groundwork only as of this
    task; cart/views.py's get_or_create_cart() still only creates
    user-owned carts (that's Task 5.1.1.2's job).
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cart",
        null=True,
        blank=True,
    )
    session_key = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
    )
    # Coupon currently applied to this cart (Task 9.1.1.5 — added here as a
    # prerequisite; Task 9.1.1.6's apply/remove endpoints set and clear it).
    # This is only a pointer: it is RE-VALIDATED at checkout and never
    # trusted as proof the coupon is still usable. SET_NULL so deleting a
    # coupon just detaches it from carts.
    coupon = models.ForeignKey(
        "promotions.Coupon",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="carts",
    )
    # When the abandoned-cart recovery notification was last sent for this
    # cart (cart.tasks). NULL = not notified for the current abandonment.
    # Cleared when a NEW item is added, so a genuinely new abandonment can be
    # notified again, but the same one never is.
    abandonment_notified_at = models.DateTimeField(null=True, blank=True)
    # "Last activity". auto_now only fires when the cart row itself is saved,
    # so cart/signals.py also bumps it on every CartItem change; without that
    # a shopper actively editing an old cart would look idle.
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = _("Cart")
        verbose_name_plural = _("Carts")
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(user__isnull=False, session_key__isnull=True)
                    | models.Q(user__isnull=True, session_key__isnull=False)
                ),
                name="cart_has_exactly_one_owner",
            )
        ]

    def __str__(self):
        owner = self.user.email if self.user_id else f"session {self.session_key}"
        return f"Cart of {owner}"

    @property
    def subtotal(self):
        """Sum of all item subtotals."""
        return sum(item.subtotal for item in self.items.all())

    def clear(self):
        """
        Empty the cart: delete every item AND detach any applied coupon, so
        a stale coupon reference can't linger on an empty cart. Used by
        every path that clears a cart (confirmed payment success, the
        "clear cart" endpoint).
        """
        self.items.all().delete()
        if self.coupon_id is not None:
            self.coupon = None
            self.save(update_fields=["coupon", "updated_at"])

    @property
    def total_items(self):
        """Total number of individual units in the cart."""
        return sum(item.quantity for item in self.items.all())


class CartItem(models.Model):
    """A single product line inside a cart."""

    cart = models.ForeignKey(
        Cart,
        on_delete=models.CASCADE,
        related_name="items",
    )
    variant = models.ForeignKey(
        "shop.ProductVariant",
        on_delete=models.CASCADE,
        related_name="cart_items",
    )
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
    )
    added_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("cart", "variant")
        ordering = ["-added_at"]
        verbose_name = _("Cart Item")
        verbose_name_plural = _("Cart Items")

    def __str__(self):
        variant_detail = (
            self.variant.color.name if self.variant.color_id else self.variant.sku
        )
        return f"{self.quantity}× {self.variant.product.name} ({variant_detail}) in {self.cart}"

    @property
    def unit_price(self):
        """Return the specific variant's price."""
        return self.variant.price

    @property
    def subtotal(self):
        if self.unit_price is None or self.quantity is None:
            return 0
        return self.unit_price * self.quantity


class CartAddEvent(models.Model):
    """
    One row per "something was added to this cart", for the admin conversion funnel.

    CartItem cannot answer "which carts had activity in this window": Cart.clear()
    deletes the items once payment succeeds, so every buyer would vanish from the
    count. Rows here are never removed by clearing or editing a cart.
    """

    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name="add_events")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("Cart add event")
        verbose_name_plural = _("Cart add events")
