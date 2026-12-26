from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Sum
from django.utils.translation import gettext as _
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from rest_framework import serializers

from accounts.models import Profile
from blog.models import Comment, Post
from contact.models import ContactMessage
from core.images import image_variant_url
from core.money import MAX_RIAL_AMOUNT, RIAL_PER_TOMAN
from core.serializers import RialSerializerField
from core.validators import (
    AVATAR_MAX_MB,
    BLOG_COVER_MAX_MB,
    BRAND_LOGO_MAX_MB,
    CATEGORY_IMAGE_MAX_MB,
    PRODUCT_IMAGE_MAX_MB,
    validate_uploaded_image,
    validate_uploaded_spreadsheet,
)
from order.models import Order, OrderItem
from order.services.state_machine import is_valid_transition
from payments.models import PaymentTransaction
from promotions.models import Coupon
from shipping.serializers import ShipmentSerializer
from shop.models import Brand, Category, Product, Review, StockMovement

from .models import Address, PriceAdjustmentLog, Wishlist
from .services import get_wishlist_owner_kwargs

User = get_user_model()


# ═══════════════════════════════════════════════════════════════════════════════
# USER DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════


@extend_schema_serializer(component_name="DashboardProfile")
class ProfileSerializer(serializers.ModelSerializer):
    """Read-only full profile view."""

    email = serializers.EmailField(source="user.email", read_only=True)
    is_verified = serializers.BooleanField(source="user.is_verified", read_only=True)
    user_type = serializers.IntegerField(source="user.type", read_only=True)
    member_since = serializers.DateTimeField(source="user.created_date", read_only=True)
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = Profile
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "phone_number",
            "avatar_url",
            "order_updates",
            "promotions",
            "newsletter",
            "is_verified",
            "user_type",
            "member_since",
        ]
        read_only_fields = fields

    def get_avatar_url(self, obj) -> str | None:
        return image_variant_url(
            obj, "image_avatar", "image", self.context.get("request")
        )


class ProfileUpdateSerializer(serializers.ModelSerializer):
    """Writable profile fields."""

    class Meta:
        model = Profile
        fields = ["first_name", "last_name", "phone_number"]

    def validate_first_name(self, value):
        if not value.strip():
            raise serializers.ValidationError(_("First name cannot be blank."))
        return value.strip()

    def validate_last_name(self, value):
        if not value.strip():
            raise serializers.ValidationError(_("Last name cannot be blank."))
        return value.strip()


class AvatarUploadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Profile
        fields = ["image"]

    def validate_image(self, value):
        # Content-based (Pillow), never the client-supplied Content-Type header.
        return validate_uploaded_image(value, AVATAR_MAX_MB)


@extend_schema_serializer(component_name="DashboardChangePassword")
class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True, required=True)
    new_password = serializers.CharField(write_only=True, required=True)
    confirm_password = serializers.CharField(write_only=True, required=True)

    def validate_old_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError(_("Current password is incorrect."))
        return value

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": _("Passwords do not match.")}
            )
        validate_password(attrs["new_password"], self.context["request"].user)
        return attrs

    def save(self, **kwargs):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        return user


class NotificationSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Profile
        fields = ["order_updates", "promotions", "newsletter"]


# ─── Addresses ───────────────────────────────────────────────────────────────


class AddressSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Address
        fields = [
            "id",
            "label",
            "first_name",
            "last_name",
            "full_name",
            "phone",
            "address_line",
            "apartment",
            "city",
            "province",
            "postal_code",
            "country",
            "is_default",
            "created_at",
        ]
        read_only_fields = ["id", "created_at", "full_name"]

    def get_full_name(self, obj) -> str:
        return obj.full_name


# ─── Wishlist ─────────────────────────────────────────────────────────────────


