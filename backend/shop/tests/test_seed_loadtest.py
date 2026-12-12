"""
`manage.py seed_loadtest` bulk-creates thousands of products and gives every variant a huge stock,
so the guard that keeps it away from a real catalogue is the first thing to pin; then that it
produces what the k6 scripts rely on, and that re-running it is harmless.
"""

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from shipping.models import ShippingCarrier, ShippingRate
from shop.models import Product, ProductVariant


@pytest.fixture
def loadtest_mode(settings):
    settings.LOADTEST_MODE = True


@pytest.mark.django_db
class TestSeedLoadtest:
    def test_refuses_to_run_outside_the_loadtest_settings(self):
        with pytest.raises(CommandError, match="core.settings.loadtest"):
            call_command("seed_loadtest", products=60)
        assert not Product.objects.exists()

    def test_grows_the_catalogue_with_variants_stock_and_search_vectors(
        self, loadtest_mode
    ):
        call_command("seed_loadtest", products=80, stock=777)

        assert Product.objects.count() == 80
        assert not Product.objects.filter(search_vector__isnull=True).exists()
        variants = ProductVariant.objects.all()
        assert variants.count() >= 80
        assert set(variants.values_list("stock", flat=True)) == {777}
        assert set(Product.objects.values_list("stock", flat=True)) == {777}
        generated = Product.objects.filter(slug__startswith="lt-")
        assert generated.count() > 0
        # Whole-Toman prices (multiples of 10 Rial), like every real price.
        assert not [p for p in generated if p.price % 10]

    def test_enables_checkout_shipping_for_tehran(self, loadtest_mode):
        call_command("seed_loadtest", products=40)

        carrier = ShippingCarrier.objects.get(code=ShippingCarrier.Code.POST)
        assert carrier.is_active
        rate = ShippingRate.objects.get(carrier=carrier, province="tehran")
        assert rate.is_active and rate.price % 10 == 0

    def test_is_idempotent(self, loadtest_mode):
        call_command("seed_loadtest", products=60)
        counts = (Product.objects.count(), ProductVariant.objects.count())

        call_command("seed_loadtest", products=60)

        assert (Product.objects.count(), ProductVariant.objects.count()) == counts
        assert ShippingRate.objects.filter(province="tehran").count() == 1
