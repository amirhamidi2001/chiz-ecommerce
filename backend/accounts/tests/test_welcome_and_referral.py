"""
Welcome coupon issued at signup, and the optional referral code on registration
(accounts/views.py RegisterView, accounts/services/referrals.py,
promotions/services.py issue_*_coupon).

How a personal coupon is redeemed (bound to its user, templates never redeemable)
is covered in promotions/tests/test_personal_coupons.py.
"""

import re
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import Referral
from accounts.services.referrals import find_referrer, process_referrer_reward
from notifications.models import NotificationTemplate
from promotions.models import Coupon
from promotions.tests.factories import make_category, make_saved_coupon

User = get_user_model()

REGISTER_URL = "/api/auth/register/"
REFERRAL_URL = "/api/auth/referral/"
REWARD = NotificationTemplate.Event.REFERRAL_REWARD
WELCOME_CODE_RE = re.compile(r"^WELCOME-[0-9A-F]{8}$")
REFERRAL_CODE_RE = re.compile(r"^REFERRAL-[0-9A-F]{8}$")


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()


def register(client, email="new@example.com", **extra):
    payload = {
        "email": email,
        "first_name": "Sara",
        "last_name": "Ahmadi",
        "password": "SecurePass123!",
        **extra,
    }
    return client.post(REGISTER_URL, payload, format="json")


def make_user(email="referrer@example.com", **profile):
    user = User.objects.create_user(email=email, password="SecurePass123!")
    for field, value in profile.items():
        setattr(user.profile, field, value)
    if profile:
        user.profile.save(update_fields=list(profile))
    return user


def unsaved_coupon(code, **flags):
    """A valid but NOT yet saved coupon, so full_clean() (the admin-form path) can be
    exercised on its own, before the database constraint gets a say."""
    now = timezone.now()
    return Coupon(
        code=code,
        discount_type=Coupon.DiscountType.PERCENT,
        percent_off=Decimal("10.00"),
        valid_from=now,
        valid_until=now + timedelta(days=5),
        **flags,
    )


def welcome_template(**overrides):
    return make_saved_coupon(
        code="WELCOME-TEMPLATE", is_welcome_coupon=True, **overrides
    )


def referral_template(**overrides):
    return make_saved_coupon(
        code="REFERRAL-TEMPLATE", is_referral_reward_coupon=True, **overrides
    )


# ─── Part 1: welcome coupon ────────────────────────────────────────────────