class WishlistProductSerializer(serializers.ModelSerializer):
    thumbnail_url = serializers.SerializerMethodField()
    # All three sizes, so the wishlist grid can build a srcset (Task 20.1.1.4).
    thumbnail_small_url = serializers.SerializerMethodField()
    thumbnail_medium_url = serializers.SerializerMethodField()
    thumbnail_large_url = serializers.SerializerMethodField()
    discount_percent = serializers.IntegerField(read_only=True)
    category_name = serializers.CharField(source="category.name", read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "slug",
            "price",
            "original_price",
            "thumbnail_url",
            "thumbnail_small_url",
            "thumbnail_medium_url",
            "thumbnail_large_url",
            "rating",
            "reviews_count",
            "is_sale",
            "is_new",
            "stock",
            "discount_percent",
            "category_name",
        ]

    def get_thumbnail_url(self, obj) -> str | None:
        # Wishlist cards are card-sized -> MEDIUM variant.
        return image_variant_url(
            obj, "thumbnail_medium", "thumbnail", self.context.get("request")
        )

    def _variant(self, obj, variant):
        return image_variant_url(obj, variant, "thumbnail", self.context.get("request"))

    def get_thumbnail_small_url(self, obj) -> str | None:
        return self._variant(obj, "thumbnail_small")

    def get_thumbnail_medium_url(self, obj) -> str | None:
        return self._variant(obj, "thumbnail_medium")

    def get_thumbnail_large_url(self, obj) -> str | None:
        return self._variant(obj, "thumbnail_large")


class WishlistSerializer(serializers.ModelSerializer):
    product = WishlistProductSerializer(read_only=True)
    product_id = serializers.PrimaryKeyRelatedField(
        queryset=Product.objects.all(), write_only=True, source="product"
    )

    class Meta:
        model = Wishlist
        fields = ["id", "product", "product_id", "added_at"]
        read_only_fields = ["id", "added_at"]

    def validate(self, attrs):
        owner = get_wishlist_owner_kwargs(self.context["request"])
        if Wishlist.objects.filter(product=attrs["product"], **owner).exists():
            raise serializers.ValidationError(
                {"product_id": _("Product is already in your wishlist.")}
            )
        return attrs

    # def create(self, validated_data):
    #     return Wishlist.objects.create(
    #         user=self.context["request"].user, **validated_data
    #     )


# ─── Orders ──────────────────────────────────────────────────────────────────


@extend_schema_serializer(component_name="DashboardOrderItem")
class OrderItemSerializer(serializers.ModelSerializer):
    subtotal = RialSerializerField(read_only=True)

    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product",
            "product_name",
            "product_slug",
            "product_image",
            "unit_price",
            "quantity",
            "subtotal",
        ]


class UserOrderListSerializer(serializers.ModelSerializer):
    items_count = serializers.SerializerMethodField()
    preview_images = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "status",
            "total",
            "created_at",
            "items_count",
            "preview_images",
            "payment_method",
            "card_last_four",
        ]

    def get_items_count(self, obj) -> int:
        return obj.items.count()

    def get_preview_images(self, obj) -> list[str]:
        return list(obj.items.values_list("product_image", flat=True)[:3])


class UserOrderDetailSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    # Task 14.3.3.1 (QA): the account "order details" modal reads THIS serializer, not
    # order.serializers.OrderDetailSerializer, so without this field the Task 7.2.2.3
    # tracking widget always rendered "Not yet shipped", even for in-transit orders.
    shipment = serializers.SerializerMethodField()

    @extend_schema_field(ShipmentSerializer(allow_null=True))
    def get_shipment(self, obj):
        # getattr with a default: most orders have no Shipment (reverse OneToOne raises).
        shipment = getattr(obj, "shipment", None)
        return ShipmentSerializer(shipment).data if shipment is not None else None

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "status",
            "created_at",
            "updated_at",
            "first_name",
            "last_name",
            "email",
            "phone",
            "shipping_address",
            "shipping_apartment",
            "shipping_city",
            "shipping_state",
            "shipping_zip",
            "shipping_country",
            "billing_same_as_shipping",
            "payment_method",
            "card_last_four",
            "subtotal",
            "shipping_cost",
            "tax",
            "discount",
            "total",
            "notes",
            "items",
            "shipment",
        ]


# ─── Payment history ─────────────────────────────────────────────────────────


class UserPaymentTransactionSerializer(serializers.ModelSerializer):
    """
    One real PaymentTransaction (Epic 6 Task 6.1.1.2) for the customer's
    "Payment History" tab. Deliberately an allow-list: `authority` and
    `raw_callback_payload` (gateway internals / audit data) are NOT exposed;
    `ref_id` is, because it is the receipt number a customer quotes to their bank.
    """

    order_id = serializers.IntegerField(read_only=True)
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    gateway_display = serializers.CharField(
        source="get_gateway_display", read_only=True
    )
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    amount = RialSerializerField(read_only=True)

    class Meta:
        model = PaymentTransaction
        fields = [
            "id",
            "order_id",
            "order_number",
            "gateway",
            "gateway_display",
            "status",
            "status_display",
            "amount",
            "ref_id",
            "created_at",
        ]
        read_only_fields = fields


