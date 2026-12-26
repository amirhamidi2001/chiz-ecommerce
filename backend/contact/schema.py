from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers

from .serializers import ContactMessageSerializer


class ContactSentSerializer(serializers.Serializer):
    message = serializers.CharField()


class ContactErrorSerializer(serializers.Serializer):
    errors = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField())
    )


contact = extend_schema_view(
    post=extend_schema(
        summary="Send a contact-form message",
        auth=[],
        request=ContactMessageSerializer,
        responses={201: ContactSentSerializer, 400: ContactErrorSerializer},
    )
)
