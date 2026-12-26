"""Response shapes and parameters shared by the per-app OpenAPI ``schema.py`` modules.

These serializers only describe the API for drf-spectacular. No view uses them to
read or render data, so changing one changes the documentation, never a response.
"""

from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework import serializers


class DetailSerializer(serializers.Serializer):
    detail = serializers.CharField()


def error(description, serializer=DetailSerializer):
    return OpenApiResponse(serializer, description=description)


VALIDATION_ERROR = OpenApiResponse(
    {"type": "object", "additionalProperties": True},
    description="Validation errors, keyed by field name.",
)


def query(name, description, type=str, **kwargs):
    return OpenApiParameter(name, type, description=description, **kwargs)


class HealthChecksSerializer(serializers.Serializer):
    database = serializers.BooleanField()
    celery = serializers.BooleanField()


class HealthSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["healthy", "unhealthy"])
    checks = HealthChecksSerializer()


health = extend_schema_view(
    get=extend_schema(
        summary="Health check (database and Celery)",
        responses={200: HealthSerializer, 503: HealthSerializer},
    )
)


# DRF leaves a `source="relation.name"` field out of the body when the relation is
# null, and `default=None` sends null. drf-spectacular infers neither.
OMITTED_WHEN_NULL = {
    "AdminProduct": ("category_name", "brand_name"),
    "AdminCategory": ("parent_name",),
    "AdminPost": ("category_name",),
    "WishlistProduct": ("category_name",),
}
NULLABLE = {"AdminReview": ("user_email",)}


def describe_null_relations(result, generator, request, public):
    """Postprocessing hook. A renamed component raises KeyError, so it cannot rot silently."""
    schemas = result["components"]["schemas"]
    for component, fields in OMITTED_WHEN_NULL.items():
        target = schemas[component]
        target["required"] = [f for f in target.get("required", []) if f not in fields]
    for component, fields in NULLABLE.items():
        for field in fields:
            schemas[component]["properties"][field]["nullable"] = True
    return result
