from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.images import image_variant_url
from core.serializers import RialSerializerField
from core.validators import REVIEW_PHOTO_MAX_MB, validate_uploaded_image

from .models import (
    Brand,
    Category,
    Color,
    Product,
    ProductColor,
    ProductImage,
    ProductVariant,
    Review,
    ReviewImage,
    ReviewReport,
    StockAlertSubscription,
)

# Max photos per review (enforced by ReviewCreateSerializer.images).
MAX_REVIEW_IMAGES = 5


class CategorySerializer(serializers.ModelSerializer):
    children = serializers.SerializerMethodField()
    # `image` stays the original (full-size) file; category tiles should use
    # `image_thumbnail` (400x400 WEBP).
    image_thumbnail = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = (
            "id",
            "name",
            "slug",
            "parent",
            "image",
            "image_thumbnail",
            "children",
            "created_at",
        )
        # Public, read-only use: this serializer must never become an upload path
        # (uploads go through the admin/avatar/review serializers, which validate
        # file content). Read-only keeps it that way even if a write view reuses it.
        read_only_fields = ("image",)

    def get_image_thumbnail(self, obj) -> str | None:
        return image_variant_url(
            obj, "image_thumbnail", "image", self.context.get("request")
        )

    def get_children(self, obj):
        children = obj.children.all()
        return CategorySerializer(children, many=True, context=self.context).data


# Attached here because the tree is recursive.
extend_schema_field(CategorySerializer(many=True))(CategorySerializer.get_children)


class CategoryMinimalSerializer(serializers.ModelSerializer):
    """Lightweight serializer used inside product representations."""

    class Meta:
        model = Category
        fields = ("id", "name", "slug")


class BrandSerializer(serializers.ModelSerializer):
    # `logo` stays the original; `logo_thumbnail` is the fixed-size WEBP for
    # brand cards (uncropped, transparency preserved).
    logo_thumbnail = serializers.SerializerMethodField()

    class Meta:
        model = Brand
        fields = ("id", "name", "slug", "logo", "logo_thumbnail")
        # Public, read-only use: this serializer must never become an upload path
        # (uploads go through the admin/avatar/review serializers, which validate
        # file content). Read-only keeps it that way even if a write view reuses it.
        read_only_fields = ("logo",)

    def get_logo_thumbnail(self, obj) -> str | None:
        return image_variant_url(
            obj, "logo_thumbnail", "logo", self.context.get("request")
        )


class ColorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Color
        fields = ("id", "name", "hex_code")


class ProductImageSerializer(serializers.ModelSerializer):
    # Gallery images are only serialized in the PDP (detail) payload, which is
    # exactly where all three sizes are used: `image_small` for the thumbnail
    # strip, `image_medium` for card-sized slots, `image_large` for the hero.
    # `image` stays the original full-size file (zoom / "view full size").
    image_small = serializers.SerializerMethodField()
    image_medium = serializers.SerializerMethodField()
    image_large = serializers.SerializerMethodField()

    class Meta:
        model = ProductImage
        fields = ("id", "image", "image_small", "image_medium", "image_large")
        # Public, read-only use: this serializer must never become an upload path
        # (uploads go through the admin/avatar/review serializers, which validate
        # file content). Read-only keeps it that way even if a write view reuses it.
        read_only_fields = ("image",)

    def _variant(self, obj, variant):
        return image_variant_url(obj, variant, "image", self.context.get("request"))

    def get_image_small(self, obj) -> str | None:
        return self._variant(obj, "image_small")

    def get_image_medium(self, obj) -> str | None:
        return self._variant(obj, "image_medium")

    def get_image_large(self, obj) -> str | None:
        return self._variant(obj, "image_large")


class ProductColorSerializer(serializers.ModelSerializer):
    color = ColorSerializer(read_only=True, allow_null=True)

    class Meta:
        model = ProductColor
        fields = ("id", "color")


class ProductVariantSerializer(serializers.ModelSerializer):
    color = ColorSerializer(read_only=True, allow_null=True)
    # `price` / `original_price` stay the plain stored values; `effective_price`
    # is `price` with any current flash-sale discount applied (equal to
    # `price` when there is none). Flash-sale resolution lives on the model
    # (ProductVariant.active_flash_sale).
    effective_price = RialSerializerField(read_only=True)
    is_on_flash_sale = serializers.SerializerMethodField()
    # Lets the frontend render a countdown without a second request.
    flash_sale_ends_at = serializers.SerializerMethodField()

    class Meta:
        model = ProductVariant
        fields = (
            "id",
            "sku",
            "barcode",
            "color",
            "price",
            "original_price",
            "effective_price",
            "is_on_flash_sale",
            "flash_sale_ends_at",
            "stock",
            "volume_ml",
            "weight_g",
            "manufacture_date",
            "expiration_date",
            "batch_number",
            "is_active",
        )

    def get_is_on_flash_sale(self, obj) -> bool:
        return obj.active_flash_sale is not None

    @extend_schema_field({"type": "string", "format": "date-time", "nullable": True})
    def get_flash_sale_ends_at(self, obj):
        sale = obj.active_flash_sale
        if sale is None:
            return None
        # Same ISO-8601 formatting as every other datetime in the API.
        return serializers.DateTimeField().to_representation(sale.ends_at)


