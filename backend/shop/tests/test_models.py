import datetime
from datetime import timedelta
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from django.utils.text import slugify

from promotions.models import FlashSale
from shop.models import (
    Brand,
    Category,
    Color,
    HairType,
    Product,
    ProductColor,
    ProductGender,
    ProductVariant,
    Review,
    SkinType,
    StockAlertSubscription,
    StockMovement,
)
from shop.tests.factories import (
    BrandFactory,
    CategoryFactory,
    ColorFactory,
    ProductColorFactory,
    ProductFactory,
    ProductVariantFactory,
    ReviewFactory,
    StockMovementFactory,
    UserFactory,
)


# ═══════════════════════════════════════════════════════════════════════════════
# Category
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestCategoryModel:

    def test_str_returns_name(self):
        cat = CategoryFactory.build(name="Electronics")
        assert str(cat) == "Electronics"

    def test_slug_auto_generated_from_name(self, db):
        cat = CategoryFactory(name="Home & Kitchen")
        assert cat.slug == slugify("Home & Kitchen")

    def test_explicit_slug_is_respected(self, db):
        cat = CategoryFactory(name="Electronics", slug="my-custom-slug")
        assert cat.slug == "my-custom-slug"

    def test_parent_child_relationship(self, db):
        parent = CategoryFactory(name="Electronics")
        child = CategoryFactory(name="Smartphones", parent=parent)

        assert child.parent == parent
        assert child in parent.children.all()

    def test_parent_is_nullable(self, db):
        cat = CategoryFactory()
        assert cat.parent is None

    def test_ordering_is_alphabetical(self, db):
        CategoryFactory(name="Zebra")
        CategoryFactory(name="Apple")
        CategoryFactory(name="Mango")
        names = list(Category.objects.values_list("name", flat=True))
        assert names == sorted(names)

    def test_created_at_is_set(self, db):
        cat = CategoryFactory()
        assert cat.created_at is not None


# ═══════════════════════════════════════════════════════════════════════════════
# Brand
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestBrandModel:

    def test_str_returns_name(self):
        brand = BrandFactory.build(name="Nike")
        assert str(brand) == "Nike"

    def test_slug_auto_generated(self, db):
        brand = BrandFactory(name="Under Armour")
        assert brand.slug == "under-armour"

    def test_slug_uniqueness_enforced_at_db(self, db):
        BrandFactory(name="Nike", slug="nike")
        with pytest.raises(Exception):
            BrandFactory(name="Nike2", slug="nike")  # duplicate slug → DB error


# ═══════════════════════════════════════════════════════════════════════════════
# Color
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestColorModel:

    def test_str_includes_name_and_hex(self, db):
        color = ColorFactory(name="Black", hex_code="#000000")
        assert str(color) == "Black (#000000)"

    def test_ordering_is_alphabetical(self, db):
        ColorFactory(name="Yellow")
        ColorFactory(name="Blue")
        names = list(Color.objects.values_list("name", flat=True))
        assert names == sorted(names)


