from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import serializers

from core.schema import VALIDATION_ERROR, DetailSerializer, error, query
from core.serializers import RialSerializerField
from shop.serializers import ProductVariantSerializer

from . import serializers as s

S = serializers


def _serializer(name, **fields):
    return type(name, (S.Serializer,), fields)


def _optional_datetime():
    return S.DateTimeField(allow_null=True)


# ── Customer account ─────────────────────────────────────────────────────────

AvatarResult = _serializer(
    "AvatarResultSerializer", avatar_url=S.CharField(allow_null=True)
)
UserSummary = _serializer(
    "UserSummarySerializer",
    total_orders=S.IntegerField(),
    total_spent=RialSerializerField(),
    wishlist_count=S.IntegerField(),
    reviews_count=S.IntegerField(),
    pending_orders=S.IntegerField(),
)

profile = extend_schema_view(
    get=extend_schema(summary="Get the account profile", responses=s.ProfileSerializer),
    patch=extend_schema(
        summary="Update the account profile",
        request=s.ProfileUpdateSerializer,
        responses={200: s.ProfileSerializer, 400: VALIDATION_ERROR},
    ),
)
avatar = extend_schema_view(
    post=extend_schema(
        summary="Upload a profile picture",
        request={"multipart/form-data": s.AvatarUploadSerializer},
        responses={200: AvatarResult, 400: VALIDATION_ERROR},
    )
)
change_password = extend_schema_view(
    post=extend_schema(
        summary="Change password",
        request=s.ChangePasswordSerializer,
        responses={200: DetailSerializer, 400: VALIDATION_ERROR},
    )
)
notification_settings = extend_schema_view(
    get=extend_schema(
        summary="Get notification preferences",
        responses=s.NotificationSettingsSerializer,
    ),
    patch=extend_schema(
        summary="Update notification preferences",
        request=s.NotificationSettingsSerializer,
        responses={200: s.NotificationSettingsSerializer, 400: VALIDATION_ERROR},
    ),
)
summary = extend_schema_view(
    get=extend_schema(summary="Account dashboard totals", responses=UserSummary)
)

# ── Wishlist ─────────────────────────────────────────────────────────────────

WishlistVariant = _serializer(
    "WishlistSelectionSerializer",
    wishlist_item_id=S.IntegerField(),
    product=S.CharField(),
    variants=ProductVariantSerializer(many=True),
)
WishlistUnavailable = _serializer(
    "WishlistUnavailableSerializer",
    wishlist_item_id=S.IntegerField(),
    product=S.CharField(),
)
MoveAllResult = _serializer(
    "WishlistMoveAllResultSerializer",
    moved=S.ListField(child=S.CharField()),
    needs_selection=WishlistVariant(many=True),
    unavailable=WishlistUnavailable(many=True),
)
NeedsSelection = _serializer(
    "WishlistNeedsSelectionSerializer",
    detail=S.CharField(),
    needs_selection=S.BooleanField(),
    variants=ProductVariantSerializer(many=True),
)
MoveRequest = _serializer(
    "WishlistMoveSerializer", variant_id=S.IntegerField(required=False)
)

wishlist = extend_schema_view(
    move_to_cart=extend_schema(
        summary="Move a wishlist item to the cart",
        description="Send `variant_id` when the product has several purchasable variants.",
        request=MoveRequest,
        responses={
            200: DetailSerializer,
            300: OpenApiResponse(
                NeedsSelection, description="Choose a variant and repeat."
            ),
            400: VALIDATION_ERROR,
            404: error("Not on your wishlist."),
        },
    ),
    move_all_to_cart=extend_schema(
        summary="Move every unambiguous wishlist item to the cart",
        request=None,
        responses=MoveAllResult,
    ),
)

# ── Admin reports ────────────────────────────────────────────────────────────

PERIOD = [
    query("period", "Reporting period, for example `30d`."),
    query("start", "Start date, for a custom period.", OpenApiTypes.DATE),
    query("end", "End date, for a custom period.", OpenApiTypes.DATE),
]
LIMIT = query("limit", "Maximum rows.", int)