# ─── Reviews ─────────────────────────────────────────────────────────────────


class UserReviewSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_slug = serializers.CharField(source="product.slug", read_only=True)
    product_thumbnail = serializers.SerializerMethodField()

    class Meta:
        model = Review
        fields = [
            "id",
            "product",
            "product_name",
            "product_slug",
            "product_thumbnail",
            "rating",
            "headline",
            "comment",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "created_at",
            "product",
            "product_name",
            "product_slug",
            "product_thumbnail",
        ]

    def get_product_thumbnail(self, obj) -> str | None:
        # Rendered as an ~80px tile in the account reviews tab -> SMALL variant.
        if not obj.product:
            return None
        return image_variant_url(
            obj.product, "thumbnail_small", "thumbnail", self.context.get("request")
        )


# ═══════════════════════════════════════════════════════════════════════════════
# ADMIN DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════

# ─── Admin: Users ─────────────────────────────────────────────────────────────


class AdminUserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()
    total_orders = serializers.SerializerMethodField()
    total_spent = serializers.SerializerMethodField()
    phone = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "phone",
            "avatar_url",
            "type",
            "is_active",
            "is_verified",
            "is_staff",
            "created_date",
            "total_orders",
            "total_spent",
        ]
        read_only_fields = [
            "id",
            "email",
            "created_date",
            "full_name",
            "phone",
            "avatar_url",
            "total_orders",
            "total_spent",
        ]

    def get_full_name(self, obj) -> str:
        try:
            return obj.profile.get_fullname()
        except Exception:
            return ""

    def get_phone(self, obj) -> str:
        try:
            return obj.profile.phone_number or ""
        except Exception:
            return ""

    def get_avatar_url(self, obj) -> str | None:
        try:
            profile = obj.profile
        except Exception:
            return None
        return image_variant_url(
            profile, "image_avatar", "image", self.context.get("request")
        )

    def get_total_orders(self, obj) -> int:
        return obj.orders.count()

    def get_total_spent(self, obj) -> int:
        result = obj.orders.filter(
            status__in=["processing", "shipped", "delivered"]
        ).aggregate(t=Sum("total"))["t"]
        return int(result or 0)


class AdminUserUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["is_active", "is_staff", "type"]


# ─── Admin: Products ──────────────────────────────────────────────────────────


class AdminProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    brand_name = serializers.CharField(source="brand.name", read_only=True)
    thumbnail_url = serializers.SerializerMethodField()
    total_sold = serializers.SerializerMethodField()
    discount_percent = serializers.IntegerField(read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "name",
            "slug",
            "category",
            "category_name",
            "brand",
            "brand_name",
            "price",
            "original_price",
            "stock",
            "rating",
            "reviews_count",
            "is_new",
            "is_sale",
            "thumbnail",
            "thumbnail_url",
            "short_description",
            "description",
            "created_at",
            "total_sold",
            "discount_percent",
        ]
        read_only_fields = [
            "id",
            "slug",
            "created_at",
            "thumbnail_url",
            "total_sold",
            "discount_percent",
        ]

    def get_thumbnail_url(self, obj) -> str | None:
        # Admin table cells are ~48px and the form preview ~80px -> SMALL.
        # (`thumbnail` above remains the writable original-file field.)
        return image_variant_url(
            obj, "thumbnail_small", "thumbnail", self.context.get("request")
        )

    def get_total_sold(self, obj) -> int:
        result = obj.order_items.aggregate(t=Sum("quantity"))["t"]
        return result or 0

    # ─── Admin: Categories ────────────────────────────────────────────────────────

    def validate_thumbnail(self, value):
        # The original product photo is the source of every thumbnail size.
        if value is None:  # clearing the image
            return value
        return validate_uploaded_image(value, PRODUCT_IMAGE_MAX_MB)


class AdminCategorySerializer(serializers.ModelSerializer):
    product_count = serializers.SerializerMethodField()
    parent_name = serializers.CharField(source="parent.name", read_only=True)
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            "id",
            "name",
            "slug",
            "parent",
            "parent_name",
            "image",
            "image_url",
            "created_at",
            "product_count",
        ]
        read_only_fields = ["id", "slug", "created_at", "parent_name", "image_url"]

    def get_product_count(self, obj) -> int:
        return obj.products.count()

    def get_image_url(self, obj) -> str | None:
        return image_variant_url(
            obj, "image_thumbnail", "image", self.context.get("request")
        )

    # ─── Admin: Brands ───────────────────────────────────────────────────────────

    def validate_image(self, value):
        if value is None:
            return value
        return validate_uploaded_image(value, CATEGORY_IMAGE_MAX_MB)


