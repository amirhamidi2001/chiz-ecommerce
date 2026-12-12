"""
core/tests/test_upload_validation_coverage.py
─────────────────────────────────────────────
Part 1 of the upload-validation audit: is the content-based validator really in
front of EVERY way an image (or spreadsheet) can get into the system?

Two kinds of test:

* Admin forms. The seven ImageFields are written through two doors — DRF
  serializers and the Django admin. Epic 20 covered the serializers and the one
  admin-only field (ProductImage.image, via a model-field validator). The other
  five fields are ALSO editable in the Django admin, where Django's stock
  forms.ImageField only checks "does Pillow open it": it accepts GIF/BMP/TIFF,
  has no size cap, and (because verify() is close to a no-op for JPEG) accepts a
  truncated JPEG. `test_admin_form_rejects_*` pins the behaviour per field.

* Coverage inventory. These tests enumerate the project instead of listing its
  fields by hand, so an ImageField (or upload serializer) added by a LATER epic
  fails here until it is validated — the audit stays true after it is written.
"""

import importlib
import inspect
import io
import os

import pytest
from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import models
from django.test import RequestFactory
from PIL import Image
from rest_framework import serializers

from core.validators import UploadedImageValidator

pytestmark = pytest.mark.django_db

# (model label, field name) for the five fields editable in the admin whose ONLY
# protection used to be the serializer, with the size limit their API path uses.
ADMIN_EDITABLE_IMAGE_FIELDS = [
    ("accounts.Profile", "image"),
    ("shop.Category", "image"),
    ("shop.Brand", "logo"),
    ("shop.Product", "thumbnail"),
    ("blog.Post", "cover_image"),
]


def _admin_request():
    request = RequestFactory().get("/")
    request.user = get_user_model()(is_active=True, is_staff=True, is_superuser=True)
    return request


def admin_form_field(model_label, field_name):
    model = apps.get_model(model_label)
    model_admin = admin.site._registry[model]
    return model_admin.get_form(_admin_request()).base_fields[field_name]


def _jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (120, 90), "red").save(buf, "JPEG")
    return buf.getvalue()


def _noisy(fmt, side):
    buf = io.BytesIO()
    Image.frombytes("RGB", (side, side), os.urandom(side * side * 3)).save(buf, fmt)
    return buf.getvalue()


def _clean(form_field, data, name="upload.jpg"):
    return form_field.clean(SimpleUploadedFile(name, data), initial=None)


def codes(exc_info):
    # Django's form layer re-wraps field errors into a list, so the machine-readable
    # code lives on each entry of error_list, not on the outer exception.
    return [e.code for e in exc_info.value.error_list]


@pytest.fixture(autouse=True)
def strict_pillow_flag_off(monkeypatch):
    # weasyprint flips Pillow's "tolerate truncated files" switch process-wide once
    # imported; the validator must not depend on it.
    from PIL import ImageFile

    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)