Change = _serializer(
    "MetricChangeSerializer",
    current=S.IntegerField(),
    change=S.FloatField(allow_null=True),
)
ProductCounts = _serializer(
    "ProductCountsSerializer",
    total=S.IntegerField(),
    low_stock=S.IntegerField(),
    out_of_stock=S.IntegerField(),
)
ChartPoint = _serializer(
    "RevenueByDaySerializer",
    date=S.DateField(),
    revenue=RialSerializerField(),
    orders=S.IntegerField(),
)
MonthPoint = _serializer(
    "RevenueByMonthSerializer",
    month=S.CharField(help_text="For example `Jan 2026`."),
    revenue=RialSerializerField(),
    orders=S.IntegerField(),
)
StatusCount = _serializer(
    "OrderStatusCountSerializer", status=S.CharField(), count=S.IntegerField()
)
TopProduct = _serializer(
    "TopProductSerializer",
    product_id=S.IntegerField(allow_null=True),
    product_name=S.CharField(),
    total_sold=S.IntegerField(),
    revenue=RialSerializerField(),
)
TopVariant = _serializer(
    "TopVariantSerializer",
    variant_sku=S.CharField(),
    product_name=S.CharField(),
    variant_attributes=S.DictField(allow_null=True),
    total_sold=S.IntegerField(),
    revenue=RialSerializerField(),
)
UserStats = _serializer(
    "UserStatsSerializer",
    total=S.IntegerField(),
    active=S.IntegerField(),
    verified=S.IntegerField(),
    new_this_month=S.IntegerField(),
    admins=S.IntegerField(),
)
ProductStats = _serializer(
    "ProductStatsSerializer",
    total=S.IntegerField(),
    on_sale=S.IntegerField(),
    new=S.IntegerField(),
    out_of_stock=S.IntegerField(),
    low_stock=S.IntegerField(),
    avg_rating=S.FloatField(),
)
RecentOrder = _serializer(
    "RecentOrderSerializer",
    id=S.IntegerField(),
    order_number=S.CharField(),
    full_name=S.CharField(),
    email=S.EmailField(),
    status=S.CharField(),
    total=RialSerializerField(),
    items_count=S.IntegerField(),
    created_at=S.DateTimeField(),
)
Overview = _serializer(
    "AdminOverviewSerializer",
    revenue=Change(),
    orders=Change(),
    users=Change(),
    products=ProductCounts(),
    revenue_chart=ChartPoint(many=True),
    order_status_distribution=StatusCount(many=True),
    monthly_revenue=MonthPoint(many=True),
    top_products=TopProduct(many=True),
    user_stats=UserStats(),
    product_stats=ProductStats(),
    recent_orders=RecentOrder(many=True),
)
Funnel = _serializer(
    "ConversionFunnelSerializer",
    carts_with_items=S.IntegerField(allow_null=True),
    orders_created=S.IntegerField(),
    orders_completed=S.IntegerField(),
    cart_to_checkout_rate=S.FloatField(allow_null=True),
    checkout_to_purchase_rate=S.FloatField(allow_null=True),
    overall_cart_to_purchase_rate=S.FloatField(allow_null=True),
    cart_tracking_since=_optional_datetime(),
)
Revenue = _serializer(
    "AdminRevenueSerializer",
    monthly_revenue=MonthPoint(many=True),
    top_products=TopProduct(many=True),
)
TopProducts = _serializer("TopProductsSerializer", top_products=TopProduct(many=True))
TopVariants = _serializer("TopVariantsSerializer", top_variants=TopVariant(many=True))


def _report(summary_text, response, parameters=(), description=None):
    return extend_schema_view(
        get=extend_schema(
            summary=summary_text,
            description=description,
            parameters=list(parameters),
            responses=(
                {200: response, 400: error("Invalid parameters.")}
                if parameters
                else response
            ),
        )
    )


overview = _report("Admin dashboard overview", Overview, PERIOD)
funnel = _report(
    "Cart to purchase conversion funnel",
    Funnel,
    PERIOD,
    "Distinct carts with an add in the period, orders created in the period, and how many of "
    "those orders are now processing, shipped or delivered. Rates are percentages. Cart "
    "figures are null when the period starts before cart tracking began. Carts and orders are "
    "counted independently, so the cart rates do not follow one cohort.",
)
revenue = _report(
    "Monthly revenue and top products",
    Revenue,
    [query("months", "Months of history.", int), *PERIOD],
)
top_products = _report("Best-selling products", TopProducts, [LIMIT, *PERIOD])
top_variants = _report("Best-selling variants", TopVariants, [LIMIT, *PERIOD])
user_stats = _report("User counts", UserStats)
product_stats = _report("Product counts", ProductStats)

# ── Admin inventory and coupons ──────────────────────────────────────────────


def _rows(name, **extra):
    common = dict(
        variant_id=S.IntegerField(),
        product_id=S.IntegerField(),
        sku=S.CharField(),
        product_name=S.CharField(),
        color=S.CharField(allow_null=True),
        admin_url=S.URLField(),
    )
    return _serializer(name, **common, **extra)


def _listing(name, row, **extra):
    return _serializer(name, count=S.IntegerField(), results=row(many=True), **extra)


LowStockRow = _rows(
    "LowStockRowSerializer",
    stock=S.IntegerField(),
    low_stock_threshold=S.IntegerField(),
)
OutOfStockRow = _rows("OutOfStockRowSerializer", last_stock_change_at=S.DateTimeField())


ExpiryRow = _rows(
    "ExpiryRowSerializer",
    stock=S.IntegerField(),
    expiration_date=S.DateField(),
    days_until_expiry=S.IntegerField(help_text="Negative once expired."),
)

low_stock = _report(
    "Low-stock variants", _listing("LowStockSerializer", LowStockRow), [LIMIT]
)
out_of_stock = _report(
    "Out-of-stock variants", _listing("OutOfStockSerializer", OutOfStockRow), [LIMIT]
)
near_expiry = _report(
    "Variants close to expiry",
    _listing("NearExpirySerializer", ExpiryRow, days=S.IntegerField()),
    [LIMIT, query("days", "Look-ahead window, 0 to 365.", int)],
)
expired = _report(
    "Expired variants still on sale", _listing("ExpiredSerializer", ExpiryRow), [LIMIT]
)