# ═══════════════════════════════════════════════════════════════════════════════
# Product
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestProductModel:

    def test_str_returns_name(self):
        product = ProductFactory.build(name="Wireless Headphones")
        assert str(product) == "Wireless Headphones"

    def test_slug_auto_generated(self, db):
        product = ProductFactory(name="Smart Watch Pro")
        assert product.slug == "smart-watch-pro"

    def test_slug_collision_resolved_with_counter(self, db):
        p1 = ProductFactory(name="Cool Shoes")
        # Force a second product with the same base slug
        p2 = Product.objects.create(
            name="Cool Shoes",
            price=990_000,
            stock=10,
        )
        assert p2.slug == "cool-shoes-1"

        p3 = Product.objects.create(name="Cool Shoes", price=990_000, stock=5)
        assert p3.slug == "cool-shoes-2"

    def test_discount_percent_when_on_sale(self, db):
        product = ProductFactory(price=800_000, original_price=1_000_000)
        assert product.discount_percent == 20

    def test_discount_percent_zero_when_no_original_price(self, db):
        product = ProductFactory(price=800_000, original_price=None)
        assert product.discount_percent == 0

    def test_discount_percent_zero_when_price_equals_original(self, db):
        product = ProductFactory(price=1_000_000, original_price=1_000_000)
        assert product.discount_percent == 0

    def test_ordering_newest_first(self, db):
        p1 = ProductFactory(name="Old Product")
        p2 = ProductFactory(name="New Product")
        products = list(Product.objects.all())
        assert products[0] == p2  # newest first

    def test_is_new_default_false(self, db):
        product = ProductFactory()
        assert product.is_new is False

    def test_is_sale_default_false(self, db):
        product = ProductFactory()
        assert product.is_sale is False

    # ── cruelty-free / vegan / organic badges ───────────────────────────────

    def test_certification_flags_default_false_on_fresh_product(self, db):
        """
        All three default False (unverified/unclaimed by default) — a
        product should only show these badges once genuinely confirmed
        by an admin, not opt-in-by-default.
        """
        product = ProductFactory()
        assert product.is_cruelty_free is False
        assert product.is_vegan is False
        assert product.is_organic is False

    def test_is_cruelty_free_can_be_toggled_independently(self, db):
        product = ProductFactory(is_cruelty_free=True)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.is_cruelty_free is True
        # The other two flags remain untouched by toggling this one.
        assert product.is_vegan is False
        assert product.is_organic is False

    def test_is_vegan_can_be_toggled_independently(self, db):
        product = ProductFactory(is_vegan=True)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.is_vegan is True
        assert product.is_cruelty_free is False
        assert product.is_organic is False

    def test_is_organic_can_be_toggled_independently(self, db):
        product = ProductFactory(is_organic=True)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.is_organic is True
        assert product.is_cruelty_free is False
        assert product.is_vegan is False

    def test_all_three_certification_flags_can_be_true_simultaneously(self, db):
        """No mutual exclusivity constraint — a product can genuinely be all three."""
        product = ProductFactory(is_cruelty_free=True, is_vegan=True, is_organic=True)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.is_cruelty_free is True
        assert product.is_vegan is True
        assert product.is_organic is True

    def test_stock_can_be_zero(self, db):
        product = ProductFactory(stock=0)
        assert product.stock == 0

    # ── ingredients ──────────────────────────────────────────────────────────

    def test_ingredients_stores_and_retrieves_long_inci_list_without_truncation(
        self, db
    ):
        """
        A realistic INCI (International Nomenclature of Cosmetic
        Ingredients) list: a long, comma-separated technical ingredient
        list, well over a few hundred characters. Must round-trip
        through the DB exactly, with no truncation — this is plain
        storage/display only (no structured parsing, no search
        indexing) per this task's scope.
        """
        inci_list = (
            "Aqua/Water/Eau, Glycerin, Butylene Glycol, Niacinamide, "
            "1,2-Hexanediol, Panthenol, Sodium Hyaluronate, Betaine, "
            "Centella Asiatica Leaf Water, Camellia Sinensis Leaf Extract, "
            "Sodium Polyacrylate, Ethylhexylglycerin, Carbomer, "
            "Polysorbate 20, Disodium EDTA, Allantoin, Tocopherol, "
            "Adenosine, Sodium Hydroxide, Madecassoside, "
            "Zinc PCA, Panax Ginseng Root Extract, Portulaca Oleracea Extract, "
            "Houttuynia Cordata Extract, Hydrolyzed Hyaluronic Acid, "
            "Sodium Hyaluronate Crosspolymer, Fragrance/Parfum, Citric Acid, "
            "Sodium Citrate, Xanthan Gum, Caprylyl Glycol, "
            "1,2-Hexanediol, Beta-Glucan, Arginine, Serine, Threonine, "
            "Glutamic Acid, Lysine HCl, Aspartic Acid, Alanine, "
            "Trisodium Ethylenediamine Disuccinate."
        )
        assert len(inci_list) > 500  # confirm this is genuinely long

        product = ProductFactory(ingredients=inci_list)
        product.refresh_from_db()

        assert product.ingredients == inci_list
        assert len(product.ingredients) == len(inci_list)

    def test_ingredients_blank_is_valid(self, db):
        product = ProductFactory(ingredients="")
        product.full_clean()  # must not raise
        assert product.ingredients == ""

    # ── country_of_origin ────────────────────────────────────────────────────

    def test_country_of_origin_saves_and_retrieves(self, db):
        product = ProductFactory(country_of_origin="South Korea")
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.country_of_origin == "South Korea"

    def test_country_of_origin_blank_is_valid(self, db):
        """
        Free text, no choices list, no default — plenty of products
        (or admins who haven't gotten to it yet) legitimately have no
        recorded origin.
        """
        product = ProductFactory(country_of_origin="")
        product.full_clean()  # must not raise
        assert product.country_of_origin == ""

    # ── irc_regulatory_code ──────────────────────────────────────────────────

    def test_irc_regulatory_code_saves_and_retrieves(self, db):
        product = ProductFactory(irc_regulatory_code="IRC-1404-00281773")
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.irc_regulatory_code == "IRC-1404-00281773"

    def test_irc_regulatory_code_blank_is_valid(self, db):
        """
        Genuinely optional: not every product legally requires an IRC
        code, and this task doesn't yet enforce that products which DO
        require one have it set (that's the future admin verification
        workflow, Task 3.2.1.13).
        """
        product = ProductFactory(irc_regulatory_code="")
        product.full_clean()  # must not raise
        assert product.irc_regulatory_code == ""

    # ── regulatory_verified / REQUIRE_REGULATORY_VERIFICATION guard ─────────

    def test_regulatory_verified_defaults_false(self, db):
        product = ProductFactory()
        assert product.regulatory_verified is False

    def test_guard_off_by_default_unverified_code_still_passes(self, db):
        """
        REQUIRE_REGULATORY_VERIFICATION defaults to False — a product
        with a code but regulatory_verified=False must still pass
        full_clean() when the guard isn't enabled.
        """
        product = ProductFactory(
            irc_regulatory_code="IRC-1404-00281773", regulatory_verified=False
        )
        product.full_clean()  # must not raise

    @override_settings(REQUIRE_REGULATORY_VERIFICATION=True)
    def test_guard_enabled_unverified_code_fails_full_clean(self, db):
        product = ProductFactory(
            irc_regulatory_code="IRC-1404-00281773", regulatory_verified=False
        )
        with pytest.raises(ValidationError) as exc_info:
            product.full_clean()
        assert "regulatory_verified" in exc_info.value.message_dict

    @override_settings(REQUIRE_REGULATORY_VERIFICATION=True)
    def test_guard_enabled_verified_code_passes_full_clean(self, db):
        product = ProductFactory(
            irc_regulatory_code="IRC-1404-00281773", regulatory_verified=True
        )
        product.full_clean()  # must not raise

    @override_settings(REQUIRE_REGULATORY_VERIFICATION=True)
    def test_guard_enabled_no_code_at_all_still_passes(self, db):
        """
        Proves the guard doesn't make IRC codes universally mandatory:
        a product with NO code entered at all — regardless of
        regulatory_verified — must still pass full_clean() even with
        the guard enabled. Only claimed-but-unverified codes are
        blocked.
        """
        product = ProductFactory(irc_regulatory_code="", regulatory_verified=False)
        product.full_clean()  # must not raise

    # ── usage_instructions / warnings ────────────────────────────────────────

    def test_usage_instructions_and_warnings_save_and_retrieve_independently(self, db):
        """
        Two separate fields, not one combined field — confirm they
        store/retrieve independently without interfering with each
        other (e.g. one overwriting or concatenating into the other).
        """
        usage_text = (
            "Apply a thin layer to clean, dry skin every morning and evening. "
            "Follow with moisturizer and, during the day, sunscreen."
        )
        warning_text = (
            "For external use only. Perform a patch test 24 hours before first "
            "use. Discontinue use if irritation, redness, or itching occurs. "
            "Avoid contact with eyes. Keep out of reach of children."
        )

        product = ProductFactory(usage_instructions=usage_text, warnings=warning_text)
        product.full_clean()  # must not raise
        product.refresh_from_db()

        assert product.usage_instructions == usage_text
        assert product.warnings == warning_text
        # The two fields must not bleed into each other.
        assert product.usage_instructions != product.warnings
        assert "patch test" not in product.usage_instructions
        assert "moisturizer" not in product.warnings

    def test_usage_instructions_and_warnings_blank_is_valid(self, db):
        product = ProductFactory(usage_instructions="", warnings="")
        product.full_clean()  # must not raise
        assert product.usage_instructions == ""
        assert product.warnings == ""

    def test_one_field_set_other_blank_is_valid(self, db):
        """A product may have only one of the two populated, not both."""
        product = ProductFactory(usage_instructions="Apply nightly.", warnings="")
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.usage_instructions == "Apply nightly."
        assert product.warnings == ""

    # ── gender ───────────────────────────────────────────────────────────────

    def test_gender_defaults_to_unisex_when_not_set(self, db):
        """
        Unlike skin_type/hair_type (blank by default), gender defaults
        to UNISEX — every product realistically has some applicable
        answer, and defaulting to the most inclusive option avoids
        accidentally mis-filtering untagged products.
        """
        product = ProductFactory()  # gender intentionally not passed
        assert product.gender == ProductGender.UNISEX
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.gender == ProductGender.UNISEX

    @pytest.mark.parametrize("choice", [c.value for c in ProductGender])
    def test_saves_with_each_valid_gender_choice(self, db, choice):
        product = ProductFactory(gender=choice)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.gender == choice

    def test_invalid_gender_fails_full_clean(self, db):
        product = ProductFactory(
            gender="nonbinary"
        )  # not a real choice, fits max_length
        with pytest.raises(ValidationError):
            product.full_clean()

    # ── skin_type ────────────────────────────────────────────────────────────

    @pytest.mark.parametrize("choice", [c.value for c in SkinType])
    def test_saves_with_each_valid_skin_type_choice(self, db, choice):
        product = ProductFactory(skin_type=choice)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.skin_type == choice

    def test_blank_skin_type_is_valid(self, db):
        """
        skin_type has no default and blank=True on purpose — not every
        category (haircare, fragrance, tools) has a meaningful skin
        type, so leaving it unset must be valid, not force an
        arbitrary "all" default.
        """
        product = ProductFactory(skin_type="")
        product.full_clean()  # must not raise
        assert product.skin_type == ""

    def test_invalid_skin_type_fails_full_clean(self, db):
        product = ProductFactory(skin_type="glowing")  # not a real choice
        with pytest.raises(ValidationError):
            product.full_clean()

    # ── hair_type ────────────────────────────────────────────────────────────

    @pytest.mark.parametrize("choice", [c.value for c in HairType])
    def test_saves_with_each_valid_hair_type_choice(self, db, choice):
        product = ProductFactory(hair_type=choice)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.hair_type == choice

    def test_blank_hair_type_is_valid(self, db):
        """
        Same rationale as skin_type: no default, blank=True — most
        categories (skincare, fragrance, tools) have no meaningful
        hair type, so leaving it unset must be valid.
        """
        product = ProductFactory(hair_type="")
        product.full_clean()  # must not raise
        assert product.hair_type == ""

    def test_invalid_hair_type_fails_full_clean(self, db):
        product = ProductFactory(hair_type="frizzy")  # not a real choice
        with pytest.raises(ValidationError):
            product.full_clean()

    # ── spf ──────────────────────────────────────────────────────────────────

    @pytest.mark.parametrize("value", [0, 15, 30, 50, 100])
    def test_saves_with_valid_spf_values(self, db, value):
        product = ProductFactory(spf=value)
        product.full_clean()  # must not raise
        product.refresh_from_db()
        assert product.spf == value

    def test_spf_none_is_valid(self, db):
        """
        spf is nullable (not just blank) since it's numeric: None means
        genuinely "not applicable" (most makeup remover, most
        haircare), distinct from 0 which would mean "SPF 0 / no
        protection".
        """
        product = ProductFactory(spf=None)
        product.full_clean()  # must not raise
        assert product.spf is None

    def test_spf_above_max_bound_fails_full_clean(self, db):
        product = ProductFactory(spf=101)  # over the MaxValueValidator(100) bound
        with pytest.raises(ValidationError):
            product.full_clean()


