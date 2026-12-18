from django.utils import timezone

from accounts.models import NewsletterSubscriber


def reconcile_newsletter_subscription(user):
    """
    Link a guest newsletter subscription to the account that has just been
    registered with the same email, and carry the preference onto
    ``user.profile.newsletter``.

    ``Profile.newsletter`` defaults to True, so for an ACTIVE subscriber the
    flag is simply confirmed. For a subscriber who had explicitly unsubscribed
    it is set to False — otherwise registering would silently undo their
    opt-out. The row is linked either way so it is never left orphaned.

    Returns the linked NewsletterSubscriber, or None if there was none.
    """
    if not user.email:
        return None

    subscriber = NewsletterSubscriber.objects.filter(
        email__iexact=user.email, user__isnull=True
    ).first()
    if subscriber is None:
        return None

    subscriber.user = user
    subscriber.save(update_fields=["user"])

    profile = user.profile
    profile.newsletter = subscriber.is_active
    profile.save(update_fields=["newsletter"])
    return subscriber


def mark_unsubscribed(email):
    """Stamp ``unsubscribed_at`` on every still-active row for ``email``."""
    return NewsletterSubscriber.objects.filter(
        email__iexact=email, unsubscribed_at__isnull=True
    ).update(unsubscribed_at=timezone.now())
