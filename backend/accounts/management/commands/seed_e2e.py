"""
Prepare a database for the Playwright end-to-end suite (frontend/e2e).

    python manage.py seed_e2e

Idempotent: safe to run before every E2E run. It makes sure the database has
exactly what a browser-driven checkout needs and nothing the test would have to
create itself through the UI:

  * the demo catalogue (runs `seed_shop` if the shop is empty);
  * one verified customer who can log in with email + password, with a saved
    default address in Tehran (so the checkout page has an address to show);
  * one ACTIVE shipping carrier with a table rate for Tehran (the carriers
    migrated into the database are all inactive because the real ones need
    provider credentials, which leaves the checkout with no shipping options).

SAFETY: this creates an account with a known, documented password. It therefore
refuses to run unless settings.DEBUG is True (development / CI settings), so it
cannot be pointed at a production deployment by accident.

The credentials come from the same two environment variables the Playwright
suite reads (E2E_USER_EMAIL / E2E_USER_PASSWORD), so the two always agree.
"""

import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from dashboard.models import Address
from shipping.models import ShippingCarrier, ShippingRate
from shop.models import Product

DEFAULT_EMAIL = "e2e-customer@example.com"
# A throwaway credential for a throwaway test database; never used anywhere real.
DEFAULT_PASSWORD = "E2e-Test-Passw0rd!"  # gitleaks:allow

CARRIER_CODE = ShippingCarrier.Code.POST
RATE_PRICE_RIAL = 150_000  # 15,000 Toman; must be a whole-Toman Rial amount


class Command(BaseCommand):
    help = "Seed the database for the Playwright E2E suite (development/CI only)."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError(
                "seed_e2e creates a user with a known password and only runs "
                "with DEBUG=True (development/CI settings). Refusing."
            )

        if not Product.objects.exists():
            self.stdout.write("Shop is empty; running seed_shop ...")
            call_command("seed_shop", stdout=self.stdout)

        email = os.environ.get("E2E_USER_EMAIL", DEFAULT_EMAIL)
        password = os.environ.get("E2E_USER_PASSWORD", DEFAULT_PASSWORD)

        user_model = get_user_model()
        user = user_model.objects.filter(email=email).first()
        if user is None:
            user = user_model.objects.create_user(
                email=email, password=password, is_verified=True
            )
            created = True
        else:
            # Re-running resets the credential and state a previous run (or a
            # developer poking around) may have changed.
            user.set_password(password)
            user.is_active = True
            user.is_verified = True
            user.save(update_fields=["password", "is_active", "is_verified"])
            created = False

        Address.objects.update_or_create(
            user=user,
            address_line="Valiasr St, No. 42",
            defaults={
                "first_name": "Sara",
                "last_name": "Ahmadi",
                "phone": "09123456789",
                "apartment": "Unit 3",
                "city": "Tehran",
                "province": "tehran",
                "postal_code": "1234567890",
                "country": "IR",
                "is_default": True,
            },
        )

        carrier = ShippingCarrier.objects.get(code=CARRIER_CODE)
        if not carrier.is_active:
            carrier.is_active = True
            carrier.save(update_fields=["is_active"])
        ShippingRate.objects.update_or_create(
            carrier=carrier,
            province="tehran",
            city="",
            min_weight_g=0,
            defaults={
                "max_weight_g": 1_000_000,
                "price": RATE_PRICE_RIAL,
                "estimated_days_min": 2,
                "estimated_days_max": 4,
                "is_active": True,
            },
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"E2E data ready: customer {email} "
                f"({'created' if created else 'reset'}), "
                f"{Product.objects.count()} products, "
                f"carrier '{CARRIER_CODE}' active with a Tehran rate."
            )
        )