# ═══════════════════════════════════════════════════════════════════════════════
# ProductColor
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestProductColorModel:

    def test_str_representation(self, db):
        pc = ProductColorFactory()
        assert pc.product.name in str(pc)
        assert pc.color.name in str(pc)

    def test_unique_together_enforced(self, db):
        pc = ProductColorFactory()
        with pytest.raises(Exception):
            ProductColorFactory(product=pc.product, color=pc.color)


# ═══════════════════════════════════════════════════════════════════════════════
# ProductVariant
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestProductVariantModel:

    def test_variant_can_be_created_linked_to_existing_product(self, db):
        product = ProductFactory(name="Matte Foundation")
        variant = ProductVariantFactory(
            product=product, sku="FOUND-SHADE-30", price=250_000, stock=15
        )

        assert variant.pk is not None
        assert variant.product_id == product.id
        assert variant.sku == "FOUND-SHADE-30"
        assert variant.price == 250_000
        assert variant.stock == 15

    def test_str_representation_includes_product_name_and_sku(self, db):
        product = ProductFactory(name="Hydrating Serum")
        variant = ProductVariantFactory(product=product, sku="SERUM-50ML")
        assert str(variant) == "Hydrating Serum — SERUM-50ML"

    def test_str_representation_falls_back_when_sku_blank(self, db):
        product = ProductFactory(name="Lip Tint")
        variant = ProductVariant(product=product, price=100_000, stock=5)
        assert str(variant) == "Lip Tint — unsaved"

    def test_reverse_accessor_via_related_name_variants(self, db):
        product = ProductFactory(name="Setting Powder")
        v1 = ProductVariantFactory(product=product)
        v2 = ProductVariantFactory(product=product)

        fetched_product = Product.objects.get(pk=product.pk)
        variant_ids = set(fetched_product.variants.all().values_list("id", flat=True))
        assert variant_ids == {v1.id, v2.id}

    def test_color_is_optional(self, db):
        variant = ProductVariantFactory(color=None)
        assert variant.color is None

    def test_deleting_color_sets_variant_color_to_null(self, db):
        color = ColorFactory()
        variant = ProductVariantFactory(color=color)
        color.delete()
        variant.refresh_from_db()
        assert variant.color is None

    def test_deleting_product_cascades_to_variant(self, db):
        product = ProductFactory()
        variant = ProductVariantFactory(product=product)
        variant_id = variant.id
        product.delete()
        assert ProductVariant.objects.filter(id=variant_id).count() == 0

    def test_is_active_defaults_to_true(self, db):
        variant = ProductVariantFactory()
        assert variant.is_active is True

    def test_sku_uniqueness_enforced_at_db(self, db):
        ProductVariantFactory(sku="UNIQUE-SKU-1")
        with pytest.raises(Exception):
            ProductVariantFactory(sku="UNIQUE-SKU-1")

    def test_sku_auto_generated_when_blank(self, db):
        product = ProductFactory(name="Auto SKU Product")
        variant = ProductVariantFactory(product=product, sku="")
        assert variant.sku != ""
        assert variant.sku is not None

    def test_explicit_sku_is_respected(self, db):
        variant = ProductVariantFactory(sku="MY-CUSTOM-SKU")
        assert variant.sku == "MY-CUSTOM-SKU"

    def test_sku_auto_generated_format_uses_category_brand_and_product_id(self, db):
        category = CategoryFactory(name="Cosmetics")
        brand = BrandFactory(name="Glow")
        product = ProductFactory(category=category, brand=brand)
        variant = ProductVariantFactory(product=product, sku="")
        assert variant.sku == f"COS-GLO-{product.id}"

    def test_sku_auto_generated_falls_back_when_no_category_or_brand(self, db):
        product = ProductFactory(category=None, brand=None)
        variant = ProductVariantFactory(product=product, sku="")
        assert variant.sku == f"GEN-UNK-{product.id}"

    def test_sku_collision_resolved_with_counter(self, db):
        """
        Two variants generated for the SAME product (and therefore the
        same base category/brand/product-id SKU) must resolve their
        collision via the same counter-suffix pattern already used by
        Product.slug generation.
        """
        category = CategoryFactory(name="Skincare")
        brand = BrandFactory(name="Luxe")
        product = ProductFactory(category=category, brand=brand)

        v1 = ProductVariantFactory(product=product, sku="")
        assert v1.sku == f"SKI-LUX-{product.id}"

        # Force a second variant for the SAME product (so it would
        # naturally generate the identical base SKU) to prove the
        # collision-avoidance loop kicks in.
        v2 = ProductVariant.objects.create(product=product, price=150_000, stock=5)
        assert v2.sku == f"SKI-LUX-{product.id}-1"

        v3 = ProductVariant.objects.create(product=product, price=200_000, stock=3)
        assert v3.sku == f"SKI-LUX-{product.id}-2"

    def test_sku_not_regenerated_on_subsequent_save(self, db):
        """Saving an already-SKU'd variant again must not change its SKU."""
        variant = ProductVariantFactory(sku="")
        original_sku = variant.sku
        variant.stock = variant.stock + 1
        variant.save()
        assert variant.sku == original_sku

    # ── barcode: EAN-13 validation ──────────────────────────────────────────

    def test_valid_ean13_barcode_passes_full_clean(self, db):
        variant = ProductVariantFactory(barcode="4006381333931")
        variant.full_clean()  # must not raise

    def test_ean13_barcode_with_wrong_checksum_fails_full_clean(self, db):
        variant = ProductVariantFactory(barcode="4006381333932")  # bad check digit
        with pytest.raises(ValidationError):
            variant.full_clean()

    def test_non_13_digit_barcode_fails_full_clean(self, db):
        for bad_value in ["12345", "400638133393112", "40063813393a1"]:
            variant = ProductVariantFactory(barcode=bad_value)
            with pytest.raises(ValidationError):
                variant.full_clean()

    def test_blank_barcode_passes_full_clean(self, db):
        variant = ProductVariantFactory(barcode="")
        variant.full_clean()  # must not raise — barcode remains optional

    def test_barcode_validator_does_not_run_on_bare_save(self, db):
        """
        Field validators (including validate_ean13) only run via
        full_clean(), never on a bare .save()/.objects.create() — this
        is standard Django behavior, not a bug. A malformed barcode
        written directly via .save() is NOT rejected; only ModelForm
        (Django admin) / DRF serializer / explicit full_clean() paths
        enforce it.
        """
        variant = ProductVariantFactory(barcode="not-a-valid-barcode")
        variant.save()  # must NOT raise, unlike full_clean() above
        variant.refresh_from_db()
        assert variant.barcode == "not-a-valid-barcode"

    # ── volume_ml / weight_g ─────────────────────────────────────────────────

    def test_volume_ml_set_weight_g_null(self, db):
        """The common liquid case: a 30ml serum has volume, no weight."""
        variant = ProductVariantFactory(volume_ml=30, weight_g=None)
        variant.full_clean()  # must not raise
        variant.refresh_from_db()
        assert variant.volume_ml == 30
        assert variant.weight_g is None

    def test_weight_g_set_volume_ml_null(self, db):
        """The common solid case: a pressed powder has weight, no volume."""
        variant = ProductVariantFactory(volume_ml=None, weight_g=12)
        variant.full_clean()  # must not raise
        variant.refresh_from_db()
        assert variant.volume_ml is None
        assert variant.weight_g == 12

    def test_both_volume_ml_and_weight_g_null(self, db):
        """
        Deliberately permissive: a color-only variant (e.g. an
        eyeshadow palette shade with no size variation) may need
        neither dimension recorded — this must remain valid, not be
        forced into picking one.
        """
        variant = ProductVariantFactory(volume_ml=None, weight_g=None)
        variant.full_clean()  # must not raise
        variant.refresh_from_db()
        assert variant.volume_ml is None
        assert variant.weight_g is None

    def test_both_volume_ml_and_weight_g_set(self, db):
        """
        No "exactly one must be set" constraint exists on purpose — a
        variant with both dimensions recorded must also be valid.
        """
        variant = ProductVariantFactory(volume_ml=50, weight_g=75)
        variant.full_clean()  # must not raise
        variant.refresh_from_db()
        assert variant.volume_ml == 50
        assert variant.weight_g == 75

    # ── manufacture_date / expiration_date ──────────────────────────────────

    def test_expiration_after_manufacture_date_passes_full_clean(self, db):
        variant = ProductVariantFactory(
            manufacture_date=datetime.date(2026, 1, 1),
            expiration_date=datetime.date(2028, 1, 1),
        )
        variant.full_clean()  # must not raise
        variant.refresh_from_db()
        assert variant.manufacture_date == datetime.date(2026, 1, 1)
        assert variant.expiration_date == datetime.date(2028, 1, 1)

    def test_expiration_before_manufacture_date_fails_full_clean(self, db):
        variant = ProductVariantFactory(
            manufacture_date=datetime.date(2026, 1, 1),
            expiration_date=datetime.date(2025, 1, 1),  # before manufacture
        )
        with pytest.raises(ValidationError) as exc_info:
            variant.full_clean()
        assert "expiration_date" in exc_info.value.message_dict

    def test_expiration_equal_to_manufacture_date_fails_full_clean(self):
        """
        "After" means strictly after — same-day manufacture and
        expiration doesn't make sense for a real product, so equal
        dates must also be rejected, not just earlier ones.
        """
        variant = ProductVariantFactory.build(
            manufacture_date=datetime.date(2026, 1, 1),
            expiration_date=datetime.date(2026, 1, 1),
        )
        with pytest.raises(ValidationError) as exc_info:
            variant.clean()
        assert "expiration_date" in exc_info.value.message_dict

    def test_only_manufacture_date_set_passes_full_clean(self, db):
        """Only one of the two dates set — comparison must be skipped entirely."""
        variant = ProductVariantFactory(
            manufacture_date=datetime.date(2026, 1, 1), expiration_date=None
        )
        variant.full_clean()  # must not raise

    def test_only_expiration_date_set_passes_full_clean(self, db):
        variant = ProductVariantFactory(
            manufacture_date=None, expiration_date=datetime.date(2028, 1, 1)
        )
        variant.full_clean()  # must not raise

    def test_neither_date_set_passes_full_clean(self, db):
        variant = ProductVariantFactory(manufacture_date=None, expiration_date=None)
        variant.full_clean()  # must not raise

    # ── batch_number ─────────────────────────────────────────────────────────

    def test_batch_number_saves_and_retrieves(self, db):
        variant = ProductVariantFactory(batch_number="LOT-2026-0472")
        variant.full_clean()  # must not raise
        variant.refresh_from_db()
        assert variant.batch_number == "LOT-2026-0472"

    def test_batch_number_blank_is_valid(self, db):
        variant = ProductVariantFactory(batch_number="")
        variant.full_clean()  # must not raise
        assert variant.batch_number == ""

    # ── is_low_stock / low_stock_threshold ──────────────────────────────────

    def test_is_low_stock_true_when_stock_below_threshold(self, db):
        variant = ProductVariantFactory(stock=3, low_stock_threshold=5)
        assert variant.is_low_stock is True

    def test_is_low_stock_true_when_stock_exactly_equals_threshold(self, db):
        variant = ProductVariantFactory(stock=5, low_stock_threshold=5)
        assert variant.is_low_stock is True

    def test_is_low_stock_false_when_stock_above_threshold(self, db):
        variant = ProductVariantFactory(stock=6, low_stock_threshold=5)
        assert variant.is_low_stock is False

    def test_is_low_stock_false_when_stock_is_zero(self, db):
        # Zero stock is "out of stock", a distinct state from "low
        # stock" — is_low_stock must not also report True here.
        variant = ProductVariantFactory(stock=0, low_stock_threshold=5)
        assert variant.is_low_stock is False

    def test_low_stock_threshold_defaults_to_five(self, db):
        variant = ProductVariantFactory()
        assert variant.low_stock_threshold == 5

    def test_low_stock_threshold_is_overridable_per_variant(self, db):
        variant = ProductVariantFactory(stock=8, low_stock_threshold=10)
        assert variant.low_stock_threshold == 10
        assert variant.is_low_stock is True