@pytest.mark.django_db
class TestWelcomeCoupon:
    def test_issues_a_unique_single_use_coupon_cloned_from_the_template(
        self, api_client
    ):
        template = welcome_template(
            percent_off=Decimal("15.00"), min_order_amount=500_000
        )

        res = register(api_client)

        assert res.status_code == status.HTTP_201_CREATED
        code = res.data["welcome_coupon_code"]
        assert WELCOME_CODE_RE.match(code)
        coupon = Coupon.objects.get(code=code)
        user = User.objects.get(email="new@example.com")
        # Discount parameters cloned from the template...
        assert coupon.discount_type == template.discount_type
        assert coupon.percent_off == Decimal("15.00")
        assert coupon.fixed_amount is None
        assert coupon.min_order_amount == 500_000
        # ...but tightly scoped to this one user, once, for a limited time.
        assert coupon.max_uses == 1
        assert coupon.uses_per_user == 1
        assert coupon.is_personal and coupon.assigned_user == user
        assert coupon.is_active
        assert coupon.valid_until - coupon.valid_from == timedelta(days=30)
        assert coupon.valid_from <= timezone.now()
        # It is not itself a template, and the template is untouched.
        assert not coupon.is_welcome_coupon and not coupon.is_referral_reward_coupon
        template.refresh_from_db()
        assert template.is_welcome_coupon and not template.is_personal

    def test_fixed_amount_template_is_cloned_as_fixed_amount(self, api_client):
        welcome_template(discount_type="fixed", fixed_amount=200_000)

        res = register(api_client)

        coupon = Coupon.objects.get(code=res.data["welcome_coupon_code"])
        assert coupon.discount_type == "fixed"
        assert coupon.fixed_amount == 200_000
        assert coupon.percent_off is None

    def test_category_restriction_on_the_template_is_carried_over(self, api_client):
        category = make_category("Skincare")
        template = welcome_template()
        template.categories.add(category)

        res = register(api_client)

        coupon = Coupon.objects.get(code=res.data["welcome_coupon_code"])
        assert list(coupon.categories.all()) == [category]

    def test_each_signup_gets_its_own_code(self, api_client):
        welcome_template()

        first = register(api_client, "a@example.com").data["welcome_coupon_code"]
        second = register(api_client, "b@example.com").data["welcome_coupon_code"]

        assert first != second
        assert Coupon.objects.filter(is_personal=True).count() == 2

    def test_no_template_configured_registers_normally_with_null_code(self, api_client):
        make_saved_coupon(code="SUMMER20")  # exists, but is not flagged

        res = register(api_client)

        assert res.status_code == status.HTTP_201_CREATED
        assert res.data["welcome_coupon_code"] is None
        assert User.objects.filter(email="new@example.com").exists()
        assert not Coupon.objects.filter(is_personal=True).exists()

    def test_inactive_template_is_not_issued(self, api_client):
        welcome_template(is_active=False)

        res = register(api_client)

        assert res.status_code == status.HTTP_201_CREATED
        assert res.data["welcome_coupon_code"] is None

    def test_a_coupon_failure_never_fails_the_registration(self, api_client):
        welcome_template()

        with patch("accounts.views.issue_welcome_coupon", side_effect=RuntimeError):
            res = register(api_client)

        assert res.status_code == status.HTTP_201_CREATED
        assert res.data["welcome_coupon_code"] is None
        assert User.objects.filter(email="new@example.com").exists()

    def test_code_is_in_the_welcome_email(
        self, api_client, run_email_tasks, mailoutbox
    ):
        welcome_template()

        res = register(api_client)

        code = res.data["welcome_coupon_code"]
        welcome = [m for m in mailoutbox if "new@example.com" in m.to]
        assert len(welcome) == 1
        assert code in welcome[0].body
        html = welcome[0].alternatives[0][0]
        assert code in html
        assert "30" in html

    def test_welcome_email_has_no_coupon_block_without_a_template(
        self, api_client, run_email_tasks, mailoutbox
    ):
        register(api_client)

        welcome = [m for m in mailoutbox if "new@example.com" in m.to]
        assert len(welcome) == 1
        assert "WELCOME-" not in welcome[0].body
        assert "WELCOME-" not in welcome[0].alternatives[0][0]


@pytest.mark.django_db
class TestTemplateUniqueness:
    def test_clean_rejects_a_second_welcome_template(self):
        welcome_template()
        second = unsaved_coupon("OTHER", is_welcome_coupon=True)

        with pytest.raises(ValidationError) as exc:
            second.full_clean()

        assert "is_welcome_coupon" in exc.value.message_dict

    def test_clean_allows_resaving_the_existing_welcome_template(self):
        template = welcome_template()

        template.full_clean()  # excludes itself; must not conflict with itself

    def test_clean_rejects_a_second_referral_template(self):
        referral_template()
        second = unsaved_coupon("OTHER", is_referral_reward_coupon=True)

        with pytest.raises(ValidationError) as exc:
            second.full_clean()

        assert "is_referral_reward_coupon" in exc.value.message_dict

    def test_a_coupon_cannot_be_both_templates(self):
        coupon = unsaved_coupon(
            "BOTH", is_welcome_coupon=True, is_referral_reward_coupon=True
        )

        with pytest.raises(ValidationError):
            coupon.full_clean()

    def test_the_database_enforces_it_even_when_clean_is_skipped(self):
        welcome_template()

        with pytest.raises(IntegrityError), transaction.atomic():
            make_saved_coupon(code="SNEAKY", is_welcome_coupon=True)

    def test_one_welcome_and_one_referral_template_can_coexist(self):
        welcome_template()
        referral = referral_template()

        referral.full_clean()


# ─── Part 2: referral code ─────────────────────────────────────────────────