class AdminBrandSerializer(serializers.ModelSerializer):
    product_count = serializers.SerializerMethodField()
    logo_url = serializers.SerializerMethodField()

    class Meta:
        model = Brand
        fields = ["id", "name", "slug", "logo", "logo_url", "product_count"]
        read_only_fields = ["id", "slug", "logo_url"]

    def get_product_count(self, obj) -> int:
        return obj.products.count()

    def get_logo_url(self, obj) -> str | None:
        return image_variant_url(
            obj, "logo_thumbnail", "logo", self.context.get("request")
        )

    # ─── Admin: Orders ───────────────────────────────────────────────────────────

    def validate_logo(self, value):
        if value is None:
            return value
        return validate_uploaded_image(value, BRAND_LOGO_MAX_MB)


class AdminOrderListSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    items_count = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "full_name",
            "email",
            "phone",
            "status",
            "payment_method",
            "total",
            "items_count",
            "created_at",
        ]

    def get_items_count(self, obj) -> int:
        return obj.items.count()


class AdminOrderDetailSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    full_name = serializers.CharField(read_only=True)

    class Meta:
        model = Order
        fields = "__all__"


class AdminOrderStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ["status"]

    def validate_status(self, value):
        valid = [choice[0] for choice in Order.Status.choices]
        if value not in valid:
            raise serializers.ValidationError(
                f"'{value}' is not a valid status. Choose from: {valid}"
            )
        if self.instance and not is_valid_transition(self.instance.status, value):
            raise serializers.ValidationError(
                f"Cannot change status from '{self.instance.status}' to '{value}'."
            )
        return value


# ─── Admin: Reviews ──────────────────────────────────────────────────────────


class AdminReviewSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_id = serializers.IntegerField(source="product.id", read_only=True)
    user_email = serializers.CharField(
        source="user.email", read_only=True, default=None
    )
    report_count = serializers.SerializerMethodField()

    def get_report_count(self, obj) -> int:
        """Unresolved reports. Uses the queryset annotation when present
        (AdminReviewViewSet) to avoid a query per row."""
        annotated = getattr(obj, "unresolved_report_count", None)
        if annotated is not None:
            return annotated
        return obj.reports.filter(resolved=False).count()

    class Meta:
        model = Review
        fields = [
            "id",
            "product",
            "product_id",
            "product_name",
            "user",
            "user_email",
            "name",
            "rating",
            "headline",
            "comment",
            "is_verified_purchase",
            "is_approved",
            "report_count",
            "store_response",
            "store_response_at",
            "created_at",
        ]
        # An admin may moderate (is_approved) and post the store's own reply
        # (store_response — their content, not the customer's), but never
        # rewrite a customer's actual review. DRF silently ignores read-only
        # fields on write, so a PATCH of `comment`/`rating` is a no-op.
        # `store_response_at` is stamped by the view, never client-supplied.
        read_only_fields = [
            "id",
            "product",
            "user",
            "name",
            "rating",
            "headline",
            "comment",
            "is_verified_purchase",
            "report_count",
            "store_response_at",
            "created_at",
        ]


# ─── Admin: Contact Messages ─────────────────────────────────────────────────


class AdminContactMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactMessage
        fields = ["id", "name", "email", "subject", "message", "created_at"]
        read_only_fields = ["id", "created_at"]


# ─── Admin: Blog Categories ────────────────────────────────────────────────────


class BlogCategorySerializer(serializers.ModelSerializer):
    posts_count = serializers.SerializerMethodField()

    class Meta:
        from blog.models import Category as BlogCategory

        model = BlogCategory
        fields = [
            "id",
            "name",
            "slug",
            "posts_count",
        ]
        read_only_fields = ["id", "slug"]

    def get_posts_count(self, obj) -> int:
        return obj.posts.count()


# ─── Admin: Blog Posts ────────────────────────────────────────────────────────


class AdminPostSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    author_name = serializers.SerializerMethodField()
    author_email = serializers.SerializerMethodField()
    cover_image_url = serializers.SerializerMethodField()
    comments_count = serializers.SerializerMethodField()

    class Meta:
        model = Post
        fields = [
            "id",
            "title",
            "slug",
            "excerpt",
            "content",
            "cover_image",
            "cover_image_url",
            "author",
            "author_name",
            "author_email",
            "category",
            "category_name",
            "status",
            "is_featured",
            "views_count",
            "read_time",
            "created_at",
            "updated_at",
            "published_at",
            "comments_count",
        ]
        read_only_fields = [
            "id",
            "slug",
            "views_count",
            "read_time",
            "created_at",
            "updated_at",
            "author_name",
            "author_email",
            "category_name",
            "cover_image_url",
            "comments_count",
        ]

    def get_author_name(self, obj) -> str | None:
        if obj.author:
            try:
                return obj.author.profile.get_fullname() or obj.author.email
            except Exception:
                return obj.author.email
        return None

    def get_author_email(self, obj) -> str | None:
        return obj.author.email if obj.author else None

    def get_cover_image_url(self, obj) -> str | None:
        # Admin table/preview tiles (<=80px) -> list thumbnail variant.
        return image_variant_url(
            obj, "cover_image_thumbnail", "cover_image", self.context.get("request")
        )

    def get_comments_count(self, obj) -> int:
        return obj.comments.count()

    # ─── Admin: Blog Comments ─────────────────────────────────────────────────────

    def validate_cover_image(self, value):
        if value is None:
            return value
        return validate_uploaded_image(value, BLOG_COVER_MAX_MB)


class AdminCommentSerializer(serializers.ModelSerializer):
    post_title = serializers.CharField(source="post.title", read_only=True)
    reply_count = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = [
            "id",
            "post",
            "post_title",
            "parent",
            "name",
            "email",
            "website",
            "body",
            "is_approved",
            "created_at",
            "reply_count",
        ]
        read_only_fields = ["id", "created_at", "post_title", "reply_count"]

    def get_reply_count(self, obj) -> int:
        return obj.replies.count()


# ─── Admin: Variant Stock Adjustment ───────────────────────────────────────────


class AdjustStockSerializer(serializers.Serializer):
    """
    Validates a manual stock adjustment for a ProductVariant.

    `reason` is deliberately restricted to MANUAL/RESTOCK — SALE,
    CANCELLATION, and EXPIRY_SWEEP are exclusively system-triggered, and
    letting an admin submit one of those through this endpoint would
    corrupt the StockMovement audit trail's meaning.
    """

    quantity_delta = serializers.IntegerField()
    reason = serializers.ChoiceField(
        choices=[StockMovement.Reason.MANUAL, StockMovement.Reason.RESTOCK],
    )
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)

    def validate_quantity_delta(self, value):
        if value == 0:
            raise serializers.ValidationError("Adjustment cannot be zero.")
        return value


# ─── Admin: Coupons ──────────────────────────────────────────────────────────


class AdminCouponSerializer(serializers.ModelSerializer):
    """
    Admin CRUD for coupons.

    ModelSerializer does NOT call Model.clean(), so the rules from
    Coupon.clean() (percent_off in (0, 100], fixed_amount > 0, valid_until
    after valid_from) are re-applied in validate() — otherwise the API would
    accept data the Django admin rejects. The case-insensitive uniqueness of
    `code` is enforced here too: Coupon.save() uppercases codes, so a plain
    unique check on the raw input would let "summer20" through against an
    existing "SUMMER20" and fail with an IntegrityError (a 500) on save.
    """

    # Declared explicitly to replace the auto-generated field's
    # case-sensitive UniqueValidator with validate_code() below.
    code = serializers.CharField(max_length=32)
    # Read-only [{id, name}] lists so an edit form can label the selected
    # restrictions without a lookup request per id (the writable
    # `categories` / `products` fields carry ids only).
    categories_detail = serializers.SerializerMethodField()
    products_detail = serializers.SerializerMethodField()

    class Meta:
        model = Coupon
        fields = [
            "id",
            "code",
            "discount_type",
            "percent_off",
            "fixed_amount",
            "min_order_amount",
            "max_uses",
            "uses_per_user",
            "valid_from",
            "valid_until",
            "is_active",
            "categories",
            "products",
            "categories_detail",
            "products_detail",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]
        extra_kwargs = {
            # A negative minimum, or a limit of 0 (an unredeemable coupon),
            # is never intended; the model alone would accept them.
            "min_order_amount": {"min_value": 0},
            "max_uses": {"min_value": 1},
            "uses_per_user": {"min_value": 1},
        }

    @extend_schema_field(
        {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "name": {"type": "string"}},
            },
        }
    )
    def get_categories_detail(self, obj):
        # .all() uses the viewset's prefetch_related cache (no extra queries).
        return [{"id": c.id, "name": c.name} for c in obj.categories.all()]

    @extend_schema_field(
        {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "name": {"type": "string"}},
            },
        }
    )
    def get_products_detail(self, obj):
        return [{"id": p.id, "name": p.name} for p in obj.products.all()]

    def validate_code(self, value):
        value = value.upper().strip()
        duplicates = Coupon.objects.filter(code=value)
        if self.instance is not None:
            duplicates = duplicates.exclude(pk=self.instance.pk)
        if duplicates.exists():
            raise serializers.ValidationError("A coupon with this code already exists.")
        return value

    def validate(self, attrs):
        # Merge with the stored values so a partial update (e.g. PATCH of
        # only valid_until) is checked against the fields it didn't send.
        merged = {
            field: attrs.get(field, getattr(self.instance, field, None))
            for field in (
                "discount_type",
                "percent_off",
                "fixed_amount",
                "valid_from",
                "valid_until",
            )
        }
        try:
            Coupon(**merged).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict)
        return attrs


