"""
Audit guard: every serializer field that can RECEIVE an image upload must be a
known, validated upload path (or be read-only).

If this fails you added (or un-read-only'd) a serializer field that accepts an
uploaded image. Don't just add it to the list: give it a validate_<field> hook
that calls core.validators.validate_uploaded_image with a deliberate limit, add an
endpoint-level test next to the others, and then register it below.
"""

import importlib
import inspect

import pytest
from rest_framework import serializers

SERIALIZER_MODULES = [
    "shop.serializers",
    "accounts.serializers",
    "blog.serializers",
    "dashboard.serializers",
    "cart.serializers",
    "order.serializers",
    "promotions.serializers",
    "contact.serializers",
    "payments.serializers",
    "shipping.serializers",
    "notifications.serializers",
]

# The validated upload paths (all call validate_uploaded_image):
VALIDATED_UPLOAD_FIELDS = {
    "dashboard.serializers.AvatarUploadSerializer.image",
    "dashboard.serializers.AdminProductSerializer.thumbnail",
    "dashboard.serializers.AdminCategorySerializer.image",
    "dashboard.serializers.AdminBrandSerializer.logo",
    "dashboard.serializers.AdminPostSerializer.cover_image",
    "shop.serializers.ReviewCreateSerializer.images",
}

# Not images: a CSV/XLSX spreadsheet upload with its own validation.
NOT_IMAGE_UPLOADS = {"dashboard.serializers.BulkProductImportSerializer.file"}

# Public serializers that MUST stay read-only for their original-file field.
MUST_BE_READ_ONLY = [
    ("shop.serializers", "CategorySerializer", "image"),
    ("shop.serializers", "BrandSerializer", "logo"),
    ("shop.serializers", "ProductImageSerializer", "image"),
    ("shop.serializers", "ReviewImageSerializer", "image"),
]


def _writable_upload_fields():
    found = set()
    for module_name in SERIALIZER_MODULES:
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ != module_name or not issubclass(
                cls, serializers.Serializer
            ):
                continue
            for field_name, field in cls().fields.items():
                child = getattr(field, "child", None)
                accepts_file = isinstance(field, serializers.FileField) or isinstance(
                    child, serializers.FileField
                )
                if accepts_file and not field.read_only:
                    found.add(f"{module_name}.{name}.{field_name}")
    return found


def test_every_writable_upload_field_is_a_known_validated_path():
    assert _writable_upload_fields() == VALIDATED_UPLOAD_FIELDS | NOT_IMAGE_UPLOADS


@pytest.mark.parametrize("module_name, class_name, field_name", MUST_BE_READ_ONLY)
def test_public_serializers_cannot_be_used_to_upload(
    module_name, class_name, field_name
):
    cls = getattr(importlib.import_module(module_name), class_name)
    assert cls().fields[field_name].read_only is True