@pytest.mark.django_db
class TestReferralCode:
    def test_code_is_ref_plus_zero_padded_user_id(self):
        user = make_user()

        assert user.profile.referral_code == f"REF{user.id:06d}"

    def test_ids_beyond_six_digits_still_round_trip(self):
        user = User.objects.create_user(
            email="big@example.com", password="SecurePass123!", id=1_234_567
        )

        assert user.profile.referral_code == "REF1234567"
        assert find_referrer("REF1234567") == user

    def test_find_referrer_ignores_case_and_spaces(self):
        user = make_user()

        assert find_referrer(f"  {user.profile.referral_code.lower()} ") == user

    @pytest.mark.parametrize("bad", ["", "REF", "REF12", "XYZ000001", "REF00000A", "1"])
    def test_find_referrer_rejects_malformed_codes(self, bad):
        assert find_referrer(bad) is None

    def test_info_endpoint_needs_login(self, api_client):
        assert api_client.get(REFERRAL_URL).status_code == status.HTTP_401_UNAUTHORIZED

    def test_info_endpoint_returns_code_link_and_count(self, settings):
        settings.FRONTEND_URL = "https://shop.example.com"
        referrer = make_user()
        for i in range(2):
            Referral.objects.create(
                referrer=referrer, referred_user=make_user(f"friend{i}@example.com")
            )
        client = APIClient()
        client.force_authenticate(referrer)

        res = client.get(REFERRAL_URL)

        assert res.status_code == status.HTTP_200_OK
        code = referrer.profile.referral_code
        assert res.data == {
            "referral_code": code,
            "referral_link": f"https://shop.example.com/register?ref={code}",
            "referrals_count": 2,
        }

    def test_a_user_cannot_be_their_own_referrer(self):
        user = make_user()

        with pytest.raises(IntegrityError), transaction.atomic():
            Referral.objects.create(referrer=user, referred_user=user)


@pytest.mark.django_db
class TestRegisterWithReferral:
    def test_valid_code_records_the_referral_and_rewards_the_referrer(self, api_client):
        welcome_template()
        referral_template(percent_off=Decimal("10.00"))
        referrer = make_user()

        with patch("accounts.views.notify") as notify:
            res = register(api_client, referral_code=referrer.profile.referral_code)

        assert res.status_code == status.HTTP_201_CREATED
        new_user = User.objects.get(email="new@example.com")
        referral = Referral.objects.get(referred_user=new_user)
        assert referral.referrer == referrer
        assert referral.referrer_reward_issued is True

        # The reward coupon goes to the REFERRER, not the new user.
        reward = Coupon.objects.get(assigned_user=referrer)
        assert REFERRAL_CODE_RE.match(reward.code)
        assert reward.percent_off == Decimal("10.00")
        assert reward.max_uses == 1 and reward.uses_per_user == 1
        # The new user's own reward is just their normal welcome coupon.
        mine = Coupon.objects.filter(assigned_user=new_user)
        assert [c.code for c in mine] == [res.data["welcome_coupon_code"]]
        assert WELCOME_CODE_RE.match(res.data["welcome_coupon_code"])

        notify.assert_called_once_with(
            referrer,
            REWARD,
            {"coupon_code": reward.code, "referred_user_name": "Sara"},
        )

    def test_code_is_case_and_whitespace_tolerant(self, api_client):
        referrer = make_user()

        res = register(
            api_client, referral_code=f" {referrer.profile.referral_code.lower()} "
        )

        assert res.status_code == status.HTTP_201_CREATED
        assert Referral.objects.filter(referrer=referrer).count() == 1

    def test_blank_code_is_fine_and_creates_no_referral(self, api_client):
        res = register(api_client, referral_code="")

        assert res.status_code == status.HTTP_201_CREATED
        assert not Referral.objects.exists()

    @pytest.mark.parametrize(
        "bad", ["hello", "REF12", "REF00000A", "XYZ000001", "REF-000001"]
    )
    def test_malformed_code_is_rejected_and_nothing_is_created(self, api_client, bad):
        welcome_template()

        res = register(api_client, referral_code=bad)

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "referral_code" in res.data
        assert "Invalid referral code format" in str(res.data["referral_code"][0])
        assert not User.objects.filter(email="new@example.com").exists()
        assert not Referral.objects.exists()
        assert not Coupon.objects.filter(is_personal=True).exists()

    def test_code_for_a_nonexistent_user_is_rejected(self, api_client):
        res = register(api_client, referral_code="REF999999")

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "Referral code not found" in str(res.data["referral_code"][0])
        assert not User.objects.filter(email="new@example.com").exists()
        assert not Referral.objects.exists()

    def test_code_for_a_deactivated_user_is_rejected(self, api_client):
        referrer = make_user()
        referrer.is_active = False
        referrer.save(update_fields=["is_active"])

        res = register(api_client, referral_code=referrer.profile.referral_code)

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert not User.objects.filter(email="new@example.com").exists()

    def test_other_validation_errors_still_leave_no_referral(self, api_client):
        referrer = make_user()

        res = register(
            api_client, password="123", referral_code=referrer.profile.referral_code
        )

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert not Referral.objects.exists()

    def test_without_a_referral_template_the_referral_is_kept_but_unrewarded(
        self, api_client
    ):
        referrer = make_user()

        with patch("accounts.views.notify") as notify:
            res = register(api_client, referral_code=referrer.profile.referral_code)

        assert res.status_code == status.HTTP_201_CREATED
        referral = Referral.objects.get(referrer=referrer)
        # Left un-issued, so the reward can still be given once a template exists.
        assert referral.referrer_reward_issued is False
        notify.assert_not_called()
        assert not Coupon.objects.filter(assigned_user=referrer).exists()

    def test_a_reward_failure_never_fails_the_registration(self, api_client):
        referral_template()
        referrer = make_user()

        with patch("accounts.views.process_referrer_reward", side_effect=RuntimeError):
            res = register(api_client, referral_code=referrer.profile.referral_code)

        assert res.status_code == status.HTTP_201_CREATED
        assert Referral.objects.filter(referrer=referrer).exists()

    def test_referrer_is_emailed_the_code_even_if_opted_out_of_promotions(
        self, api_client, run_email_tasks, mailoutbox
    ):
        referral_template()
        referrer = make_user(promotions=False, first_name="Mina")

        register(api_client, referral_code=referrer.profile.referral_code)

        reward = Coupon.objects.get(assigned_user=referrer)
        mails = [m for m in mailoutbox if referrer.email in m.to]
        assert len(mails) == 1
        assert reward.code in mails[0].body
        assert "Sara" in mails[0].body
        assert "Mina" in mails[0].body