class BulkPriceUpdateSerializer(serializers.Serializer):
    """
    Input for the bulk ProductVariant price update.

    Operates on ProductVariant.price — the real, authoritative price since
    Epic 3 — never on the legacy Product.price/Product.stock fields that
    AdminProductSerializer still exposes.

    dry_run defaults to True ON PURPOSE: a bulk price mutation must be
    committed deliberately (dry_run=false), never by omission. (DRF would
    read an absent BooleanField as False for form-encoded bodies, but a
    field `default` also becomes its empty-form value, so an omitted
    dry_run stays True for JSON and form requests alike — tested.)
    """

    AdjustmentType = PriceAdjustmentLog.AdjustmentType

    adjustment_type = serializers.ChoiceField(choices=AdjustmentType.choices)
    # Percent points (1-100) or a Rial amount, depending on adjustment_type.
    value = serializers.IntegerField(min_value=1, max_value=MAX_RIAL_AMOUNT)
    category_id = serializers.IntegerField(required=False, allow_null=True)
    brand_id = serializers.IntegerField(required=False, allow_null=True)
    variant_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True,
    )
    dry_run = serializers.BooleanField(default=True)

    def validate_category_id(self, value):
        if value and not Category.objects.filter(pk=value).exists():
            raise serializers.ValidationError("Category does not exist.")
        return value

    def validate_brand_id(self, value):
        if value and not Brand.objects.filter(pk=value).exists():
            raise serializers.ValidationError("Brand does not exist.")
        return value

    def validate(self, attrs):
        if not (
            attrs.get("category_id")
            or attrs.get("brand_id")
            or attrs.get("variant_ids")
        ):
            raise serializers.ValidationError(
                "Specify at least one of category_id, brand_id, or variant_ids "
                "to scope the update."
            )
        kind = attrs["adjustment_type"]
        value = attrs["value"]
        if kind in (
            self.AdjustmentType.PERCENT_INCREASE,
            self.AdjustmentType.PERCENT_DECREASE,
        ):
            # Both directions: a decrease over 100 is meaningless and, since
            # decreases are floored at 0, would silently zero every price.
            if value > 100:
                raise serializers.ValidationError(
                    {"value": "Percentage adjustment cannot exceed 100."}
                )
        elif value % RIAL_PER_TOMAN:
            # Prices are whole-Toman (multiples of 10 Rial) at the DB level.
            raise serializers.ValidationError(
                {"value": "Fixed amount must be a multiple of 10 Rial (whole Toman)."}
            )
        return attrs


class BulkProductImportSerializer(serializers.Serializer):
    """
    Multipart input for POST admin/products/bulk-import/.

    dry_run defaults to True (preview only; nothing is kept) — committing
    needs an explicit dry_run=false, as with the bulk price update. An
    unrecognised value (e.g. "banana") is a 400 rather than being guessed.
    """

    file = serializers.FileField()
    dry_run = serializers.BooleanField(default=True)

    def validate_file(self, value):
        # Content check BEFORE the importer reads the file as data
        # (core.validators.validate_uploaded_spreadsheet — see its notes on how
        # strong that check is for each format). Same hook shape as the image
        # serializers, and the same {"file": [message]} 400 the importer's own
        # FileError produces.
        return validate_uploaded_spreadsheet(value)