# ─── Review — read (used inside product detail & review list responses) ───────
class ReviewImageSerializer(serializers.ModelSerializer):
    # Review photos render as a modest tile gallery -> `image_thumbnail`;
    # `image` stays the original for click-through.
    image_thumbnail = serializers.SerializerMethodField()

    class Meta:
        model = ReviewImage
        fields = ("id", "image", "image_thumbnail")
        # Public, read-only use: this serializer must never become an upload path
        # (uploads go through the admin/avatar/review serializers, which validate
        # file content). Read-only keeps it that way even if a write view reuses it.
        read_only_fields = ("image",)

    def get_image_thumbnail(self, obj) -> str | None:
        return image_variant_url(
            obj, "image_thumbnail", "image", self.context.get("request")
        )


class ReviewSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(read_only=True)
    is_verified_purchase = serializers.BooleanField(read_only=True)
    images = ReviewImageSerializer(many=True, read_only=True)

    class Meta:
        model = Review
        fields = (
            "id",
            "user_id",
            "name",
            "rating",
            "headline",
            "comment",
            "is_verified_purchase",
            "images",
            "store_response",
            "store_response_at",
            "created_at",
        )
        read_only_fields = ("store_response", "store_response_at")


# ─── Review — write (validates and accepts new review submissions) ────────────
class ReviewCreateSerializer(serializers.ModelSerializer):
    """
    Write-only serializer for POSTing a new review.

    `product` and `user` are both injected server-side in the view
    (`perform_create` / `save(product=…, user=…)`) and are therefore
    excluded from the client-writable input fields. `name` is likewise
    NOT accepted from the client — it's derived from the authenticated
    user's profile in `create()` below, so a reviewer can't submit
    reviews under an arbitrary display name.
    """

    # Photos are write-only and not a Review column: the view pops them from
    # validated_data and stores them as ReviewImage rows (verified purchasers
    # only). `max_length` caps the count per review.
    images = serializers.ListField(
        child=serializers.ImageField(),
        required=False,
        max_length=MAX_REVIEW_IMAGES,
        write_only=True,
    )

    class Meta:
        model = Review
        fields = ("rating", "headline", "comment", "images")

    def validate_images(self, value):
        # A LIST of uploads: every item is checked, by content, against the
        # review-photo limit. (ListField's child ImageField only proves Pillow
        # can open each one; it has no size cap and accepts any Pillow format.)
        for image in value:
            validate_uploaded_image(image, REVIEW_PHOTO_MAX_MB)
        return value

    def validate(self, attrs):
        """
        Enforce one-review-per-user-per-product at the application layer,
        ahead of the DB-level unique_together constraint (Task 1.3.1.4),
        so a duplicate attempt surfaces as a clean 400 with a friendly
        message instead of an IntegrityError-driven 500.

        `product` is provided by the view via get_serializer_context();
        `request.user` is the authenticated user (permission_classes on
        the view already requires authentication before we ever get
        here, but the checks below are defensive rather than assumed).
        """
        request = self.context.get("request")
        product = self.context.get("product")
        user = getattr(request, "user", None)

        if (
            product is not None
            and user is not None
            and getattr(user, "is_authenticated", False)
            and Review.objects.filter(product=product, user=user).exists()
        ):
            raise serializers.ValidationError(
                {"detail": _("You have already reviewed this product.")}
            )

        return attrs

    def create(self, validated_data):
        user = validated_data.get("user")
        display_name = ""
        if user is not None:
            profile = getattr(user, "profile", None)
            if profile is not None and (profile.first_name or profile.last_name):
                display_name = profile.get_fullname()
        if not display_name:
            # Newly-registered users may not have filled out their
            # profile's first/last name yet — fall back to their email
            # rather than a placeholder like "new user".
            display_name = user.email if user is not None else ""
        validated_data["name"] = display_name
        return super().create(validated_data)

    def validate_rating(self, value: int) -> int:
        if not (1 <= value <= 5):
            raise serializers.ValidationError(
                _("Rating must be an integer between 1 and 5.")
            )
        return value

    def validate_comment(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError(_("Review comment cannot be blank."))
        return value

    def validate_headline(self, value: str) -> str:
        return value.strip()


# ─── Review report — write ────────────────────────────────────────────────────
class ReviewReportCreateSerializer(serializers.Serializer):
    reason = serializers.ChoiceField(choices=ReviewReport.Reason.choices)
    details = serializers.CharField(required=False, allow_blank=True, max_length=1000)


# ─── Product list serializer — lightweight, no nested reviews ─────────────────
def _thumbnail_variant_url(serializer, obj, variant):
    """URL of one Product.thumbnail size variant (None without request/image).

    The list and detail serializers expose ALL THREE sizes as
    `thumbnail_{small,medium,large}_url` so the frontend can build a real
    `srcset` (200w / 400w / <=1200w) and let the browser choose per viewport.
    """
    request = serializer.context.get("request")
    if not request:
        return None
    return image_variant_url(obj, variant, "thumbnail", request)


class ProductSuggestSerializer(serializers.ModelSerializer):
    """
    DELIBERATELY minimal — everything an autocomplete dropdown row needs and
    nothing more. Not a subclass of ProductListSerializer, which carries
    category/brand/flash-sale/badge fields (and the queries behind them).
    """

    thumbnail_url = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ["id", "name", "slug", "price", "thumbnail_url"]

    # Autocomplete rows render at ~40px, so the SMALL (200px) variant.
    def get_thumbnail_url(self, obj) -> str | None:
        request = self.context.get("request")
        if not request:
            return None
        return image_variant_url(obj, "thumbnail_small", "thumbnail", request)


class ProductListSerializer(serializers.ModelSerializer):
    category = CategoryMinimalSerializer(read_only=True, allow_null=True)
    brand = BrandSerializer(read_only=True, allow_null=True)
    thumbnail_url = serializers.SerializerMethodField()
    # All three size variants, for srcset (see _thumbnail_variant_url).
    thumbnail_small_url = serializers.SerializerMethodField()
    thumbnail_medium_url = serializers.SerializerMethodField()
    thumbnail_large_url = serializers.SerializerMethodField()
    discount_percent = serializers.ReadOnlyField()
    # Flash-sale display for the CARD. Real prices are per-variant, so these
    # are "starting at" figures: the cheapest active variant's price with the
    # sale applied (flash_sale_price) against that same variant's regular
    # price (flash_sale_original_price). `flash_sale_price_varies` is true
    # when variants differ in price, i.e. the UI should say "From $X". All
    # null/false when the product isn't currently on sale.
    is_on_flash_sale = serializers.SerializerMethodField()
    flash_sale_price = serializers.SerializerMethodField()
    flash_sale_original_price = serializers.SerializerMethodField()
    flash_sale_price_varies = serializers.SerializerMethodField()
    flash_sale_discount_percent = serializers.SerializerMethodField()
    flash_sale_ends_at = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = (
            "id",
            "name",
            "slug",
            "short_description",
            "price",
            "original_price",
            "discount_percent",
            "stock",
            "rating",
            "reviews_count",
            "is_new",
            "is_sale",
            "is_on_flash_sale",
            "flash_sale_price",
            "flash_sale_original_price",
            "flash_sale_price_varies",
            "flash_sale_discount_percent",
            "flash_sale_ends_at",
            "thumbnail_url",
            "thumbnail_small_url",
            "thumbnail_medium_url",
            "thumbnail_large_url",
            "category",
            "brand",
            "created_at",
            # Browse/filter-relevant new fields only (Tasks 3.2.1.1–3.2.1.13)
            # — these drive badges/filter chips shown directly on product
            # cards. Detail-only fields (ingredients, usage_instructions,
            # warnings, country_of_origin, irc_regulatory_code,
            # regulatory_verified) are deliberately NOT included here to
            # keep list/grid payloads lightweight.
            "skin_type",
            "hair_type",
            "gender",
            "is_cruelty_free",
            "is_vegan",
            "is_organic",
        )

    def get_thumbnail_url(self, obj) -> str | None:
        # Grid/list context: the MEDIUM (400px) WEBP variant, never the
        # full-size original — a product grid must not download dozens of
        # original-resolution uploads to paint ~300px cards.
        request = self.context.get("request")
        if not request:
            return None
        return image_variant_url(obj, "thumbnail_medium", "thumbnail", request)

    def get_thumbnail_small_url(self, obj) -> str | None:
        return _thumbnail_variant_url(self, obj, "thumbnail_small")

    def get_thumbnail_medium_url(self, obj) -> str | None:
        return _thumbnail_variant_url(self, obj, "thumbnail_medium")

    def get_thumbnail_large_url(self, obj) -> str | None:
        return _thumbnail_variant_url(self, obj, "thumbnail_large")

    def _flash_pricing(self, obj):
        """Resolve the product's sale pricing once per serialization, however
        many of the flash_sale_* fields ask for it."""
        cache = self.__dict__.setdefault("_flash_pricing_cache", {})
        if obj.pk not in cache:
            cache[obj.pk] = obj.flash_sale_card_pricing()
        return cache[obj.pk]

    def get_is_on_flash_sale(self, obj) -> bool:
        return self._flash_pricing(obj) is not None

    def get_flash_sale_price(self, obj) -> int | None:
        pricing = self._flash_pricing(obj)
        return pricing.price if pricing else None

    def get_flash_sale_original_price(self, obj) -> int | None:
        pricing = self._flash_pricing(obj)
        return pricing.original_price if pricing else None

    def get_flash_sale_price_varies(self, obj) -> bool:
        pricing = self._flash_pricing(obj)
        return pricing.price_varies if pricing else False

    def get_flash_sale_discount_percent(self, obj) -> str | None:
        pricing = self._flash_pricing(obj)
        if not pricing:
            return None
        return serializers.DecimalField(
            max_digits=5, decimal_places=2
        ).to_representation(pricing.sale.discount_percent)

    @extend_schema_field({"type": "string", "format": "date-time", "nullable": True})
    def get_flash_sale_ends_at(self, obj):
        pricing = self._flash_pricing(obj)
        if not pricing:
            return None
        return serializers.DateTimeField().to_representation(pricing.sale.ends_at)


# ─── Product detail serializer — full with nested relations ───────────────────
class ProductDetailSerializer(serializers.ModelSerializer):
    category = CategoryMinimalSerializer(read_only=True, allow_null=True)
    brand = BrandSerializer(read_only=True, allow_null=True)
    images = ProductImageSerializer(many=True, read_only=True)
    # TODO: colors field is superseded by variants and should be removed
    # once frontend fully migrates to variant-based rendering.
    colors = ProductColorSerializer(many=True, read_only=True)
    variants = ProductVariantSerializer(many=True, read_only=True)
    reviews = ReviewSerializer(many=True, read_only=True)
    thumbnail_url = serializers.SerializerMethodField()
    # All three size variants, for srcset (see _thumbnail_variant_url).
    thumbnail_small_url = serializers.SerializerMethodField()
    thumbnail_medium_url = serializers.SerializerMethodField()
    thumbnail_large_url = serializers.SerializerMethodField()
    discount_percent = serializers.ReadOnlyField()

    class Meta:
        model = Product
        fields = (
            "id",
            "name",
            "slug",
            "short_description",
            "description",
            "price",
            "original_price",
            "discount_percent",
            "stock",
            "rating",
            "reviews_count",
            "is_new",
            "is_sale",
            "thumbnail_url",
            "thumbnail_small_url",
            "thumbnail_medium_url",
            "thumbnail_large_url",
            "images",
            "colors",
            "variants",
            "reviews",
            "category",
            "brand",
            "created_at",
            # All new Product fields (Tasks 3.2.1.1–3.2.1.13) — the detail
            # page is exactly where a customer needs the full ingredient
            # list, usage instructions, and warnings, and where
            # regulatory transparency matters most.
            "skin_type",
            "hair_type",
            "spf",
            "ingredients",
            "country_of_origin",
            "usage_instructions",
            "warnings",
            "gender",
            "is_cruelty_free",
            "is_vegan",
            "is_organic",
            "irc_regulatory_code",
            "regulatory_verified",
        )

    def get_thumbnail_url(self, obj) -> str | None:
        # PDP context (hero fallback when the product has no gallery images):
        # the LARGE (<=1200px, aspect-preserving) variant. The original file
        # is still available via `images[].image` for gallery products.
        request = self.context.get("request")
        if not request:
            return None
        return image_variant_url(obj, "thumbnail_large", "thumbnail", request)

    def get_thumbnail_small_url(self, obj) -> str | None:
        return _thumbnail_variant_url(self, obj, "thumbnail_small")

    def get_thumbnail_medium_url(self, obj) -> str | None:
        return _thumbnail_variant_url(self, obj, "thumbnail_medium")

    def get_thumbnail_large_url(self, obj) -> str | None:
        return _thumbnail_variant_url(self, obj, "thumbnail_large")


class StockAlertSubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockAlertSubscription
        fields = ("id", "variant", "created_at")
        read_only_fields = ("id", "created_at")