# ═══════════════════════════════════════════════════════════════════════════════
# StockMovement
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestStockMovementModel:

    def test_movement_can_be_created_linked_to_variant(self, db):
        variant = ProductVariantFactory(stock=20)
        movement = StockMovementFactory(
            variant=variant,
            reason=StockMovement.Reason.RESTOCK,
            quantity_delta=10,
            stock_after=30,
        )

        assert movement.pk is not None
        assert movement.variant_id == variant.id
        assert movement.reason == StockMovement.Reason.RESTOCK
        assert movement.quantity_delta == 10
        assert movement.stock_after == 30
        assert movement in variant.stock_movements.all()

    def test_str_representation_is_readable(self, db):
        variant = ProductVariantFactory(sku="SERUM-50ML")
        increase = StockMovementFactory(
            variant=variant, reason=StockMovement.Reason.RESTOCK, quantity_delta=10
        )
        decrease = StockMovementFactory(
            variant=variant, reason=StockMovement.Reason.SALE, quantity_delta=-3
        )

        assert str(increase) == f"{variant} +10 (restock)"
        assert str(decrease) == f"{variant} -3 (sale)"

    def test_actor_related_order_and_note_are_all_optional(self, db):
        # Simulates a future automated expiry-sweep: no admin actor
        # triggered it and no order is involved, only a system reason.
        variant = ProductVariantFactory(stock=0)
        movement = StockMovement.objects.create(
            variant=variant,
            reason=StockMovement.Reason.EXPIRY_SWEEP,
            quantity_delta=-5,
            stock_after=0,
        )

        assert movement.pk is not None
        assert movement.actor is None
        assert movement.related_order is None
        assert movement.note == ""

    def test_actor_and_related_order_can_be_set(self, db):
        from order.models import Order

        user = UserFactory()
        order = Order.objects.create(
            user=user,
            first_name="Jane",
            last_name="Doe",
            email="jane@example.com",
            phone="+15551234567",
            shipping_address="123 Main St",
            shipping_city="Springfield",
            shipping_state="IL",
            shipping_zip="62704",
            shipping_country="US",
            # shipping_cost has no model-level default any more (Task
            # 7.1.1.4 removed the flat $9.99 fallback since it's now
            # always resolved from a ShippingRate at checkout) — this
            # test doesn't go through checkout at all, so it must be
            # supplied explicitly like the other financial fields below.
            shipping_cost=100_000,
            subtotal=1_000_000,
            tax=100_000,
            total=1_100_000,
        )
        movement = StockMovementFactory(
            reason=StockMovement.Reason.CANCELLATION,
            actor=user,
            related_order=order,
            note="Restored after customer cancellation",
        )

        assert movement.actor == user
        assert movement.related_order == order
        assert movement.note == "Restored after customer cancellation"

    def test_actor_set_null_on_user_deletion(self, db):
        user = UserFactory()
        movement = StockMovementFactory(reason=StockMovement.Reason.MANUAL, actor=user)
        user.delete()
        movement.refresh_from_db()
        assert movement.actor is None

    def test_ordering_is_most_recent_first(self, db):
        variant = ProductVariantFactory()
        older = StockMovementFactory(variant=variant)
        newer = StockMovementFactory(variant=variant)
        movements = list(StockMovement.objects.filter(variant=variant))
        assert movements[0] == newer
        assert movements[1] == older

    def test_variant_deletion_cascades_to_movements(self, db):
        variant = ProductVariantFactory()
        movement = StockMovementFactory(variant=variant)
        movement_id = movement.id
        variant.delete()
        assert not StockMovement.objects.filter(id=movement_id).exists()