@pytest.mark.django_db
class TestReferrerRewardIsIssuedOnce:
    def make_referral(self):
        return Referral.objects.create(
            referrer=make_user(), referred_user=make_user("friend@example.com")
        )

    def test_reprocessing_does_not_issue_a_second_reward(self):
        referral_template()
        referral = self.make_referral()

        first = process_referrer_reward(referral)
        second = process_referrer_reward(referral)
        third = process_referrer_reward(Referral.objects.get(pk=referral.pk))

        assert first is not None
        assert second is None and third is None
        assert Coupon.objects.filter(assigned_user=referral.referrer).count() == 1

    def test_the_guard_reads_the_database_not_a_stale_object(self):
        referral_template()
        referral = self.make_referral()
        stale = Referral.objects.get(pk=referral.pk)

        process_referrer_reward(referral)
        # `stale` still says referrer_reward_issued=False in memory.
        assert stale.referrer_reward_issued is False
        assert process_referrer_reward(stale) is None
        assert Coupon.objects.filter(assigned_user=referral.referrer).count() == 1

    def test_reward_can_still_go_out_once_a_template_is_configured_later(self):
        referral = self.make_referral()
        assert process_referrer_reward(referral) is None
        assert Referral.objects.get(pk=referral.pk).referrer_reward_issued is False

        referral_template()

        assert process_referrer_reward(referral) is not None
        assert Referral.objects.get(pk=referral.pk).referrer_reward_issued is True

    def test_the_notification_is_sent_once_per_referred_user(self, api_client):
        referral_template()
        referrer = make_user()

        with patch("accounts.views.notify") as notify:
            register(
                api_client,
                "one@example.com",
                referral_code=referrer.profile.referral_code,
            )
            register(
                api_client,
                "two@example.com",
                referral_code=referrer.profile.referral_code,
            )

        # One reward per referred user: two friends, two rewards, two messages.
        assert notify.call_count == 2
        assert Coupon.objects.filter(assigned_user=referrer).count() == 2
        assert Referral.objects.filter(referrer=referrer).count() == 2


@pytest.mark.django_db
class TestReferralRewardTemplate:
    def test_seeded_template_is_persian_and_renders_every_placeholder(self):
        template = NotificationTemplate.objects.get(
            channel=NotificationTemplate.Channel.EMAIL, event=REWARD
        )

        body = template.render(
            {
                "customer_name": "مینا",
                "referred_user_name": "سارا",
                "coupon_code": "REFERRAL-ABCD1234",
            }
        )

        assert template.is_active
        assert "مینا عزیز" in body and "سارا" in body
        assert "REFERRAL-ABCD1234" in body
        assert "{" not in body and "}" not in body
