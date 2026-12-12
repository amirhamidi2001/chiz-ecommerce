from datetime import timedelta
from unittest.mock import patch

import pytest
from axes.models import AccessAttempt
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import OTPCode
from accounts.services.otp import generate_otp
from accounts.throttles import AuthSensitiveRateThrottle
from accounts.tokens import password_reset_token

User = get_user_model()

REGISTER_URL = "/api/auth/register/"
LOGIN_URL = "/api/auth/login/"
TOKEN_REFRESH_URL = "/api/auth/token/refresh/"
CURRENT_USER_URL = "/api/auth/user/"
PROFILE_URL = "/api/auth/profile/"
CHANGE_PW_URL = "/api/auth/change-password/"
PW_RESET_URL = "/api/auth/password-reset/"
PW_RESET_CONF_URL = "/api/auth/password-reset/confirm/"
OTP_VERIFY_URL = "/api/auth/otp/verify/"
ADMIN_LOGIN_URL = "/admin/login/"


@pytest.fixture(autouse=True)
def _clear_throttle_cache_for_every_test():
    """
    Module-wide autouse fixture (Task 2.4.1.4). LoginView, RegisterView,
    PasswordResetRequestView, and PasswordResetConfirmView all gained a
    REAL throttle (AuthSensitiveRateThrottle, 10/min) in this task —
    before that, these endpoints had zero throttling of their own, so
    the many pre-existing tests in this file that repeatedly POST to
    them never mattered. Throttle history lives in Django's cache
    (LocMemCache, no CACHES override anywhere in this project), which
    persists across every test function in the same process — without
    clearing it here, the cumulative request count across ALL tests in
    this file (not just the throttle-specific ones below) can exceed
    the real 10/min limit and start failing unrelated,
    previously-passing tests with an unexpected 429. Scoped to the
    whole module (not just TestAuthSensitiveRateThrottle) since any
    class here can hit these now-throttled endpoints.
    """
    cache.clear()
    yield
    cache.clear()