# ═══════════════════════════════════════════════════════════════════════════════
# StockAlertSubscription
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestStockAlertSubscriptionModel:

    def test_subscription_can_be_created(self, db):
        user = UserFactory(email="jane@example.com")
        variant = ProductVariantFactory(stock=0)
        subscription = StockAlertSubscription.objects.create(user=user, variant=variant)

        assert subscription.pk is not None
        assert subscription.user_id == user.id
        assert subscription.variant_id == variant.id
        assert subscription in variant.alert_subscriptions.all()
        assert subscription in user.stock_alert_subscriptions.all()

    def test_notified_at_defaults_to_none(self, db):
        user = UserFactory()
        variant = ProductVariantFactory(stock=0)
        subscription = StockAlertSubscription.objects.create(user=user, variant=variant)
        assert subscription.notified_at is None

    def test_str_representation_is_readable(self, db):
        user = UserFactory(email="jane@example.com")
        variant = ProductVariantFactory(sku="SERUM-50ML")
        subscription = StockAlertSubscription.objects.create(user=user, variant=variant)
        assert str(subscription) == f"jane@example.com — alert for {variant}"

    def test_duplicate_subscription_raises_integrity_error(self, db):
        """
        Proves the (user, variant) uniqueness constraint exists at the
        DB level. The graceful no-op handling of a repeat subscribe
        attempt is tested at the endpoint layer (Task 4.1.2.2), not
        here — this test only needs to confirm the constraint itself
        would reject a raw duplicate .objects.create() call rather than
        silently allowing it or erroring in some other way.
        """
        user = UserFactory()
        variant = ProductVariantFactory(stock=0)
        StockAlertSubscription.objects.create(user=user, variant=variant)

        with transaction.atomic():
            with pytest.raises(IntegrityError):
                StockAlertSubscription.objects.create(user=user, variant=variant)

    def test_same_variant_can_have_multiple_subscribers(self, db):
        variant = ProductVariantFactory(stock=0)
        user_a = UserFactory(email="a@example.com")
        user_b = UserFactory(email="b@example.com")
        StockAlertSubscription.objects.create(user=user_a, variant=variant)
        StockAlertSubscription.objects.create(user=user_b, variant=variant)
        assert variant.alert_subscriptions.count() == 2

    def test_variant_deletion_cascades_to_subscriptions(self, db):
        user = UserFactory()
        variant = ProductVariantFactory(stock=0)
        subscription = StockAlertSubscription.objects.create(user=user, variant=variant)
        subscription_id = subscription.id
        variant.delete()
        assert not StockAlertSubscription.objects.filter(id=subscription_id).exists()

    def test_user_deletion_cascades_to_subscriptions(self, db):
        user = UserFactory()
        variant = ProductVariantFactory(stock=0)
        subscription = StockAlertSubscription.objects.create(user=user, variant=variant)
        subscription_id = subscription.id
        user.delete()
        assert not StockAlertSubscription.objects.filter(id=subscription_id).exists()


