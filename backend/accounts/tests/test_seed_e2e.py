"""
`manage.py seed_e2e` prepares the database for the Playwright suite. It creates
an account with a known password, so what matters most here is the safety guard
(never outside DEBUG) and that re-running it is harmless and self-healing.
"""

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

from dashboard.models import Address
from shipping.models import ShippingCarrier, ShippingRate
from shop.models import Product

User = get_user_model()
EMAIL = "e2e-customer@example.com"


@pytest.fixture(autouse=True)
def e2e_credentials(monkeypatch):
    monkeypatch.delenv("E2E_USER_EMAIL", raising=False)
    monkeypatch.delenv("E2E_USER_PASSWORD", raising=False)


@pytest.fixture
def debug_on(settings):
    settings.DEBUG = True


@pytest.mark.django_db
class TestSeedE2E:
    def test_refuses_to_run_when_debug_is_off(self, settings):
        settings.DEBUG = False
        with pytest.raises(CommandError, match="DEBUG=True"):
            call_command("seed_e2e")
        assert not User.objects.filter(email=EMAIL).exists()

    def test_creates_a_customer_who_can_log_in_and_has_a_default_address(
        self, debug_on, client
    ):
        call_command("seed_e2e")

        user = User.objects.get(email=EMAIL)
        assert user.is_verified and user.is_active
        assert user.check_password("E2e-Test-Passw0rd!")
        (address,) = Address.objects.filter(user=user)
        assert (address.province, address.is_default) == ("tehran", True)

    def test_seeds_the_catalogue_when_the_shop_is_empty(self, debug_on):
        assert not Product.objects.exists()
        call_command("seed_e2e")
        assert Product.objects.exists()

    def test_activates_a_carrier_with_a_whole_toman_tehran_rate(self, debug_on):
        call_command("seed_e2e")

        carrier = ShippingCarrier.objects.get(code=ShippingCarrier.Code.POST)
        assert carrier.is_active
        rate = ShippingRate.objects.get(carrier=carrier, province="tehran")
        assert rate.price % 10 == 0 and rate.is_active

    def test_is_idempotent_and_resets_a_changed_password(self, debug_on):
        call_command("seed_e2e")
        user = User.objects.get(email=EMAIL)
        user.set_password("changed-by-a-developer")
        user.is_active = False
        user.save()

        call_command("seed_e2e")

        user.refresh_from_db()
        assert user.check_password("E2e-Test-Passw0rd!") and user.is_active
        assert User.objects.filter(email=EMAIL).count() == 1
        assert Address.objects.filter(user=user).count() == 1
        assert ShippingRate.objects.filter(province="tehran").count() == 1

    def test_credentials_come_from_the_environment_the_playwright_suite_reads(
        self, debug_on, monkeypatch
    ):
        monkeypatch.setenv("E2E_USER_EMAIL", "someone-else@example.com")
        monkeypatch.setenv("E2E_USER_PASSWORD", "Another-Passw0rd!")

        call_command("seed_e2e")

        user = User.objects.get(email="someone-else@example.com")
        assert user.check_password("Another-Passw0rd!")