def make_reset_link(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = password_reset_token.make_token(user)
    return uid, token


# ──────────────────────────────────────────────────────────────────────────
# Registration
# ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestRegisterView:

    PAYLOAD = {
        "email": "newuser@example.com",
        "first_name": "New",
        "last_name": "User",
        "password": "SecurePass123!",
    }

    def test_register_returns_201_with_tokens(self, api_client):
        res = api_client.post(REGISTER_URL, self.PAYLOAD, format="json")
        assert res.status_code == status.HTTP_201_CREATED
        assert "access" in res.data
        assert "refresh" in res.data

    def test_register_returns_user_info(self, api_client):
        res = api_client.post(REGISTER_URL, self.PAYLOAD, format="json")
        assert res.data["email"] == "newuser@example.com"
        assert res.data["first_name"] == "New"
        assert res.data["last_name"] == "User"

    def test_register_creates_user_in_database(self, api_client):
        api_client.post(REGISTER_URL, self.PAYLOAD, format="json")
        assert User.objects.filter(email="newuser@example.com").exists()

    def test_register_auto_creates_and_populates_profile(self, api_client):
        api_client.post(REGISTER_URL, self.PAYLOAD, format="json")
        user = User.objects.get(email="newuser@example.com")
        assert user.profile.first_name == "New"
        assert user.profile.last_name == "User"

    def test_register_sends_welcome_email(self, api_client, run_email_tasks):
        """End to end: the queued task runs (here, synchronously) and the
        email goes out. Sending is no longer inline — see the next tests."""
        api_client.post(REGISTER_URL, self.PAYLOAD, format="json")
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["newuser@example.com"]

    def test_register_queues_the_welcome_email_instead_of_sending_it(
        self, api_client, _email_queue_is_mocked
    ):
        """The request must not block on SMTP: the response is returned with
        the email only QUEUED and nothing sent inline."""
        res = api_client.post(REGISTER_URL, self.PAYLOAD, format="json")

        assert res.status_code == status.HTTP_201_CREATED
        _email_queue_is_mocked.assert_called_once()
        kwargs = _email_queue_is_mocked.call_args.kwargs
        assert kwargs["recipient"] == "newuser@example.com"
        assert kwargs["event"] == "welcome"
        assert kwargs["template_name"] == "accounts/emails/welcome.html"
        assert mail.outbox == []

    def test_register_still_succeeds_when_the_queue_is_down(
        self, api_client, _email_queue_is_mocked
    ):
        """Registration must never fail because a welcome email couldn't be
        queued (the old inline send used fail_silently=True for this reason)."""
        _email_queue_is_mocked.side_effect = ConnectionError("broker down")

        res = api_client.post(REGISTER_URL, self.PAYLOAD, format="json")

        assert res.status_code == status.HTTP_201_CREATED
        assert User.objects.filter(email="newuser@example.com").exists()

    def test_register_duplicate_email_returns_400(self, api_client, user):
        data = {**self.PAYLOAD, "email": user.email}
        res = api_client.post(REGISTER_URL, data, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "email" in res.data

    def test_register_missing_password_returns_400(self, api_client):
        data = {k: v for k, v in self.PAYLOAD.items() if k != "password"}
        res = api_client.post(REGISTER_URL, data, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "password" in res.data

    def test_register_missing_first_name_returns_400(self, api_client):
        data = {k: v for k, v in self.PAYLOAD.items() if k != "first_name"}
        res = api_client.post(REGISTER_URL, data, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "first_name" in res.data


@pytest.mark.django_db
class TestRegisterViewCartMerge:
    """
    Task 5.1.1.3: a visitor may build an anonymous session cart, then
    register a brand-new account rather than logging into an existing
    one — the merge must apply here too.
    """

    def test_session_cart_merges_into_newly_registered_users_cart(self, api_client):
        from cart.models import Cart
        from shop.tests.factories import ProductVariantFactory

        variant = ProductVariantFactory(price=100_000, stock=5)

        add_res = api_client.post(
            "/api/cart/", {"variant_id": variant.id, "quantity": 2}
        )
        assert add_res.status_code == status.HTTP_201_CREATED

        register_res = api_client.post(
            REGISTER_URL,
            {
                "email": "newshopper@example.com",
                "first_name": "New",
                "last_name": "Shopper",
                "password": "SecurePass123!",
            },
            format="json",
        )
        assert register_res.status_code == status.HTTP_201_CREATED

        user = User.objects.get(email="newshopper@example.com")
        user_cart = Cart.objects.get(user=user)
        assert user_cart.items.count() == 1
        assert user_cart.items.first().quantity == 2


# ──────────────────────────────────────────────────────────────────────────
# Login
# ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestLoginView:

    def test_valid_credentials_return_200_with_tokens(self, api_client, user):
        res = api_client.post(
            LOGIN_URL,
            {
                "email": user.email,
                "password": "SecurePass123!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK
        assert "access" in res.data
        assert "refresh" in res.data

    def test_wrong_password_returns_401(self, api_client, user):
        res = api_client.post(
            LOGIN_URL,
            {
                "email": user.email,
                "password": "WrongPassword!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_nonexistent_email_returns_401(self, api_client):
        res = api_client.post(
            LOGIN_URL,
            {
                "email": "ghost@example.com",
                "password": "Pass123!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_inactive_user_cannot_login(self, api_client, user):
        user.is_active = False
        user.save()
        res = api_client.post(
            LOGIN_URL,
            {
                "email": user.email,
                "password": "SecurePass123!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_missing_password_field_returns_400(self, api_client, user):
        res = api_client.post(LOGIN_URL, {"email": user.email}, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestLoginViewCartMerge:
    """Task 5.1.1.3: session cart -> user's persistent cart, on login."""

    def _login(self, api_client, user):
        return api_client.post(
            LOGIN_URL,
            {"email": user.email, "password": "SecurePass123!"},
            format="json",
        )

    def test_merges_session_cart_into_empty_user_cart_on_login(self, api_client, user):
        from cart.models import Cart
        from shop.tests.factories import ProductVariantFactory

        variant_a = ProductVariantFactory(price=100_000, stock=5)
        variant_b = ProductVariantFactory(price=200_000, stock=5)

        assert (
            api_client.post(
                "/api/cart/", {"variant_id": variant_a.id, "quantity": 1}
            ).status_code
            == status.HTTP_201_CREATED
        )
        assert (
            api_client.post(
                "/api/cart/", {"variant_id": variant_b.id, "quantity": 3}
            ).status_code
            == status.HTTP_201_CREATED
        )

        session_key = api_client.session.session_key
        assert Cart.objects.filter(session_key=session_key).exists()

        login_res = self._login(api_client, user)
        assert login_res.status_code == status.HTTP_200_OK

        user_cart = Cart.objects.get(user=user)
        assert user_cart.items.count() == 2
        assert user_cart.items.get(variant=variant_a).quantity == 1
        assert user_cart.items.get(variant=variant_b).quantity == 3
        assert not Cart.objects.filter(session_key=session_key).exists()

    def test_merges_and_sums_quantity_when_user_already_has_the_variant(
        self, api_client, user
    ):
        from cart.models import Cart, CartItem
        from shop.tests.factories import ProductVariantFactory

        shared_variant = ProductVariantFactory(price=100_000, stock=20)
        session_only_variant = ProductVariantFactory(price=150_000, stock=20)

        existing_cart = Cart.objects.create(user=user)
        CartItem.objects.create(cart=existing_cart, variant=shared_variant, quantity=2)

        api_client.post("/api/cart/", {"variant_id": shared_variant.id, "quantity": 4})
        api_client.post(
            "/api/cart/", {"variant_id": session_only_variant.id, "quantity": 1}
        )

        login_res = self._login(api_client, user)
        assert login_res.status_code == status.HTTP_200_OK

        existing_cart.refresh_from_db()
        assert existing_cart.items.count() == 2
        assert existing_cart.items.get(variant=shared_variant).quantity == 6
        assert existing_cart.items.get(variant=session_only_variant).quantity == 1

    def test_login_with_no_session_cart_does_not_error_or_create_artifacts(
        self, api_client, user
    ):
        from cart.models import Cart

        res = self._login(api_client, user)
        assert res.status_code == status.HTTP_200_OK
        # No cart should be spuriously created just from logging in with
        # nothing to merge.
        assert not Cart.objects.filter(user=user).exists()

    def test_logging_in_twice_in_a_row_does_not_error_on_second_login(
        self, api_client, user
    ):
        from cart.models import Cart
        from shop.tests.factories import ProductVariantFactory

        variant = ProductVariantFactory(price=100_000, stock=5)
        api_client.post("/api/cart/", {"variant_id": variant.id, "quantity": 1})

        first_login = self._login(api_client, user)
        assert first_login.status_code == status.HTTP_200_OK

        second_login = self._login(api_client, user)
        assert second_login.status_code == status.HTTP_200_OK

        user_cart = Cart.objects.get(user=user)
        assert user_cart.items.count() == 1
        assert user_cart.items.get(variant=variant).quantity == 1


# ──────────────────────────────────────────────────────────────────────────
# Token Refresh
# ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestTokenRefreshView:

    def test_valid_refresh_returns_new_access_token(self, api_client, user_tokens):
        res = api_client.post(
            TOKEN_REFRESH_URL, {"refresh": user_tokens["refresh"]}, format="json"
        )
        assert res.status_code == status.HTTP_200_OK
        assert "access" in res.data
        # SimpleJWT with ROTATE_REFRESH_TOKENS returns a new refresh token too
        assert res.data["access"] != user_tokens["access"]

    def test_invalid_refresh_token_returns_401(self, api_client):
        res = api_client.post(
            TOKEN_REFRESH_URL, {"refresh": "bad.token.value"}, format="json"
        )
        assert res.status_code == status.HTTP_401_UNAUTHORIZED


# ──────────────────────────────────────────────────────────────────────────
# Profile
# ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestProfileView:

    def test_get_profile_returns_200_for_authenticated_user(self, auth_client, user):
        res = auth_client.get(PROFILE_URL)
        assert res.status_code == status.HTTP_200_OK

    def test_get_profile_returns_correct_fields(self, auth_client, user):
        user.profile.first_name = "Jane"
        user.profile.last_name = "Doe"
        user.profile.save()

        res = auth_client.get(PROFILE_URL)
        assert res.data["email"] == user.email
        assert res.data["first_name"] == "Jane"
        assert res.data["last_name"] == "Doe"

    def test_get_profile_returns_401_for_unauthenticated(self, api_client):
        res = api_client.get(PROFILE_URL)
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_patch_updates_personal_info(self, auth_client, user):
        res = auth_client.patch(
            PROFILE_URL,
            {
                "first_name": "Updated",
                "last_name": "Name",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK
        user.profile.refresh_from_db()
        assert user.profile.first_name == "Updated"
        assert user.profile.last_name == "Name"

    def test_patch_updates_email_preferences(self, auth_client, user):
        res = auth_client.patch(
            PROFILE_URL,
            {
                "order_updates": False,
                "promotions": True,
                "newsletter": False,
            },
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK
        user.profile.refresh_from_db()
        assert user.profile.order_updates is False
        assert user.profile.promotions is True
        assert user.profile.newsletter is False

    def test_patch_invalid_phone_returns_400(self, auth_client):
        res = auth_client.patch(PROFILE_URL, {"phone_number": "abc"}, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "phone_number" in res.data

    def test_put_method_not_allowed(self, auth_client):
        res = auth_client.put(PROFILE_URL, {"first_name": "X"}, format="json")
        assert res.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_patch_cannot_change_email(self, auth_client, user):
        original_email = user.email
        auth_client.patch(PROFILE_URL, {"email": "hacker@evil.com"}, format="json")
        user.refresh_from_db()
        assert user.email == original_email

    def test_user_cannot_access_another_users_profile(self, api_client, second_user):
        """Each authenticated user sees only their own profile."""
        from rest_framework_simplejwt.tokens import RefreshToken

        token = str(RefreshToken.for_user(second_user).access_token)
        api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        second_user.profile.first_name = "Other"
        second_user.profile.save()

        res = api_client.get(PROFILE_URL)
        assert res.data["email"] == second_user.email


# ──────────────────────────────────────────────────────────────────────────
# Change Password
# ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestChangePasswordView:

    def test_valid_change_returns_200(self, auth_client, user):
        res = auth_client.post(
            CHANGE_PW_URL,
            {
                "current_password": "SecurePass123!",
                "new_password": "NewSecure456!",
                "confirm_password": "NewSecure456!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK
        assert "detail" in res.data

    def test_password_is_actually_changed(self, auth_client, user):
        auth_client.post(
            CHANGE_PW_URL,
            {
                "current_password": "SecurePass123!",
                "new_password": "NewSecure456!",
                "confirm_password": "NewSecure456!",
            },
            format="json",
        )
        user.refresh_from_db()
        assert user.check_password("NewSecure456!")
        assert not user.check_password("SecurePass123!")

    def test_wrong_current_password_returns_400(self, auth_client):
        res = auth_client.post(
            CHANGE_PW_URL,
            {
                "current_password": "WrongCurrent!",
                "new_password": "NewSecure456!",
                "confirm_password": "NewSecure456!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "current_password" in res.data

    def test_mismatched_new_passwords_returns_400(self, auth_client):
        res = auth_client.post(
            CHANGE_PW_URL,
            {
                "current_password": "SecurePass123!",
                "new_password": "NewSecure456!",
                "confirm_password": "DifferentPass!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "confirm_password" in res.data

    def test_unauthenticated_returns_401(self, api_client):
        res = api_client.post(
            CHANGE_PW_URL,
            {
                "current_password": "Pass123!",
                "new_password": "New123!",
                "confirm_password": "New123!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_401_UNAUTHORIZED


# ──────────────────────────────────────────────────────────────────────────
# Password Reset Request
# ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPasswordResetRequestView:

    def test_known_email_returns_200(self, api_client, user):
        res = api_client.post(PW_RESET_URL, {"email": user.email}, format="json")
        assert res.status_code == status.HTTP_200_OK

    def test_unknown_email_also_returns_200(self, api_client):
        """Prevents user enumeration — always 200 regardless of whether the email exists."""
        res = api_client.post(
            PW_RESET_URL, {"email": "ghost@example.com"}, format="json"
        )
        assert res.status_code == status.HTTP_200_OK

    def test_reset_email_is_sent_for_known_user(
        self, api_client, user, run_email_tasks
    ):
        """End to end: the queued task runs and the email goes out."""
        api_client.post(PW_RESET_URL, {"email": user.email}, format="json")
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [user.email]

    def test_reset_email_is_queued_not_sent_inline_for_known_user(
        self, api_client, user, _email_queue_is_mocked
    ):
        res = api_client.post(PW_RESET_URL, {"email": user.email}, format="json")

        assert res.status_code == status.HTTP_200_OK
        _email_queue_is_mocked.assert_called_once()
        kwargs = _email_queue_is_mocked.call_args.kwargs
        assert kwargs["recipient"] == user.email
        assert kwargs["event"] == "password_reset"
        assert mail.outbox == []

    def test_no_email_sent_for_unknown_user(self, api_client, _email_queue_is_mocked):
        api_client.post(PW_RESET_URL, {"email": "ghost@example.com"}, format="json")
        assert len(mail.outbox) == 0
        _email_queue_is_mocked.assert_not_called()

    def test_a_queue_outage_is_invisible_to_the_caller_and_cannot_reveal_accounts(
        self, api_client, user, _email_queue_is_mocked
    ):
        """If queueing could raise, a known address would answer 500 and an
        unknown one 200 — an account-enumeration oracle. Both must look alike."""
        _email_queue_is_mocked.side_effect = ConnectionError("broker down")

        known = api_client.post(PW_RESET_URL, {"email": user.email}, format="json")
        unknown = api_client.post(
            PW_RESET_URL, {"email": "ghost@example.com"}, format="json"
        )

        assert known.status_code == unknown.status_code == status.HTTP_200_OK
        assert known.data == unknown.data

    def test_invalid_email_format_returns_400(self, api_client):
        res = api_client.post(PW_RESET_URL, {"email": "not-an-email"}, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST


# ──────────────────────────────────────────────────────────────────────────
# Password Reset Confirm
# ──────────────────────────────────────────────────────────────────────────


@pytest.mark.django_db
class TestPasswordResetConfirmView:

    def test_valid_reset_returns_200(self, api_client, user):
        uid, token = make_reset_link(user)
        res = api_client.post(
            PW_RESET_CONF_URL,
            {
                "uid": uid,
                "token": token,
                "new_password": "BrandNew789!",
                "confirm_password": "BrandNew789!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK

    def test_valid_reset_changes_password(self, api_client, user):
        uid, token = make_reset_link(user)
        api_client.post(
            PW_RESET_CONF_URL,
            {
                "uid": uid,
                "token": token,
                "new_password": "BrandNew789!",
                "confirm_password": "BrandNew789!",
            },
            format="json",
        )
        user.refresh_from_db()
        assert user.check_password("BrandNew789!")

    def test_invalid_token_returns_400(self, api_client, user):
        uid, _ = make_reset_link(user)
        res = api_client.post(
            PW_RESET_CONF_URL,
            {
                "uid": uid,
                "token": "tampered",
                "new_password": "NewPass123!",
                "confirm_password": "NewPass123!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "token" in res.data

    def test_invalid_uid_returns_400(self, api_client, user):
        _, token = make_reset_link(user)
        res = api_client.post(
            PW_RESET_CONF_URL,
            {
                "uid": "InvalidUID==",
                "token": token,
                "new_password": "NewPass123!",
                "confirm_password": "NewPass123!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "uid" in res.data

    def test_token_cannot_be_reused_after_password_change(self, api_client, user):
        uid, token = make_reset_link(user)
        # First use — succeeds
        api_client.post(
            PW_RESET_CONF_URL,
            {
                "uid": uid,
                "token": token,
                "new_password": "FirstReset123!",
                "confirm_password": "FirstReset123!",
            },
            format="json",
        )
        # Second use — token is now stale because the password hash changed
        res = api_client.post(
            PW_RESET_CONF_URL,
            {
                "uid": uid,
                "token": token,
                "new_password": "SecondReset456!",
                "confirm_password": "SecondReset456!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_mismatched_passwords_returns_400(self, api_client, user):
        uid, token = make_reset_link(user)
        res = api_client.post(
            PW_RESET_CONF_URL,
            {
                "uid": uid,
                "token": token,
                "new_password": "Pass123!",
                "confirm_password": "Different456!",
            },
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "confirm_password" in res.data


# ──────────────────────────────────────────────────────────────────────────
# auth_sensitive throttle scope (Task 2.4.1.4)
# ──────────────────────────────────────────────────────────────────────────
#
# Uses the same patch.object(ThrottleClass, "rate", ..., create=True)
# pattern already established in shop/tests/test_views.py for the
# general anon-rate test, rather than @override_settings — DRF binds a
# throttle class's rate as an instance attribute resolved from
# settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"][self.scope] inside
# SimpleRateThrottle.__init__ at instantiation time, so overriding the
# *settings* dict doesn't reliably affect an already-imported throttle
# class the way patching the class attribute directly does.
@pytest.mark.django_db
class TestAuthSensitiveRateThrottle:
    # Cache clearing is handled by the module-level
    # _clear_throttle_cache_for_every_test autouse fixture above — no
    # class-specific fixture needed here.

    def test_login_returns_429_once_lowered_limit_is_exceeded(self):
        """
        Hammers POST /api/auth/login/ with intentionally wrong
        credentials — it doesn't matter that every attempt fails
        authentication (400/401), only that enough requests land to
        exceed the (temporarily lowered) auth_sensitive rate and
        produce a 429.
        """
        with patch.object(AuthSensitiveRateThrottle, "rate", "3/min", create=True):
            client = APIClient()
            statuses = [
                client.post(
                    LOGIN_URL,
                    {"email": "nobody@example.com", "password": "wrong-password"},
                    format="json",
                ).status_code
                for _ in range(5)
            ]

        # First 3 requests (the lowered limit) are NOT throttled — they
        # fail on bad credentials instead (401/400 depending on
        # SimpleJWT's exact response), never 429.
        assert status.HTTP_429_TOO_MANY_REQUESTS not in statuses[:3]
        # ...and at least one request beyond that is throttled.
        assert status.HTTP_429_TOO_MANY_REQUESTS in statuses[3:]

    def test_register_returns_429_once_lowered_limit_is_exceeded(self):
        """
        Uses a fresh, unique email per request specifically so every
        attempt reaches the throttle check rather than short-circuiting
        on a 400 "email already exists" validation error, which would
        make this test meaningless (it needs to prove the THROTTLE
        fires, not registration's own uniqueness validation).
        """
        with patch.object(AuthSensitiveRateThrottle, "rate", "3/min", create=True):
            client = APIClient()
            statuses = []
            for i in range(5):
                payload = {
                    "email": f"throttle-register-{i}@example.com",
                    "first_name": "Throttle",
                    "last_name": "Test",
                    "password": "SecurePass123!",
                }
                res = client.post(REGISTER_URL, payload, format="json")
                statuses.append(res.status_code)

        assert statuses[:3] == [
            status.HTTP_201_CREATED,
            status.HTTP_201_CREATED,
            status.HTTP_201_CREATED,
        ]
        assert status.HTTP_429_TOO_MANY_REQUESTS in statuses[3:]

    def test_password_reset_request_returns_429_once_lowered_limit_is_exceeded(self):
        with patch.object(AuthSensitiveRateThrottle, "rate", "3/min", create=True):
            client = APIClient()
            statuses = [
                client.post(
                    PW_RESET_URL, {"email": "someone@example.com"}, format="json"
                ).status_code
                for _ in range(5)
            ]

        # First 3 succeed with the endpoint's normal always-200
        # enumeration-safe response.
        assert statuses[:3] == [status.HTTP_200_OK] * 3
        assert status.HTTP_429_TOO_MANY_REQUESTS in statuses[3:]

    def test_password_reset_confirm_returns_429_once_lowered_limit_is_exceeded(self):
        with patch.object(AuthSensitiveRateThrottle, "rate", "3/min", create=True):
            client = APIClient()
            statuses = [
                client.post(
                    PW_RESET_CONF_URL,
                    {
                        "uid": "invalid-uid",
                        "token": "invalid-token",
                        "new_password": "Pass123!",
                        "confirm_password": "Pass123!",
                    },
                    format="json",
                ).status_code
                for _ in range(5)
            ]

        # Invalid uid/token means every non-throttled attempt fails
        # validation (400) — never 429 for the first 3.
        assert status.HTTP_429_TOO_MANY_REQUESTS not in statuses[:3]
        assert status.HTTP_429_TOO_MANY_REQUESTS in statuses[3:]

    def test_current_user_view_is_not_affected_by_auth_sensitive_scope(
        self, auth_client
    ):
        """
        CurrentUserView requires authentication already and was
        deliberately NOT given throttle_classes = [AuthSensitiveRateThrottle]
        (Task 2.4.1.4's explicit exclusion list). Proof: even with
        auth_sensitive set to an absurdly low 1/min, several authenticated
        requests to this view must all still succeed — if it were
        wrongly using this scope, the 2nd request would already 429.
        """
        with patch.object(AuthSensitiveRateThrottle, "rate", "1/min", create=True):
            statuses = [auth_client.get(CURRENT_USER_URL).status_code for _ in range(5)]

        assert statuses == [status.HTTP_200_OK] * 5

    def test_profile_view_is_not_affected_by_auth_sensitive_scope(self, auth_client):
        """Same isolation proof as above, for ProfileView."""
        with patch.object(AuthSensitiveRateThrottle, "rate", "1/min", create=True):
            statuses = [auth_client.get(PROFILE_URL).status_code for _ in range(5)]

        assert statuses == [status.HTTP_200_OK] * 5

    def test_normal_traffic_is_not_throttled_under_the_real_default_rate(self):
        """
        Sanity check with the REAL (untouched) 10/min default: a
        handful of ordinary login attempts must not be throttled.

        A different email per attempt on purpose: five failures against ONE
        account now trip django-axes' lockout, which also answers 429 (with
        code "account_locked"). This test is about the per-IP throttle only.
        """
        client = APIClient()
        statuses = [
            client.post(
                LOGIN_URL,
                {"email": f"nobody{i}@example.com", "password": "wrong-password"},
                format="json",
            ).status_code
            for i in range(5)
        ]
        assert status.HTTP_429_TOO_MANY_REQUESTS not in statuses


# ─── Account lockout (django-axes) ────────────────────────────────────────────
# AXES_FAILURE_LIMIT = 5 failures per account (email), 1-hour cool-off, counter cleared on a
# successful login. Lockout is keyed on the ATTEMPTED ACCOUNT, not the IP: every test below uses
# the same client/IP on purpose, so "other account is unaffected" can only be true because the key
# is the account. See core/settings/base.py (AXES_* block), accounts/lockout.py and
# docs/adr/0006-account-lockout.md. Tests run against the real LoginView -> SimpleJWT ->
# authenticate() -> AxesStandaloneBackend path; nothing about axes is mocked.

GOOD_PASSWORD = "SecurePass123!"
BAD_PASSWORD = "WrongPassword!"


def _login(client, email, password, **extra):
    return client.post(
        LOGIN_URL, {"email": email, "password": password}, format="json", **extra
    )


def _fail_login(client, email, times):
    return [_login(client, email, BAD_PASSWORD) for _ in range(times)]


def _age_failures(minutes):
    """
    Simulate time passing by moving the recorded failures into the past. axes decides whether a
    lock has expired by reading AccessAttempt.attempt_time against AXES_COOLOFF_TIME, so this
    changes exactly the state axes itself consults (no clock mocking, no sleeping).
    """
    AccessAttempt.objects.update(
        attempt_time=timezone.now() - timedelta(minutes=minutes)
    )


@pytest.fixture
def _no_ip_throttle():
    """
    AuthSensitiveRateThrottle (10/min per IP) would 429 these tests before the lockout logic is
    reached — it is the OTHER protection layer and has its own tests above. A throttle 429 has no
    `code`; a lockout 429 has code == "account_locked".
    """
    with patch.object(AuthSensitiveRateThrottle, "rate", "1000/min", create=True):
        yield


@pytest.mark.django_db
@pytest.mark.usefixtures("_no_ip_throttle")
class TestLoginAccountLockout:

    def test_configuration_is_what_the_lockout_design_requires(self):
        s = django_settings
        assert s.AUTHENTICATION_BACKENDS[0] == "axes.backends.AxesStandaloneBackend"
        assert "django.contrib.auth.backends.ModelBackend" in s.AUTHENTICATION_BACKENDS
        assert s.MIDDLEWARE[-1] == "axes.middleware.AxesMiddleware"
        assert s.AXES_FAILURE_LIMIT == 5
        assert s.AXES_COOLOFF_TIME == timedelta(hours=1)
        assert s.AXES_LOCKOUT_PARAMETERS == ["username"]
        assert s.AXES_RESET_ON_SUCCESS is True

    def test_sixth_attempt_with_correct_password_is_rejected_as_lockout(
        self, api_client, user
    ):
        # Failures 1-4: ordinary invalid-credentials 401s, not lockouts.
        for res in _fail_login(api_client, user.email, 4):
            assert res.status_code == status.HTTP_401_UNAUTHORIZED
            assert res.data.get("code") != "account_locked"

        # Failure 5 trips the lock and says so immediately.
        res = _login(api_client, user.email, BAD_PASSWORD)
        assert res.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert res.data["code"] == "account_locked"

        # 6th attempt, CORRECT password: refused before normal authentication.
        res = _login(api_client, user.email, GOOD_PASSWORD)
        assert res.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert res.data["code"] == "account_locked"
        assert "access" not in res.data and "refresh" not in res.data
        user.refresh_from_db()
        assert user.last_login is None  # authentication never ran

    def test_lockout_response_is_actionable_for_the_frontend(self, api_client, user):
        _fail_login(api_client, user.email, 5)
        res = _login(api_client, user.email, GOOD_PASSWORD)

        # Login.jsx renders `errors.detail` for any login failure, so a lockout must carry one.
        assert isinstance(res.data["detail"], str) and res.data["detail"]
        assert 3500 < res.data["retry_after"] <= 3600
        assert int(res["Retry-After"]) == res.data["retry_after"]

    @pytest.mark.parametrize(
        "language, expected_fragment",
        [("en", "Try again in about 60 min"), ("fa", "60 دقیقه")],
    )
    def test_lockout_message_is_translated(
        self, api_client, user, language, expected_fragment
    ):
        _fail_login(api_client, user.email, 5)
        res = _login(
            api_client, user.email, GOOD_PASSWORD, HTTP_ACCEPT_LANGUAGE=language
        )
        assert expected_fragment in res.data["detail"]

    def test_further_attempts_while_locked_do_not_extend_the_lock(
        self, api_client, user
    ):
        _fail_login(api_client, user.email, 5)
        _age_failures(30)  # 30 minutes into the lockout

        res = _login(api_client, user.email, BAD_PASSWORD)  # hammering while locked
        assert res.status_code == status.HTTP_429_TOO_MANY_REQUESTS

        # The clock was not restarted: ~30 minutes remain, not a fresh 60.
        assert 1700 <= res.data["retry_after"] <= 1800
        assert AccessAttempt.objects.get(username=user.email).failures_since_start == 5

    def test_a_different_account_is_not_locked_out(self, api_client, user, second_user):
        _fail_login(api_client, user.email, 5)
        assert (
            _login(api_client, user.email, GOOD_PASSWORD).status_code
            == status.HTTP_429_TOO_MANY_REQUESTS
        )

        # Same client, same IP — the other account logs in normally.
        res = _login(api_client, second_user.email, GOOD_PASSWORD)
        assert res.status_code == status.HTTP_200_OK
        assert "access" in res.data

    def test_failures_against_one_account_do_not_count_toward_another(
        self, api_client, user, second_user
    ):
        _fail_login(api_client, user.email, 4)
        res = _login(api_client, second_user.email, BAD_PASSWORD)
        assert (
            res.status_code == status.HTTP_401_UNAUTHORIZED
        )  # its FIRST failure, not 5th
        assert (
            AccessAttempt.objects.get(username=second_user.email).failures_since_start
            == 1
        )

    def test_successful_login_resets_the_failure_counter(self, api_client, user):
        _fail_login(api_client, user.email, 4)
        assert AccessAttempt.objects.get(username=user.email).failures_since_start == 4

        assert _login(api_client, user.email, GOOD_PASSWORD).status_code == 200
        assert not AccessAttempt.objects.filter(username=user.email).exists()

        # Counting restarts from zero: four more failures are still plain 401s (cumulatively
        # that would be 8 without the reset); only the fifth since the success locks.
        for res in _fail_login(api_client, user.email, 4):
            assert res.status_code == status.HTTP_401_UNAUTHORIZED
        res = _login(api_client, user.email, BAD_PASSWORD)
        assert res.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    def test_account_can_log_in_again_after_the_cooloff(self, api_client, user):
        _fail_login(api_client, user.email, 5)
        assert (
            _login(api_client, user.email, GOOD_PASSWORD).status_code
            == status.HTTP_429_TOO_MANY_REQUESTS
        )

        _age_failures(59)  # one minute short of AXES_COOLOFF_TIME: still locked
        assert (
            _login(api_client, user.email, GOOD_PASSWORD).status_code
            == status.HTTP_429_TOO_MANY_REQUESTS
        )

        _age_failures(61)  # past the cool-off
        res = _login(api_client, user.email, GOOD_PASSWORD)
        assert res.status_code == status.HTTP_200_OK
        assert "access" in res.data

    def test_nonexistent_email_locks_exactly_like_a_real_one(self, api_client, user):
        # Lockout must not reveal which emails are registered.
        ghost = "ghost@example.com"
        ghost_results = _fail_login(api_client, ghost, 5)
        real_results = _fail_login(api_client, user.email, 5)
        assert [r.status_code for r in ghost_results] == [
            r.status_code for r in real_results
        ]
        ghost_final = _login(api_client, ghost, GOOD_PASSWORD)
        real_final = _login(api_client, user.email, GOOD_PASSWORD)
        assert ghost_final.status_code == real_final.status_code == 429
        assert ghost_final.data["code"] == real_final.data["code"] == "account_locked"

    def test_malformed_login_requests_are_not_mistaken_for_lockouts(self, api_client):
        res = api_client.post(LOGIN_URL, {"email": "a@example.com"}, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        res = api_client.post(LOGIN_URL, ["not", "an", "object"], format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert AccessAttempt.objects.count() == 0

    def test_admin_login_shares_the_same_per_account_counter(
        self, client, api_client, create_user
    ):
        # The Django admin login goes through authenticate() as well, so one counter per email
        # covers both surfaces: 3 failures via the API + 2 via the admin form lock the account.
        staff = create_user(email="staff@example.com", is_staff=True)
        _fail_login(api_client, staff.email, 3)
        for _ in range(2):
            client.post(
                ADMIN_LOGIN_URL, {"username": staff.email, "password": BAD_PASSWORD}
            )

        res = _login(api_client, staff.email, GOOD_PASSWORD)
        assert res.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        # ...and the admin form refuses the correct password too (axes' own middleware response).
        res = client.post(
            ADMIN_LOGIN_URL, {"username": staff.email, "password": GOOD_PASSWORD}
        )
        assert res.status_code == status.HTTP_429_TOO_MANY_REQUESTS


# ─── OTP verification is deliberately NOT covered by axes ─────────────────────
# OTPVerifyView never calls authenticate(), so axes has nothing to hook; its protection is the
# per-code OTP_MAX_VERIFICATION_ATTEMPTS (Task 2.1.2.3) plus the per-phone request throttle.
# These are regression checks that adding axes (backend, middleware, app) left that flow intact
# and that axes neither records nor interferes with it.


@pytest.mark.django_db
class TestOTPVerificationUnaffectedByAxes:
    PHONE = "09121110042"

    def _verify(self, client, code):
        return client.post(
            OTP_VERIFY_URL, {"phone_number": self.PHONE, "code": code}, format="json"
        )

    def test_max_attempts_still_kills_the_code_even_for_the_correct_guess(
        self, api_client, settings
    ):
        settings.OTP_MAX_VERIFICATION_ATTEMPTS = 5
        real = generate_otp(self.PHONE, "login")
        wrong = "000000" if real != "000000" else "111111"

        for _ in range(5):
            res = self._verify(api_client, wrong)
            assert (
                res.status_code == status.HTTP_400_BAD_REQUEST
            )  # not 429/403 from axes

        res = self._verify(api_client, real)  # the right code, one attempt too late
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "too many" in res.data["code"].lower()
        assert "access" not in res.data
        assert OTPCode.objects.get(phone_number=self.PHONE).attempts == 5
        assert not User.objects.filter(phone_number=self.PHONE).exists()

        # axes saw none of this: no attempt rows, nothing to lock.
        assert AccessAttempt.objects.count() == 0

    def test_correct_code_still_logs_in_with_axes_installed(self, api_client):
        real = generate_otp(self.PHONE, "login")
        res = self._verify(api_client, real)
        assert res.status_code in (status.HTTP_200_OK, status.HTTP_201_CREATED)
        assert "access" in res.data
        assert AccessAttempt.objects.count() == 0

    def test_password_lockout_does_not_block_the_same_users_otp_login(
        self, api_client, create_user
    ):
        # Documents the scoping decision: the two surfaces are independent. A locked password
        # login (e.g. someone else hammering the email) cannot lock the owner out of OTP.
        create_user(email="both@example.com", phone_number=self.PHONE)
        _fail_login(api_client, "both@example.com", 5)
        assert (
            _login(api_client, "both@example.com", GOOD_PASSWORD).status_code
            == status.HTTP_429_TOO_MANY_REQUESTS
        )

        real = generate_otp(self.PHONE, "login")
        res = self._verify(api_client, real)
        assert res.status_code == status.HTTP_200_OK
        assert "access" in res.data