# ═══════════════════════════════════════════════════════════════════════════════
# Review
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestReviewModel:

    def test_str_includes_reviewer_product_and_rating(self, db):
        review = ReviewFactory(name="Alice", rating=5)
        text = str(review)
        assert "Alice" in text
        assert review.product.name in text
        assert "5" in text

    def test_ordering_newest_first(self, db):
        product = ProductFactory()
        r1 = ReviewFactory(product=product)
        r2 = ReviewFactory(product=product)
        reviews = list(Review.objects.filter(product=product))
        assert reviews[0] == r2

    def test_rating_choices_1_to_5(self, db):
        for rating in range(1, 6):
            r = ReviewFactory(rating=rating)
            assert r.rating == rating

    def test_cascade_delete_with_product(self, db):
        review = ReviewFactory()
        product_id = review.product.id
        review.product.delete()
        assert Review.objects.filter(id=review.id).count() == 0

    # ── user FK (Task 1.3.1.2 — nullable, backward-compatible) ──────────────

    def test_review_can_be_created_with_user_none(self, db):
        """
        Backward compatibility: any existing code path that hasn't been
        updated yet (and all pre-migration historical rows) must still be
        able to create/hold a Review with no associated user.
        """
        review = ReviewFactory(user=None)
        assert review.user is None
        assert review.user_id is None
        # `name` (the denormalized display cache) is unaffected by user
        # being absent.
        assert review.name

    def test_review_can_be_created_with_a_real_user(self, db):
        User = get_user_model()
        user = User.objects.create_user(
            email="reviewer@example.com", password="TestPass123!"
        )
        review = ReviewFactory(user=user, name="Reviewer Name")

        assert review.user_id == user.id
        assert review.user == user
        # name is still stored independently of the linked user (kept as
        # a denormalized display cache per this task's requirements).
        assert review.name == "Reviewer Name"

    def test_deleting_user_sets_review_user_to_null_not_cascade(self, db):
        """
        on_delete=SET_NULL: deleting the linked User must not delete the
        Review itself (unlike `product`, which cascades) — the review
        (and its denormalized `name`) should survive with user=None.
        """
        User = get_user_model()
        user = User.objects.create_user(
            email="departing-user@example.com", password="TestPass123!"
        )
        review = ReviewFactory(user=user, name="Someone")
        review_id = review.id

        user.delete()

        review.refresh_from_db()
        assert Review.objects.filter(id=review_id).exists()
        assert review.user is None
        assert review.name == "Someone"  # unaffected — still denormalized

    # ── is_verified_purchase (Task 1.3.1.2 — field only, no logic yet) ──────

    def test_is_verified_purchase_defaults_to_false(self, db):
        review = ReviewFactory()
        assert review.is_verified_purchase is False

    def test_is_verified_purchase_can_be_set_true(self, db):
        # No computation logic exists yet (Task 1.3.1.5) — just confirming
        # the field itself is a normal, settable boolean.
        review = ReviewFactory(is_verified_purchase=True)
        assert review.is_verified_purchase is True

    # ── unique_together (product, user) — Task 1.3.1.4 ──────────────────────

    def test_duplicate_product_user_review_raises_integrity_error(self, db):
        """
        DB-level enforcement: the unique_together constraint itself,
        independent of the serializer-layer check (which is covered
        separately in shop/tests/test_views.py). This is the last line
        of defense against duplicate reviews if the application layer is
        ever bypassed (e.g. a management command, a future internal
        endpoint, a bug in the serializer check).
        """
        User = get_user_model()
        user = User.objects.create_user(
            email="dupe-checker@example.com", password="TestPass123!"
        )
        product = ProductFactory()
        ReviewFactory(product=product, user=user)

        # Wrapped in its own atomic() block: on Postgres, an IntegrityError
        # aborts the enclosing transaction until a ROLLBACK — nesting this
        # in its own savepoint keeps the rest of the test (and pytest-django's
        # transaction-per-test teardown) usable afterward.
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                ReviewFactory(product=product, user=user)

    def test_multiple_null_user_reviews_on_same_product_do_not_conflict(self, db):
        """
        Confirms the documented NULL-handling caveat in Review.Meta: on
        this project's PostgreSQL backend, a UNIQUE constraint treats
        NULL as distinct from every other NULL, so multiple historical
        `user=None` reviews on the same product remain valid and do NOT
        trip the (product, user) uniqueness constraint.
        """
        product = ProductFactory()
        review_one = ReviewFactory(product=product, user=None, name="Anon One")
        review_two = ReviewFactory(product=product, user=None, name="Anon Two")

        assert review_one.pk is not None
        assert review_two.pk is not None
        assert Review.objects.filter(product=product, user__isnull=True).count() == 2

    def test_same_user_can_review_different_products(self, db):
        User = get_user_model()
        user = User.objects.create_user(
            email="multi-product-reviewer@example.com", password="TestPass123!"
        )
        product_a = ProductFactory()
        product_b = ProductFactory()

        ReviewFactory(product=product_a, user=user)
        ReviewFactory(product=product_b, user=user)

        assert Review.objects.filter(user=user).count() == 2


# ═══════════════════════════════════════════════════════════════════════════════
# ProductVariant — flash-sale-aware pricing (active_flash_sale / effective_price)
# ═══════════════════════════════════════════════════════════════════════════════
def _sale(*products, percent="25.00", start_h=-1, end_h=1, active=True, name="Sale"):
    now = timezone.now()
    sale = FlashSale.objects.create(
        name=name,
        discount_percent=Decimal(percent),
        starts_at=now + timedelta(hours=start_h),
        ends_at=now + timedelta(hours=end_h),
        is_active=active,
    )
    sale.products.add(*products)
    return sale


