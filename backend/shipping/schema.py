from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers

from core.schema import VALIDATION_ERROR
from core.serializers import RialSerializerField

from .serializers import ShippingQuoteSerializer


class ShippingOptionSerializer(serializers.Serializer):
    carrier_id = serializers.IntegerField()
    carrier_name = serializers.CharField()
    rate_id = serializers.IntegerField()
    price = RialSerializerField(help_text="Rial.")
    estimated_days_min = serializers.IntegerField()
    estimated_days_max = serializers.IntegerField()


class ShippingQuoteResultSerializer(serializers.Serializer):
    options = ShippingOptionSerializer(many=True)


quote = extend_schema_view(
    post=extend_schema(
        summary="Quote shipping for the current cart",
        description="Prices each active carrier for the destination and the cart's weight.",
        request=ShippingQuoteSerializer,
        responses={200: ShippingQuoteResultSerializer, 400: VALIDATION_ERROR},
    )
)
