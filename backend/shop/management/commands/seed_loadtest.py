"""
Prepare a database for the k6 load tests (backend/loadtests/).

    LOADTEST_ALLOW=true DJANGO_SETTINGS_MODULE=core.settings.loadtest \
        python manage.py seed_loadtest --products 5000

Idempotent. It will only run under core.settings.loadtest (settings.LOADTEST_MODE),
so it can never inflate a real catalogue.

A load test against 29 demo products tells you nothing about query performance:
every plan is a sequential scan of a handful of rows. So this:

  1. runs `seed_shop` if the shop is empty (real categories, brands, products);
  2. grows the catalogue to --products by cloning those products with varied
     names, prices, skin types, categories and flags, plus 1-3 variants each,
     and rebuilds the full-text search vectors (the GIN index is what ?search= hits);
  3. gives every variant a huge stock, so a long checkout test measures checkout
     work, not "out of stock" rejections (it still goes through the real
     select_for_update stock reservation);
  4. makes sure an active carrier with a table rate for Tehran exists, which the
     checkout flow needs for shipping.
"""

import random

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from shipping.models import ShippingCarrier, ShippingRate
from shop.models import Product, ProductVariant
from shop.search import refresh_product_search_vectors

DEFAULT_PRODUCTS = 5000
DEFAULT_STOCK = 10_000_000
RATE_PRICE_RIAL = 150_000
CLONE_PREFIX = "lt-"  # slug/sku prefix marking generated rows

_NOT_COPIED = {"id", "slug", "search_vector", "created_at", "thumbnail"}


class Command(BaseCommand):
    help = "Seed the database for the k6 load tests (load-test settings only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--products",
            type=int,
            default=DEFAULT_PRODUCTS,
            help=f"total catalogue size to reach (default {DEFAULT_PRODUCTS})",
        )
        parser.add_argument(
            "--stock",
            type=int,
            default=DEFAULT_STOCK,
            help=f"stock given to every variant (default {DEFAULT_STOCK:,})",
        )
        parser.add_argument("--seed", type=int, default=12345, help="RNG seed")

    def handle(self, *args, **options):
        if not getattr(settings, "LOADTEST_MODE", False):
            raise CommandError(
                "seed_loadtest only runs under DJANGO_SETTINGS_MODULE="
                "core.settings.loadtest (with LOADTEST_ALLOW=true): it bulk-creates "
                "thousands of products and must never touch a real catalogue."
            )

        if not Product.objects.exists():
            self.stdout.write("Shop is empty; running seed_shop ...")
            call_command("seed_shop", stdout=self.stdout)

        created = self._grow_catalogue(
            options["products"], random.Random(options["seed"])
        )
        refreshed = refresh_product_search_vectors()
        Product.objects.update(stock=options["stock"])
        ProductVariant.objects.update(stock=options["stock"], is_active=True)
        self._ensure_shipping()
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE")  # fresh planner statistics after the bulk load

        variants = ProductVariant.objects.count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Load-test data ready: {Product.objects.count()} products "
                f"({created} generated), {variants} variants, stock "
                f"{options['stock']:,} each, {refreshed} search vectors rebuilt."
            )
        )

    @transaction.atomic
    def _grow_catalogue(self, target, rng):
        have = Product.objects.count()
        if have >= target:
            return 0
        templates = list(
            Product.objects.exclude(slug__startswith=CLONE_PREFIX).order_by("pk")
        )
        if not templates:
            raise CommandError("No template products to clone from; run seed_shop.")
        skin_types = [c for c, _ in Product._meta.get_field("skin_type").choices] + [""]
        copied = [
            f.attname
            for f in Product._meta.concrete_fields
            if f.name not in _NOT_COPIED
        ]

        start = Product.objects.filter(slug__startswith=CLONE_PREFIX).count()
        products = []
        for n in range(start, start + (target - have)):
            t = templates[n % len(templates)]
            fields = {name: getattr(t, name) for name in copied}
            # Whole-Toman prices (multiples of 10 Rial), spread around the template's.
            price = max(10_000, round(t.price * rng.uniform(0.5, 2.0), -4))
            fields.update(
                name=f"{t.name} {n + 1}",
                slug=f"{CLONE_PREFIX}{n + 1}",
                price=price,
                original_price=price if rng.random() < 0.7 else round(price * 1.25, -4),
                skin_type=rng.choice(skin_types),
                is_vegan=rng.random() < 0.35,
                is_cruelty_free=rng.random() < 0.5,
                is_new=rng.random() < 0.15,
                is_sale=rng.random() < 0.2,
                rating=round(rng.uniform(2.5, 5.0), 1),
                reviews_count=rng.randint(0, 800),
            )
            products.append(Product(**fields))
        Product.objects.bulk_create(products, batch_size=500)

        new = list(
            Product.objects.filter(slug__startswith=CLONE_PREFIX).order_by("pk")
        )[start:]
        variants = []
        for product in new:
            for k in range(rng.randint(1, 3)):
                variants.append(
                    ProductVariant(
                        product=product,
                        sku=f"{CLONE_PREFIX}{product.pk}-{k + 1}",
                        price=product.price + k * 20_000,
                        original_price=product.original_price,
                        weight_g=rng.choice([50, 100, 150, 250, 400]),
                        volume_ml=rng.choice([30, 50, 100, 200]),
                        stock=0,
                    )
                )
        ProductVariant.objects.bulk_create(variants, batch_size=1000)
        return len(products)

    def _ensure_shipping(self):
        carrier = ShippingCarrier.objects.get(code=ShippingCarrier.Code.POST)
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