CouponUsageRow = _serializer(
    "CouponUsageRowSerializer",
    coupon_id=S.IntegerField(),
    code=S.CharField(),
    discount_type=S.CharField(),
    redemption_count=S.IntegerField(),
    max_uses=S.IntegerField(allow_null=True),
    usage_rate_pct=S.FloatField(allow_null=True),
    total_discount_given=RialSerializerField(),
    total_order_value=RialSerializerField(),
    is_active=S.BooleanField(),
    valid_until=S.DateTimeField(),
)
coupon_usage = _report(
    "Coupon usage", _listing("CouponUsageSerializer", CouponUsageRow), [LIMIT]
)

# ── Admin bulk operations ────────────────────────────────────────────────────

PricePreview = _serializer(
    "PricePreviewRowSerializer",
    variant_id=S.IntegerField(),
    sku=S.CharField(),
    product_name=S.CharField(),
    old_price=RialSerializerField(),
    new_price=RialSerializerField(),
)
PriceResult = _serializer(
    "BulkPriceUpdateResultSerializer",
    dry_run=S.BooleanField(),
    affected_count=S.IntegerField(required=False, help_text="Dry run only."),
    changed_count=S.IntegerField(required=False, help_text="Dry run only."),
    preview=PricePreview(many=True, required=False),
    matched_count=S.IntegerField(required=False, help_text="Applied only."),
    updated_count=S.IntegerField(required=False, help_text="Applied only."),
    log_id=S.IntegerField(required=False, help_text="Applied only."),
)
ImportResult = _serializer(
    "BulkImportResultSerializer",
    dry_run=S.BooleanField(),
    total_rows=S.IntegerField(),
    created_count=S.IntegerField(),
    updated_count=S.IntegerField(),
    products_created_count=S.IntegerField(),
    error_count=S.IntegerField(),
    errors=S.ListField(child=S.DictField()),
    preview=S.ListField(child=S.DictField()),
)
StockResult = _serializer(
    "StockResultSerializer", id=S.IntegerField(), stock=S.IntegerField()
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FILE_RESPONSES = {
    (200, "text/csv"): OpenApiTypes.BINARY,
    (200, XLSX): OpenApiTypes.BINARY,
    (400, "application/json"): VALIDATION_ERROR,
}
FILE_TYPE = query("file_type", "Default `csv`.", enum=["csv", "xlsx"])

bulk_price = extend_schema_view(
    post=extend_schema(
        summary="Adjust many variant prices",
        description="`dry_run` defaults to true and only previews. Send false to apply.",
        request=s.BulkPriceUpdateSerializer,
        responses={200: PriceResult, 400: VALIDATION_ERROR},
    )
)
bulk_import = extend_schema_view(
    post=extend_schema(
        summary="Import products from CSV or XLSX",
        request={"multipart/form-data": s.BulkProductImportSerializer},
        responses={200: ImportResult, 400: VALIDATION_ERROR},
    )
)
import_template = extend_schema_view(
    get=extend_schema(
        summary="Download the import template",
        parameters=[FILE_TYPE],
        responses=FILE_RESPONSES,
    )
)
bulk_export = extend_schema_view(
    get=extend_schema(
        summary="Export the catalogue, one row per variant",
        parameters=[
            FILE_TYPE,
            query("category", "Category filter."),
            query("brand", "Brand filter."),
            query("is_sale", "On-sale filter.", bool),
            query("is_new", "New-arrival filter.", bool),
            query("min_price", "Minimum variant price, Rial.", int),
            query("max_price", "Maximum variant price, Rial.", int),
            query("in_stock", "Stock filter.", bool),
            query("search", "Product search."),
        ],
        responses=FILE_RESPONSES,
    )
)
adjust_stock = extend_schema_view(
    post=extend_schema(
        summary="Adjust a variant's stock",
        request=s.AdjustStockSerializer,
        responses={
            200: StockResult,
            400: VALIDATION_ERROR,
            404: error("No such variant."),
        },
    )
)

# ── Admin viewsets ───────────────────────────────────────────────────────────

admin_orders = extend_schema_view(
    export_csv=extend_schema(
        summary="Export the filtered orders as CSV",
        responses={(200, "text/csv"): OpenApiTypes.BINARY},
    )
)
Resolved = _serializer("ResolvedReportsSerializer", resolved=S.IntegerField())
admin_reviews = extend_schema_view(
    list=extend_schema(
        parameters=[
            query("status", "Moderation state.", enum=["pending", "approved"]),
            query("has_reports", "Only reviews with unresolved reports.", bool),
        ]
    ),
    # The route answers 405; reviews are written through the storefront.
    create=extend_schema(exclude=True),
    resolve_reports=extend_schema(
        summary="Resolve a review's reports",
        description="Does not re-publish a review that reports had hidden.",
        request=None,
        responses=Resolved,
    ),
)
admin_coupons = extend_schema_view(
    destroy=extend_schema(
        responses={204: None, 409: error("Already redeemed: deactivate it instead.")}
    )
)