@pytest.mark.parametrize("model_label, field_name", ADMIN_EDITABLE_IMAGE_FIELDS)
class TestAdminFormsValidateImageContent:

    def test_admin_form_accepts_a_valid_jpeg(self, model_label, field_name):
        assert _clean(admin_form_field(model_label, field_name), _jpeg())

    def test_admin_form_rejects_a_format_outside_the_allow_list(
        self, model_label, field_name
    ):
        # A perfectly valid GIF: Django's own form field is happy with it.
        buf = io.BytesIO()
        Image.new("RGB", (40, 40), "blue").save(buf, "GIF")
        with pytest.raises(ValidationError) as exc:
            _clean(admin_form_field(model_label, field_name), buf.getvalue(), "a.gif")
        assert codes(exc) == ["unsupported_image_format"]

    def test_admin_form_rejects_a_truncated_jpeg(self, model_label, field_name):
        # Valid header, damaged body: only a full decode notices (verify() does not).
        data = _noisy("JPEG", 300)
        with pytest.raises(ValidationError) as exc:
            _clean(
                admin_form_field(model_label, field_name),
                data[: len(data) // 2],
                "cut.jpg",
            )
        assert codes(exc) == ["invalid_image"]

    def test_admin_form_field_carries_the_shared_validator(
        self, model_label, field_name
    ):
        validators_ = admin_form_field(model_label, field_name).validators
        assert any(isinstance(v, UploadedImageValidator) for v in validators_)


def test_admin_brand_logo_uses_the_2_mb_limit_its_api_path_uses():
    # Large but otherwise valid (random-noise PNG ~ 4 MB): only the size cap rejects it.
    with pytest.raises(ValidationError) as exc:
        _clean(admin_form_field("shop.Brand", "logo"), _noisy("PNG", 1200), "big.png")
    assert codes(exc) == ["image_too_large"]
    assert "2 MB" in exc.value.messages[0]


def test_already_stored_files_do_not_block_an_unrelated_admin_save():
    # Re-saving a Category without touching its image passes the stored FieldFile
    # back through validation; legacy files must not start failing.
    from shop.models import Category

    form_field = admin_form_field("shop.Category", "image")
    category = Category(name="Legacy")
    category.image.name = "categories/legacy.gif"  # committed, never opened
    assert form_field.clean(None, initial=category.image) == category.image


# ─── Coverage inventory ───────────────────────────────────────────────────────
APPS_WITH_SERIALIZERS = [
    "accounts", "shop", "dashboard", "order", "cart", "blog", "contact", "chat",
    "notifications", "payments", "shipping", "promotions", "core",
]  # fmt: skip


def _project_image_fields():
    for model in apps.get_models():
        if model.__module__.split(".")[0] not in APPS_WITH_SERIALIZERS:
            continue
        for field in model._meta.get_fields():
            if isinstance(field, models.FileField):  # ImageField subclasses it
                yield model, field


def _serializer_classes():
    for app in APPS_WITH_SERIALIZERS:
        try:
            module = importlib.import_module(f"{app}.serializers")
        except ModuleNotFoundError:
            continue
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if issubclass(cls, serializers.BaseSerializer) and (
                cls.__module__ == module.__name__
            ):
                yield cls


def _writable_upload_fields(cls):
    try:
        fields = cls().fields
    except (
        Exception
    ):  # noqa: BLE001 — serializers needing context are not upload surfaces
        return
    for name, field in fields.items():
        if field.read_only:
            continue
        if isinstance(field, serializers.FileField):  # ImageField subclasses it
            yield name, field, field
        elif isinstance(field, serializers.ListField) and isinstance(
            field.child, serializers.FileField
        ):
            yield name, field, field.child


def test_every_model_file_field_is_an_image_field_known_to_this_audit():
    # A FileField that is not an ImageField would bypass every image check; there
    # are none today. If one is added, decide its validation deliberately.
    found = {
        f"{m._meta.label}.{f.name}"
        for m, f in _project_image_fields()
        if not isinstance(f, models.ImageField)
    }
    assert found == set()


def test_every_model_image_field_is_in_the_audited_set():
    found = {
        f"{m._meta.label}.{f.name}"
        for m, f in _project_image_fields()
        if isinstance(f, models.ImageField)
    }
    assert found == {
        "accounts.Profile.image",
        "shop.Category.image",
        "shop.Brand.logo",
        "shop.Product.thumbnail",
        "shop.ProductImage.image",
        "shop.ReviewImage.image",
        "blog.Post.cover_image",
    }, (
        "An ImageField was added or removed. Add it to this set ONLY after its "
        "admin form AND its serializer(s) validate content."
    )


def test_every_image_field_editable_in_the_admin_validates_content():
    unprotected = []
    for model, field in _project_image_fields():
        model_admin = admin.site._registry.get(model)
        if model_admin is None:
            continue
        form_field = model_admin.get_form(_admin_request()).base_fields.get(field.name)
        if form_field is None:
            continue
        # Either door counts: a validator on the form field (the admin mixin) or on the
        # model field (ProductImage.image; the admin form runs it through full_clean()).
        on_form = any(
            isinstance(v, UploadedImageValidator) for v in form_field.validators
        )
        on_model = any(isinstance(v, UploadedImageValidator) for v in field.validators)
        if not (on_form or on_model):
            unprotected.append(f"{model._meta.label}.{field.name}")
    assert unprotected == []


def test_every_writable_serializer_upload_field_calls_the_content_validator():
    unprotected = []
    for cls in _serializer_classes():
        for name, _top, child in _writable_upload_fields(cls):
            hook = getattr(cls, f"validate_{name}", None)
            source = inspect.getsource(hook) if hook else ""
            is_image = isinstance(child, serializers.ImageField)
            expected = (
                "validate_uploaded_image"
                if is_image
                else ("validate_uploaded_spreadsheet")
            )
            field_validators = " ".join(
                getattr(v, "__name__", type(v).__name__) for v in child.validators
            )
            if expected not in source and expected not in field_validators:
                unprotected.append(f"{cls.__module__}.{cls.__name__}.{name}")
    assert unprotected == []