@pytest.mark.django_db
class TestProductVariantFlashSalePricing:
    def test_no_sale_means_no_active_sale_and_unchanged_price(self):
        variant = ProductVariantFactory(price=800_000)
        assert variant.active_flash_sale is None
        assert variant.effective_price == 800_000

    def test_active_sale_discounts_the_price(self):
        variant = ProductVariantFactory(price=800_000)
        sale = _sale(variant.product, percent="25.00")
        assert variant.active_flash_sale == sale
        assert variant.effective_price == 600_000

    @pytest.mark.parametrize(
        "price,percent,expected",
        [
            (
                199_900,
                "15.00",
                169_920,
            ),  # 169,915 = exact tie at 16,991.5 Toman -> rounds UP
            (800_000, "12.50", 700_000),  # fractional percent, exact
            (1_000_000, "100", 0),  # the validators allow 100%
            (1_000_000, "0.01", 999_900),  # smallest allowed discount
            (
                333_330,
                "33.33",
                222_230,
            ),  # exact 222,229.99 Rial -> nearest whole Toman, 22,223
        ],
    )
    def test_discount_arithmetic_and_rounding(self, price, percent, expected):
        variant = ProductVariantFactory(price=price)
        _sale(variant.product, percent=percent)
        assert variant.effective_price == expected
        # a plain int, already a whole number of Toman: nothing left to round at display
        assert type(variant.effective_price) is int
        assert variant.effective_price % 10 == 0

    def test_stored_price_is_never_modified(self):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product)
        _ = variant.effective_price
        variant.refresh_from_db()
        assert variant.price == 800_000

    def test_upcoming_sale_does_not_apply(self):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product, start_h=1, end_h=2)
        assert variant.active_flash_sale is None
        assert variant.effective_price == 800_000

    def test_ended_sale_does_not_apply(self):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product, start_h=-2, end_h=-1)
        assert variant.active_flash_sale is None
        assert variant.effective_price == 800_000

    def test_deactivated_sale_does_not_apply_even_inside_its_window(self):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product, active=False)
        assert variant.active_flash_sale is None
        assert variant.effective_price == 800_000

    def test_sale_on_a_different_product_does_not_apply(self):
        variant = ProductVariantFactory(price=800_000)
        other = ProductVariantFactory()
        _sale(other.product)
        assert variant.active_flash_sale is None
        assert variant.effective_price == 800_000

    def test_every_variant_of_a_sale_product_is_discounted(self):
        first = ProductVariantFactory(price=800_000)
        second = ProductVariantFactory(product=first.product, price=400_000)
        _sale(first.product, percent="50.00")
        assert first.effective_price == 400_000
        assert second.effective_price == 200_000

    # ── Overlapping sales: documented tie-break ──────────────────────────────
    def test_overlapping_sales_the_most_recently_started_wins_not_the_biggest_discount(
        self,
    ):
        variant = ProductVariantFactory(price=1_000_000)
        _sale(variant.product, percent="50.00", start_h=-5, name="Big, older")
        newer = _sale(variant.product, percent="10.00", start_h=-1, name="Small, newer")
        assert variant.active_flash_sale == newer
        assert variant.effective_price == 900_000

    def test_overlapping_sales_starting_together_the_latest_created_wins(self):
        variant = ProductVariantFactory(price=1_000_000)
        now = timezone.now()
        common = dict(
            starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=1)
        )
        first = FlashSale.objects.create(
            name="A", discount_percent=Decimal("10"), **common
        )
        second = FlashSale.objects.create(
            name="B", discount_percent=Decimal("30"), **common
        )
        first.products.add(variant.product)
        second.products.add(variant.product)
        for _ in range(3):  # deterministic, not "arbitrary"
            assert variant.active_flash_sale == second
        assert variant.effective_price == 700_000

    def test_an_expired_newer_sale_does_not_shadow_a_current_older_one(self):
        variant = ProductVariantFactory(price=1_000_000)
        current = _sale(variant.product, percent="20.00", start_h=-5, end_h=5)
        _sale(
            variant.product, percent="90.00", start_h=-2, end_h=-1
        )  # ended, started later
        assert variant.active_flash_sale == current


@pytest.mark.django_db
class TestProductVariantFlashSalePrefetchPath:
    """With the product's flash_sales prefetched, resolution costs no query
    and must give exactly the same answers as the query path."""

    def _variant_with_prefetch(self, product):
        from shop.models import Product

        prefetched = Product.objects.prefetch_related("flash_sales").get(pk=product.pk)
        return prefetched.variants.all()[0]

    def test_resolves_without_any_query(self, django_assert_num_queries):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product, percent="25.00")
        variant = self._variant_with_prefetch(variant.product)
        with django_assert_num_queries(0):
            assert variant.effective_price == 600_000
            assert variant.active_flash_sale is not None

    def test_without_prefetch_it_is_one_query_per_resolution(
        self, django_assert_num_queries
    ):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product)
        variant = type(variant).objects.select_related("product").get(pk=variant.pk)
        with django_assert_num_queries(1):
            variant.active_flash_sale

    def test_prefetched_but_not_current_sales_are_excluded(self):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product, start_h=1, end_h=2, name="upcoming")
        _sale(variant.product, start_h=-2, end_h=-1, name="ended")
        _sale(variant.product, active=False, name="deactivated")
        variant = self._variant_with_prefetch(variant.product)
        assert variant.active_flash_sale is None
        assert variant.effective_price == 800_000

    def test_overlap_tie_break_matches_the_query_path(self):
        variant = ProductVariantFactory(price=1_000_000)
        _sale(variant.product, percent="50.00", start_h=-5, name="older")
        newer = _sale(variant.product, percent="10.00", start_h=-1, name="newer")
        variant = self._variant_with_prefetch(variant.product)
        assert variant.active_flash_sale == newer
        assert variant.effective_price == 900_000


