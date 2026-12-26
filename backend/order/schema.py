from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import serializers

from core.schema import VALIDATION_ERROR, error
from payments.serializers import RefundRequestCreateSerializer, RefundRequestSerializer

from .serializers import OrderCreateSerializer, OrderListSerializer, OrderSerializer


class UnavailableItemSerializer(serializers.Serializer):
    product_name = serializers.CharField()
    reason = serializers.CharField()
    reason_code = serializers.ChoiceField(choices=["unavailable", "out_of_stock"])


class ReorderResultSerializer(serializers.Serializer):
    added_count = serializers.IntegerField()
    added = serializers.ListField(child=serializers.CharField())
    unavailable = UnavailableItemSerializer(many=True)


NOT_FOUND = error("No such order for this user.")

order_list_create = extend_schema_view(
    get=extend_schema(
        summary="List the user's orders",
        description="Not paginated.",
        responses=OrderListSerializer(many=True),
    ),
    post=extend_schema(
        summary="Check out: create an order from the cart",
        description=(
            "Creates a `pending` order from the server-side cart and reserves stock. Prices, "
            "tax, discount and totals are computed by the server (integer Rial). Send either "
            "`address_id` (a saved address) or the address fields. Get `shipping_carrier_id` "
            "and `shipping_rate_id` from the shipping quote. The order is not paid: call "
            "payment initiation next."
        ),
        request=OrderCreateSerializer,
        responses={201: OrderSerializer, 400: VALIDATION_ERROR},
    ),
)

order_detail = extend_schema_view(
    get=extend_schema(
        summary="Get one order", responses={200: OrderSerializer, 404: NOT_FOUND}
    ),
    patch=extend_schema(
        summary="Cancel an order",
        description="The only change allowed. Restores stock and frees any coupon use.",
        request={
            "application/json": {
                "type": "object",
                "properties": {"status": {"type": "string", "enum": ["cancelled"]}},
                "required": ["status"],
            }
        },
        responses={
            200: OrderSerializer,
            400: error("Not a cancellation, or too late to cancel."),
            404: NOT_FOUND,
        },
    ),
)

refund_request = extend_schema_view(
    post=extend_schema(
        summary="Request a refund",
        description=(
            "For processing, shipped or delivered orders. `amount` (Rial) defaults to the "
            "order total. This records a request for staff; it moves no money."
        ),
        request=RefundRequestCreateSerializer,
        responses={201: RefundRequestSerializer, 400: VALIDATION_ERROR, 404: NOT_FOUND},
    )
)

invoice = extend_schema_view(
    get=extend_schema(
        summary="Download the PDF invoice",
        description="For the order's owner or staff.",
        responses={
            (200, "application/pdf"): OpenApiTypes.BINARY,
            (403, "application/json"): error("Not your order."),
            (404, "application/json"): OpenApiResponse(description="No such order."),
        },
    )
)

reorder = extend_schema_view(
    post=extend_schema(
        summary="Put a past order's items back in the cart",
        description=(
            "Adds every still-purchasable item to the current cart and lists the others. "
            "Returns 200 even if nothing could be added."
        ),
        request=None,
        responses={
            200: ReorderResultSerializer,
            404: error("No such order for this user."),
        },
    )
)
