import django_filters
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import serializers

from core.schema import VALIDATION_ERROR, DetailSerializer, error, query

from .filters import ProductFilter
from .serializers import (
    ProductListSerializer,
    ReviewCreateSerializer,
    ReviewReportCreateSerializer,
    ReviewSerializer,
    StockAlertSubscriptionSerializer,
)

SEARCH = query(
    "search",
    "Full-text search (Persian-aware). Results are ranked unless `ordering` is set.",
)


def _filter_parameters():
    """One query parameter per ProductFilter field, so the facet list cannot drift from it."""
    params = []
    for name, f in ProductFilter.base_filters.items():
        kind = str
        if isinstance(f, django_filters.BooleanFilter):
            kind = bool
        elif isinstance(f, django_filters.NumberFilter):
            kind = float
        params.append(query(name, "Same meaning as on the product list.", kind))
    return params


class FacetCountsSerializer(serializers.Serializer):
    skin_type = serializers.DictField(child=serializers.IntegerField())
    hair_type = serializers.DictField(child=serializers.IntegerField())
    gender = serializers.DictField(child=serializers.IntegerField())
    is_cruelty_free = serializers.IntegerField()
    is_vegan = serializers.IntegerField()
    is_organic = serializers.IntegerField()


class HomeRecommendationsSerializer(serializers.Serializer):
    viewed_product_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text="At most 20 are used.",
    )


product_list = extend_schema_view(
    get=extend_schema(
        summary="List, filter and search products",
        description="Paginated. Prices are integer Rial. Responses are cached for 60 seconds.",
        parameters=[SEARCH],
    )
)
suggest = extend_schema_view(
    get=extend_schema(
        summary="Autocomplete product names",
        parameters=[
            query("q", "At least 2 characters; shorter terms return an empty list.")
        ],
    )
)
facet_counts = extend_schema_view(
    get=extend_schema(
        summary="Count products per facet value",
        description="Each facet is counted with every other active filter applied, but not itself.",
        parameters=[SEARCH, *_filter_parameters()],
        responses={200: FacetCountsSerializer, 400: VALIDATION_ERROR},
    )
)
home_recommendations = extend_schema_view(
    post=extend_schema(
        summary="Recommend products for the home page",
        description=(
            "Category-affinity heuristic over the ids sent and, if logged in, past purchases. "
            "A POST only to carry the id list; it changes nothing."
        ),
        request=HomeRecommendationsSerializer,
        responses=ProductListSerializer(many=True),
    )
)
frequently_bought = extend_schema_view(
    get=extend_schema(summary="Products often ordered together with this one")
)
# The view inherits the default ordering and search backends but is a fixed, sliced list.
related = extend_schema_view(
    get=extend_schema(
        summary="Products in the same category",
        description="At most 8, best rated first. Not paginated.",
        parameters=[
            OpenApiParameter(name, str, OpenApiParameter.QUERY, exclude=True)
            for name in ("ordering", "search")
        ],
    )
)
review_create = extend_schema_view(
    post=extend_schema(
        summary="Review a product",
        description=(
            "One review per user and product. Photos are accepted only from verified "
            "purchasers. The review may await moderation before it is public."
        ),
        request={
            "multipart/form-data": ReviewCreateSerializer,
            "application/json": ReviewCreateSerializer,
        },
        responses={201: ReviewSerializer, 400: VALIDATION_ERROR},
    )
)
review_report = extend_schema_view(
    post=extend_schema(
        summary="Report a review",
        description="Three unresolved reports hide the review until staff act.",
        request=ReviewReportCreateSerializer,
        responses={
            201: OpenApiResponse(DetailSerializer, description="Report recorded."),
            200: OpenApiResponse(DetailSerializer, description="Already reported."),
            400: VALIDATION_ERROR,
            404: error("No such public review."),
        },
    )
)
stock_alert = extend_schema_view(
    post=extend_schema(
        summary="Ask to be told when a variant is back in stock",
        request=None,
        responses={
            201: StockAlertSubscriptionSerializer,
            200: OpenApiResponse(
                StockAlertSubscriptionSerializer, description="Already subscribed."
            ),
            400: error("The variant is in stock."),
        },
    ),
    delete=extend_schema(summary="Cancel a back-in-stock alert", responses={204: None}),
)
