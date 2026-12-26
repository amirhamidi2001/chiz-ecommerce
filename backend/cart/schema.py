from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import serializers

from core.schema import VALIDATION_ERROR, error
from core.serializers import RialSerializerField

from .serializers import CartApplyCouponSerializer, CartSerializer

GUEST = (
    " Works without logging in: a guest cart is tied to the session cookie, so the "
    "client must send cookies."
)


class CartAddSerializer(serializers.Serializer):
    variant_id = serializers.IntegerField()
    quantity = serializers.IntegerField(required=False, default=1, min_value=1)


class AppliedCouponSerializer(serializers.Serializer):
    code = serializers.CharField()
    discount_amount = RialSerializerField(help_text="Rial.")


# A raw schema, so that PATCH does not turn the required field into an optional one.
QUANTITY = {
    "application/json": {
        "type": "object",
        "properties": {"quantity": {"type": "integer", "minimum": 1}},
        "required": ["quantity"],
    }
}

cart = extend_schema_view(
    get=extend_schema(
        summary="Get the current cart",
        description="Creates an empty cart if there is none." + GUEST,
        responses=CartSerializer,
    ),
    post=extend_schema(
        summary="Add a variant to the cart",
        description="Adds to the quantity if the variant is already in the cart."
        + GUEST,
        request=CartAddSerializer,
        responses={
            201: OpenApiResponse(CartSerializer, description="New line created."),
            200: OpenApiResponse(CartSerializer, description="Quantity increased."),
            400: VALIDATION_ERROR,
            404: VALIDATION_ERROR,
        },
    ),
)


def _update(summary):
    return extend_schema(
        summary=summary,
        request=QUANTITY,
        responses={
            200: CartSerializer,
            400: VALIDATION_ERROR,
            404: error("No such line in this cart."),
        },
    )


cart_item = extend_schema_view(
    put=_update("Set a cart line's quantity"),
    patch=_update("Set a cart line's quantity"),
    delete=extend_schema(
        summary="Remove a cart line",
        responses={200: CartSerializer, 404: error("No such line in this cart.")},
    ),
)

cart_clear = extend_schema_view(
    delete=extend_schema(
        summary="Empty the cart",
        description="Removes every line and any applied coupon.",
        responses={200: CartSerializer},
    )
)

apply_coupon = extend_schema_view(
    post=extend_schema(
        summary="Validate and apply a coupon",
        description=(
            "Requires a logged-in user; guests get a 400. This is a pre-check, not a "
            "reservation: checkout validates the coupon again and only then records a use. "
            "Category and product restrictions limit the discount to eligible lines."
        ),
        request=CartApplyCouponSerializer,
        responses={200: AppliedCouponSerializer, 400: VALIDATION_ERROR},
    ),
    delete=extend_schema(summary="Remove the applied coupon", responses={204: None}),
)
