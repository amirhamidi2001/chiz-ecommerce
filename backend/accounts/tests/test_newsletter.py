"""
Tests for the guest newsletter capture endpoints and their reconciliation with
a later account registration (NewsletterSubscriber, accounts/views.py).

Profile.newsletter itself (and Epic 16's notify() channel selection that reads
it) is deliberately not exercised here — only how this feature reads and writes it.
"""

from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import NewsletterSubscriber
from accounts.throttles import AuthSensitiveRateThrottle

User = get_user_model()

SUBSCRIBE_URL = "/api/auth/newsletter/subscribe/"
UNSUBSCRIBE_URL = "/api/auth/newsletter/unsubscribe/"
REGISTER_URL = "/api/auth/register/"


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    # Throttle history lives in the process-wide LocMemCache.
    cache.clear()
    yield
    cache.clear()


def _register(client, email):
    return client.post(
        REGISTER_URL,
        {
            "email": email,
            "first_name": "New",
            "last_name": "User",
            "password": "SecurePass123!",
        },
        format="json",
    )


@pytest.mark.django_db
class TestSubscribe:
    def test_new_email_creates_a_subscriber_row(self, api_client):
        res = api_client.post(SUBSCRIBE_URL, {"email": "guest@example.com"})

        assert res.status_code == status.HTTP_200_OK
        sub = NewsletterSubscriber.objects.get(email="guest@example.com")
        assert sub.is_active
        assert sub.user is None

    def test_email_is_lowercased_and_trimmed(self, api_client):
        api_client.post(SUBSCRIBE_URL, {"email": "  Guest@Example.COM "})

        assert NewsletterSubscriber.objects.filter(email="guest@example.com").exists()
        assert NewsletterSubscriber.objects.count() == 1

    def test_existing_account_updates_profile_without_creating_a_row(
        self, api_client, user
    ):
        user.profile.newsletter = False
        user.profile.save(update_fields=["newsletter"])

        res = api_client.post(SUBSCRIBE_URL, {"email": user.email})

        assert res.status_code == status.HTTP_200_OK
        user.profile.refresh_from_db()
        assert user.profile.newsletter is True
        assert NewsletterSubscriber.objects.count() == 0

    def test_existing_account_match_ignores_email_case(self, api_client, user):
        user.profile.newsletter = False
        user.profile.save(update_fields=["newsletter"])

        api_client.post(SUBSCRIBE_URL, {"email": user.email.upper()})

        user.profile.refresh_from_db()
        assert user.profile.newsletter is True
        assert NewsletterSubscriber.objects.count() == 0

    def test_response_is_identical_for_new_and_existing_account_emails(
        self, api_client, user
    ):
        """User-enumeration regression: nothing may differ between the cases."""
        new_email = api_client.post(SUBSCRIBE_URL, {"email": "nobody@example.com"})
        has_account = api_client.post(SUBSCRIBE_URL, {"email": user.email})
        resubscribe = api_client.post(SUBSCRIBE_URL, {"email": "nobody@example.com"})

        assert new_email.status_code == has_account.status_code == status.HTTP_200_OK
        assert new_email.data == has_account.data == resubscribe.data
        assert new_email.data == {"detail": "Subscribed."}

    def test_resubscribing_after_unsubscribe_clears_unsubscribed_at(self, api_client):
        sub = NewsletterSubscriber.objects.create(
            email="back@example.com", unsubscribed_at=timezone.now()
        )

        res = api_client.post(SUBSCRIBE_URL, {"email": "back@example.com"})

        assert res.status_code == status.HTTP_200_OK
        sub.refresh_from_db()
        assert sub.unsubscribed_at is None
        assert sub.is_active
        assert NewsletterSubscriber.objects.count() == 1

    def test_subscribing_twice_does_not_duplicate_or_error(self, api_client):
        first = api_client.post(SUBSCRIBE_URL, {"email": "twice@example.com"})
        second = api_client.post(SUBSCRIBE_URL, {"email": "twice@example.com"})

        assert first.status_code == second.status_code == status.HTTP_200_OK
        assert (
            NewsletterSubscriber.objects.filter(email="twice@example.com").count() == 1
        )

    @pytest.mark.parametrize("payload", [{}, {"email": ""}, {"email": "not-an-email"}])
    def test_invalid_email_is_rejected(self, api_client, payload):
        res = api_client.post(SUBSCRIBE_URL, payload)

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert NewsletterSubscriber.objects.count() == 0

    def test_is_rate_limited_with_the_auth_sensitive_throttle(self):
        with patch.object(AuthSensitiveRateThrottle, "rate", "3/min", create=True):
            client = APIClient()
            statuses = [
                client.post(SUBSCRIBE_URL, {"email": f"t{i}@example.com"}).status_code
                for i in range(5)
            ]

        assert statuses[:3] == [status.HTTP_200_OK] * 3
        assert status.HTTP_429_TOO_MANY_REQUESTS in statuses[3:]

    def test_unsubscribe_is_rate_limited_too(self):
        with patch.object(AuthSensitiveRateThrottle, "rate", "3/min", create=True):
            client = APIClient()
            statuses = [
                client.post(UNSUBSCRIBE_URL, {"email": f"t{i}@example.com"}).status_code
                for i in range(5)
            ]

        assert statuses[:3] == [status.HTTP_200_OK] * 3
        assert status.HTTP_429_TOO_MANY_REQUESTS in statuses[3:]


