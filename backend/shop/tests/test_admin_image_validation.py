"""
ProductImage (gallery) uploads have no API endpoint — they are added through the
Django admin only — so the shared content-based validator is attached to the
model field itself (core.validators.UploadedImageValidator), where the admin's
ModelForm validation reaches it.
"""

import io
import os
import struct
import zlib

import pytest
from django.contrib.admin.sites import (
    site as admin_site,
)  # noqa: F401  (ensures admin is loaded)
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image, ImageFile

from shop.models import ProductImage
from shop.tests.factories import ProductFactory, UserFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture(autouse=True)
def tolerant_pillow(monkeypatch):
    # weasyprint turns Pillow's tolerance for truncated files on process-wide once
    # imported; truncated uploads must still be rejected.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)


@pytest.fixture
def admin_http(client):
    staff = UserFactory(is_staff=True, is_superuser=True)
    # UserFactory skips its post-generation save, so the hashed password never
    # reaches the DB; without this the session-hash check logs the user out again.
    staff.save()
    client.force_login(staff)
    return client


def _encode(fmt, size=(120, 90)):
    buf = io.BytesIO()
    Image.new("RGB", size, "red").save(buf, fmt)
    return buf.getvalue()


def _noise(fmt, side):
    buf = io.BytesIO()
    Image.frombytes("RGB", (side, side), os.urandom(side * side * 3)).save(buf, fmt)
    return buf.getvalue()


def _bomb():
    def chunk(kind, body):
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 7000, 7000, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\x00"))
        + chunk(b"IEND", b"")
    )


def _upload(data, name="g.jpg", content_type="image/jpeg"):
    return SimpleUploadedFile(name, data, content_type=content_type)


def _stored(root):
    return [
        p
        for p in root.rglob("*")
        if p.is_file() and "CACHE" not in p.relative_to(root).parts
    ]


def _add(client, product, file):
    return client.post(
        reverse("admin:shop_productimage_add"),
        {"product": product.pk, "image": file},
    )


def test_valid_gallery_image_is_accepted_through_the_admin(admin_http, media_root):
    product = ProductFactory()
    response = _add(admin_http, product, _upload(_encode("JPEG")))
    assert response.status_code == 302
    assert ProductImage.objects.filter(product=product).count() == 1
    (stored,) = _stored(media_root)
    with Image.open(stored) as img:
        img.load()
        assert img.format == "WEBP"


BAD = {
    "html-claiming-jpeg": (
        b"<html><script>alert(1)</script></html>",
        "image/jpeg",
        "not an image",
    ),
    "gif-claiming-jpeg": (
        _encode("GIF"),
        "image/jpeg",
        "Unsupported image format: GIF",
    ),
    "truncated-jpeg": (_noise("JPEG", 300)[:1500], "image/jpeg", "not an image"),
    "pixel-bomb": (_bomb(), "image/png", "megapixels"),
}


@pytest.mark.parametrize("case", BAD)
def test_bad_gallery_upload_is_rejected_by_the_admin_form(admin_http, media_root, case):
    data, claimed, expected = BAD[case]
    product = ProductFactory()
    response = _add(admin_http, product, _upload(data, "evil.jpg", claimed))
    assert response.status_code == 200  # form redisplayed with errors
    errors = response.context["adminform"].form.errors
    assert "image" in errors and expected in " ".join(errors["image"])
    assert ProductImage.objects.count() == 0
    assert _stored(media_root) == []


def test_gallery_image_over_the_10_mb_limit_is_rejected(admin_http, media_root):
    big = _noise("PNG", 2000)  # ~12 MB
    assert len(big) > 10 * 1024 * 1024
    response = _add(admin_http, ProductFactory(), _upload(big, "big.png", "image/png"))
    assert response.status_code == 200
    assert "under 10 MB" in " ".join(response.context["adminform"].form.errors["image"])
    assert ProductImage.objects.count() == 0


def test_validation_applies_to_full_clean_for_inlines_and_forms():
    product = ProductFactory()
    bad = ProductImage(product=product, image=_upload(_encode("GIF"), "x.jpg"))
    with pytest.raises(ValidationError) as exc:
        bad.full_clean()
    assert "image" in exc.value.message_dict


def test_already_stored_legacy_files_do_not_block_unrelated_admin_saves(media_root):
    # A gallery image stored before this validator existed (here: a GIF) must not
    # make `full_clean()` fail when the row is re-saved without a new upload.
    product = ProductFactory()
    row = ProductImage.objects.create(
        product=product, image=_upload(_encode("GIF"), "old.gif")
    )
    row = ProductImage.objects.get(pk=row.pk)  # loaded from the DB: committed file
    row.full_clean()  # no error
