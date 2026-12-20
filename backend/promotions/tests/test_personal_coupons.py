"""
Redeeming personal (per-user) coupons and campaign templates through
validate_coupon — the choke point checkout also re-runs.
"""

import pytest
from django.contrib.auth import get_user_model

from promotions.services import (
    issue_referral_reward_coupon,
    issue_welcome_coupon,
    validate_coupon,
)
from promotions.tests.factories import (
    make_completed_redemption,
    make_priced_cart,
    make_saved_coupon,
)

User = get_user_model()
INVALID = "Invalid coupon code."


def make_user(email):
    return User.objects.create_user(email=email, password="TestPass123!")


@pytest.fixture
def owner(db):
    return make_user("owner@example.com")


@pytest.fixture
def other(db):
    return make_user("other@example.com")


@pytest.fixture
def personal(owner):
    make_saved_coupon(code="WELCOME-TEMPLATE", is_welcome_coupon=True)
    return issue_welcome_coupon(owner)


@pytest.mark.django_db
class TestPersonalCoupons:
    def test_the_assigned_user_can_use_it(self, owner, personal):
        cart = make_priced_cart(owner, 1_000_000)

        result = validate_coupon(personal.code, owner, cart)

        assert result.valid and result.coupon == personal
        assert result.discount_amount == 200_000

    def test_anyone_else_gets_the_same_answer_as_for_an_unknown_code(
        self, owner, other, personal
    ):
        cart = make_priced_cart(other, 1_000_000)

        leaked = validate_coupon(personal.code, other, cart)
        unknown = validate_coupon("NO-SUCH-CODE", other, cart)

        assert not leaked.valid
        assert leaked.error == unknown.error == INVALID

    def test_it_is_single_use(self, owner, personal):
        make_completed_redemption(personal, owner)
        cart = make_priced_cart(owner, 1_000_000)

        result = validate_coupon(personal.code, owner, cart)

        assert not result.valid

    def test_deleting_the_user_does_not_turn_it_into_a_public_coupon(
        self, owner, other, personal
    ):
        owner.delete()
        personal.refresh_from_db()
        assert personal.assigned_user is None and personal.is_personal
        cart = make_priced_cart(other, 1_000_000)

        assert not validate_coupon(personal.code, other, cart).valid


@pytest.mark.django_db
class TestTemplatesAreNotRedeemable:
    @pytest.mark.parametrize("flag", ["is_welcome_coupon", "is_referral_reward_coupon"])
    def test_a_template_cannot_be_used_directly(self, owner, flag):
        template = make_saved_coupon(code="TEMPLATE", **{flag: True})
        cart = make_priced_cart(owner, 1_000_000)

        result = validate_coupon(template.code, owner, cart)

        assert not result.valid
        assert result.error == INVALID

    def test_issuing_needs_an_active_template(self, owner):
        assert issue_welcome_coupon(owner) is None
        assert issue_referral_reward_coupon(owner) is None
        make_saved_coupon(code="T", is_referral_reward_coupon=True, is_active=False)
        assert issue_referral_reward_coupon(owner) is None
