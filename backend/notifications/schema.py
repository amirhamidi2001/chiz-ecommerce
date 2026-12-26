from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers


class MarkedReadSerializer(serializers.Serializer):
    updated = serializers.IntegerField()


mark_all_read = extend_schema_view(
    post=extend_schema(
        summary="Mark all notifications read",
        request=None,
        responses=MarkedReadSerializer,
    )
)