# ═══════════════════════════════════════════════════════════════════════════════
# Product — flash-sale resolution and card pricing
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestProductFlashSaleCardPricing:
    def test_none_when_not_on_sale(self):
        variant = ProductVariantFactory(price=800_000)
        assert variant.product.active_flash_sale is None
        assert variant.product.flash_sale_card_pricing() is None

    def test_starting_at_price_is_the_cheapest_variant_with_the_sale_applied(self):
        variant = ProductVariantFactory(price=800_000)
        ProductVariantFactory(product=variant.product, price=1_200_000)
        ProductVariantFactory(product=variant.product, price=1_000_000)
        _sale(variant.product, percent="25.00")

        pricing = variant.product.flash_sale_card_pricing()

        assert pricing.original_price == 800_000
        assert pricing.price == 600_000
        assert pricing.price_varies is True

    def test_price_does_not_vary_when_all_variants_cost_the_same(self):
        variant = ProductVariantFactory(price=500_000)
        ProductVariantFactory(product=variant.product, price=500_000)
        _sale(variant.product, percent="10.00")
        pricing = variant.product.flash_sale_card_pricing()
        assert pricing.price == 450_000
        assert pricing.price_varies is False

    def test_inactive_variants_are_ignored(self):
        variant = ProductVariantFactory(price=800_000)
        ProductVariantFactory(product=variant.product, price=100_000, is_active=False)
        _sale(variant.product, percent="25.00")
        pricing = variant.product.flash_sale_card_pricing()
        assert pricing.original_price == 800_000

    def test_falls_back_to_the_product_price_without_active_variants(self):
        product = ProductFactory(price=400_000)
        _sale(product, percent="50.00")
        pricing = product.flash_sale_card_pricing()
        assert pricing.original_price == 400_000
        assert pricing.price == 200_000
        assert pricing.price_varies is False

    def test_sale_that_is_not_current_gives_no_pricing(self):
        variant = ProductVariantFactory(price=800_000)
        _sale(variant.product, start_h=1, end_h=2)
        assert variant.product.flash_sale_card_pricing() is None

    def test_agrees_with_the_variants_own_effective_price(self):
        variant = ProductVariantFactory(price=199_900)
        _sale(variant.product, percent="15.00")
        assert (
            variant.product.flash_sale_card_pricing().price == variant.effective_price
        )


# ═══════════════════════════════════════════════════════════════════════════════
# Product.search_vector maintenance (full-text search)
# ═══════════════════════════════════════════════════════════════════════════════
def _vector(product):
    return Product.objects.get(pk=product.pk).search_vector


def _finds(term_vector_lexeme, product):
    from django.contrib.postgres.search import SearchQuery

    return Product.objects.filter(
        pk=product.pk,
        search_vector=SearchQuery(term_vector_lexeme, config="simple"),
    ).exists()


@pytest.mark.django_db
class TestProductSearchVectorMaintenance:

    def test_search_vector_field_is_not_editable(self):
        assert Product._meta.get_field("search_vector").editable is False

    def test_gin_index_exists_on_search_vector(self):
        names = {i.name for i in Product._meta.indexes}
        assert "product_search_vector_idx" in names

    def test_renaming_brand_refreshes_its_products(self):
        brand = BrandFactory(name="Oldbrand")
        product = ProductFactory(brand=brand)
        assert _finds("oldbrand", product)

        brand.name = "Newbrand"
        brand.save()

        assert _finds("newbrand", product)
        assert not _finds("oldbrand", product)

    def test_renaming_category_refreshes_its_products(self):
        category = CategoryFactory(name="Oldcat")
        product = ProductFactory(category=category)
        category.name = "Newcat"
        category.save()
        assert _finds("newcat", product)
        assert not _finds("oldcat", product)

    def test_changing_a_products_brand_refreshes_vector(self):
        product = ProductFactory(brand=BrandFactory(name="First"))
        product.brand = BrandFactory(name="Second")
        product.save()
        assert _finds("second", product)
        assert not _finds("first", product)

    def test_removing_brand_drops_its_contribution_without_error(self):
        product = ProductFactory(brand=BrandFactory(name="Vanishing"))
        product.brand = None
        product.save()
        assert not _finds("vanishing", product)
        assert _vector(product)  # still has name etc.

    def test_deleting_a_brand_does_not_crash(self):
        # Brand FK is SET_NULL; the product row is updated by the DB cascade,
        # not by Product.save() — it must simply not raise.
        brand = BrandFactory(name="Doomed")
        product = ProductFactory(brand=brand)
        brand.delete()
        product.refresh_from_db()
        assert product.brand is None

    def test_stat_only_save_skips_vector_refresh(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        product = ProductFactory()

        def search_vector_updates(ctx):
            # The refresh statement is the only one that builds a weighted
            # vector (setweight/to_tsvector); a full save() also mentions
            # the search_vector column, just to write back its stale value.
            return [
                q
                for q in ctx.captured_queries
                if q["sql"].lstrip().upper().startswith("UPDATE")
                and "setweight" in q["sql"].lower()
            ]

        with CaptureQueriesContext(connection) as stats_only:
            product.rating = 4
            product.save(update_fields=["rating", "reviews_count"])
        with CaptureQueriesContext(connection) as text_change:
            product.name = "Renamed"
            product.save(update_fields=["name"])
        with CaptureQueriesContext(connection) as full_save:
            product.save()

        assert search_vector_updates(stats_only) == []
        assert len(search_vector_updates(text_change)) == 1
        assert len(search_vector_updates(full_save)) == 1

    def test_rebuild_command_repairs_stale_vectors(self):
        from django.core.management import call_command

        product = ProductFactory(name="Repairable Thing")
        # Bypass save(): simulates queryset.update() / bulk_create drift.
        Product.objects.filter(pk=product.pk).update(search_vector=None)
        assert _vector(product) is None

        call_command(
            "rebuild_search_vectors", batch_size=1, stdout=__import__("io").StringIO()
        )

        assert _finds("repairable", product)


# ═══════════════════════════════════════════════════════════════════════════════
# Persian text normalisation at save time (Product / Brand / Category)
# ═══════════════════════════════════════════════════════════════════════════════
@pytest.mark.django_db
class TestSaveNormalizesPersianText:

    def test_product_text_fields_are_normalized_on_save(self):
        product = ProductFactory(
            name="كرم ضد\u200cآفتاب",
            short_description="مناسب پوست خشك",
            description="گياهي\ufeff",
        )
        product.refresh_from_db()
        assert product.name == "کرم ضدآفتاب"
        assert product.short_description == "مناسب پوست خشک"
        assert product.description == "گیاهی"

    def test_normalization_also_applies_when_editing_an_existing_product(self):
        product = ProductFactory(name="Old")
        product.name = "كيك"
        product.save()
        product.refresh_from_db()
        assert product.name == "کیک"

    def test_blank_descriptions_are_fine(self):
        product = ProductFactory(short_description="", description="")
        product.refresh_from_db()
        assert product.short_description == "" and product.description == ""

    def test_brand_and_category_names_are_normalized_on_save(self):
        brand = BrandFactory(name="كيان")
        category = CategoryFactory(name="آرايشي\u200c")
        brand.refresh_from_db()
        category.refresh_from_db()
        assert brand.name == "کیان"
        assert category.name == "آرایشی"

    def test_existing_slug_is_not_rewritten_by_normalization(self):
        product = ProductFactory(name="Some Product", slug="stable-public-url")
        product.name = "كرم"
        product.save()
        product.refresh_from_db()
        assert product.slug == "stable-public-url"
