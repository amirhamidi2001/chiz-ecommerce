from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db.models import Exists, OuterRef
from django.utils import timezone


@shared_task
def send_abandoned_cart_recovery_notifications():
    """
    Email a recovery nudge for carts that have sat idle past
    ``ABANDONED_CART_THRESHOLD_HOURS`` with items still in them.

    Scope decisions (deliberate, not omissions):

    * Authenticated users only. A guest cart is keyed to a browser session and
      has no durable contact detail to reach once that session expires — the
      same reason coupons (Epic 9) and price-drop alerts are authenticated-only.
    * Gated on ``Profile.promotions``. This is a marketing message, not a
      transactional one, so it reuses the existing marketing preference that
      notify() applies to back-in-stock / price-drop (ABANDONED_CART is in
      notifications.services.PROMOTION_EVENTS) rather than adding a new flag.
    * Once per abandonment. ``abandonment_notified_at`` is set when we notify
      and cleared only when a NEW item is added (CartView.post, cart merge), so
      a quantity change never re-arms it but genuinely new interest does.

    "Idle" is ``Cart.updated_at``, which cart/signals.py bumps on every item
    change — not just on saves of the cart row itself.
    """
    from notifications.models import NotificationTemplate
    from notifications.services import notify

    from .models import Cart, CartItem

    now = timezone.now()
    threshold = now - timedelta(hours=settings.ABANDONED_CART_THRESHOLD_HOURS)

    candidates = (
        Cart.objects.filter(
            Exists(CartItem.objects.filter(cart=OuterRef("pk"))),  # has an item
            user__isnull=False,  # guest carts: see docstring
            user__is_active=True,
            user__profile__promotions=True,
            updated_at__lt=threshold,
            abandonment_notified_at__isnull=True,
        )
        .select_related("user", "user__profile")
        .order_by("pk")
    )

    sent_count = 0
    for cart in candidates:
        user = cart.user
        # The only channel for this event is email. A phone-only account
        # (User.email is nullable) has nowhere to receive it; leave the cart
        # un-marked so it is picked up if an email is added later.
        if not user.email:
            continue

        # Claim the cart before sending, re-checking the conditions in the
        # UPDATE itself. This makes overlapping runs (or a shopper touching
        # the cart after the candidate query) unable to double-send: only the
        # run whose UPDATE matches a row goes on to notify. .update() does not
        # fire auto_now, so the claim does not count as cart activity.
        claimed = Cart.objects.filter(
            pk=cart.pk,
            updated_at__lt=threshold,
            abandonment_notified_at__isnull=True,
        ).update(abandonment_notified_at=now)
        if not claimed:
            continue

        notify(
            user,
            NotificationTemplate.Event.ABANDONED_CART,
            {
                # customer_name (first name, else «مشتری») is added by notify().
                "item_count": cart.items.count(),
                "cart_url": f"{settings.FRONTEND_URL}/cart",
            },
        )
        sent_count += 1

    return f"Sent {sent_count} abandoned-cart recovery notification(s)."