@pytest.mark.django_db
class TestUnsubscribe:
    def test_standalone_subscriber_gets_unsubscribed_at(self, api_client):
        NewsletterSubscriber.objects.create(email="guest@example.com")

        res = api_client.post(UNSUBSCRIBE_URL, {"email": "guest@example.com"})

        assert res.status_code == status.HTTP_200_OK
        sub = NewsletterSubscriber.objects.get(email="guest@example.com")
        assert sub.unsubscribed_at is not None
        assert not sub.is_active

    def test_account_email_turns_profile_newsletter_off(self, api_client, user):
        assert user.profile.newsletter is True

        res = api_client.post(UNSUBSCRIBE_URL, {"email": user.email})

        assert res.status_code == status.HTTP_200_OK
        user.profile.refresh_from_db()
        assert user.profile.newsletter is False
        assert NewsletterSubscriber.objects.count() == 0

    def test_account_linked_row_is_also_stamped_so_it_cannot_outlive_the_account(
        self, api_client, user
    ):
        sub = NewsletterSubscriber.objects.create(email=user.email, user=user)

        api_client.post(UNSUBSCRIBE_URL, {"email": user.email})

        sub.refresh_from_db()
        assert sub.unsubscribed_at is not None

    def test_unsubscribe_keeps_the_original_timestamp_on_repeat(self, api_client):
        stamp = timezone.now() - timezone.timedelta(days=3)
        NewsletterSubscriber.objects.create(
            email="guest@example.com", unsubscribed_at=stamp
        )

        api_client.post(UNSUBSCRIBE_URL, {"email": "guest@example.com"})

        assert NewsletterSubscriber.objects.get().unsubscribed_at == stamp

    def test_unknown_email_gets_the_same_response_and_creates_nothing(
        self, api_client, user
    ):
        known = api_client.post(UNSUBSCRIBE_URL, {"email": user.email})
        unknown = api_client.post(UNSUBSCRIBE_URL, {"email": "ghost@example.com"})

        assert known.status_code == unknown.status_code == status.HTTP_200_OK
        assert known.data == unknown.data
        assert NewsletterSubscriber.objects.count() == 0

    def test_invalid_email_is_rejected(self, api_client):
        res = api_client.post(UNSUBSCRIBE_URL, {"email": "nope"})

        assert res.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestRegistrationReconciliation:
    def test_active_subscriber_is_linked_and_profile_newsletter_is_on(self, api_client):
        sub = NewsletterSubscriber.objects.create(email="guest@example.com")

        res = _register(api_client, "guest@example.com")

        assert res.status_code == status.HTTP_201_CREATED
        user = User.objects.get(email="guest@example.com")
        sub.refresh_from_db()
        assert sub.user == user
        assert user.newsletter_subscription == sub
        assert user.profile.newsletter is True

    def test_active_subscriber_overrides_a_profile_default_of_false(
        self, api_client, monkeypatch
    ):
        """Don't rely on Profile.newsletter's default (True) for the carry-forward."""
        from accounts.models import Profile

        monkeypatch.setattr(Profile._meta.get_field("newsletter"), "default", False)
        NewsletterSubscriber.objects.create(email="guest@example.com")

        _register(api_client, "guest@example.com")

        assert User.objects.get(email="guest@example.com").profile.newsletter is True

    def test_registering_without_a_subscription_creates_no_row(self, api_client):
        res = _register(api_client, "plain@example.com")

        assert res.status_code == status.HTTP_201_CREATED
        assert NewsletterSubscriber.objects.count() == 0

    def test_a_different_subscribers_row_is_left_alone(self, api_client):
        other = NewsletterSubscriber.objects.create(email="other@example.com")

        _register(api_client, "someone@example.com")

        other.refresh_from_db()
        assert other.user is None

    def test_explicit_unsubscribe_is_not_undone_by_registering(self, api_client):
        """Profile.newsletter defaults to True; an earlier opt-out must win."""
        sub = NewsletterSubscriber.objects.create(
            email="optout@example.com", unsubscribed_at=timezone.now()
        )

        _register(api_client, "optout@example.com")

        user = User.objects.get(email="optout@example.com")
        sub.refresh_from_db()
        assert sub.user == user
        assert user.profile.newsletter is False

    def test_full_guest_journey(self, api_client):
        api_client.post(SUBSCRIBE_URL, {"email": "journey@example.com"})
        _register(api_client, "journey@example.com")

        user = User.objects.get(email="journey@example.com")
        assert user.newsletter_subscription.email == "journey@example.com"
        assert user.profile.newsletter is True

        # Now an account: subscribe/unsubscribe go through the Profile.
        api_client.post(UNSUBSCRIBE_URL, {"email": "journey@example.com"})
        user.profile.refresh_from_db()
        assert user.profile.newsletter is False
        assert NewsletterSubscriber.objects.count() == 1


@pytest.mark.django_db
class TestModel:
    def test_str_and_is_active(self):
        sub = NewsletterSubscriber.objects.create(email="a@example.com")
        assert sub.is_active
        assert str(sub) == "a@example.com (active)"

        sub.unsubscribed_at = timezone.now()
        assert not sub.is_active
        assert str(sub) == "a@example.com (unsubscribed)"

    def test_deleting_the_linked_user_keeps_the_row(self, user):
        sub = NewsletterSubscriber.objects.create(email=user.email, user=user)

        user.delete()

        sub.refresh_from_db()
        assert sub.user is None
