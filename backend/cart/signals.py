"""
Keep Cart.updated_at meaning "last activity".

Cart.updated_at is auto_now, which only fires when the Cart row itself is
saved — adding, changing or removing a CartItem never saved the cart. The
abandoned-cart task treats updated_at as "idle since", so item changes must
bump it, or an active shopper with an old cart would be messaged as if they
had abandoned it.

A queryset .update() is used on purpose: it bumps the timestamp in one query
without calling Cart.save() (no recursion, no other signals, and it leaves
abandonment_notified_at alone — only a NEW item clears that, see CartView.post).
"""

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import Cart, CartItem


@receiver([post_save, post_delete], sender=CartItem)
def touch_cart_on_item_change(sender, instance, **kwargs):
    Cart.objects.filter(pk=instance.cart_id).update(updated_at=timezone.now())
