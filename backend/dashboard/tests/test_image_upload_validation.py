"""
Endpoint-level proof that the shared content-based image validator
(core.validators.validate_uploaded_image) is wired into every upload path in the
dashboard app: the avatar upload and the four admin endpoints that accept an
image (product thumbnail, category image, brand logo, blog post cover).

A validator that exists but is never called protects nothing, so each endpoint is
driven with real multipart requests and must reject hostile / broken / oversized
input with a 400 on the right field — leaving no row changed and no file written.

Note on what each case proves: DRF's own ImageField (which sits in front of our
validator) already rejects NON-image bytes, so those cases show the endpoint
refuses them. The cases that only our validator can catch — a real GIF, a
truncated JPEG, an over-large pixel count, a file over the size limit — are the
ones that prove the wiring.
"""

import functools
import io
import os
import struct
import zlib

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image, ImageFile

from accounts.models import Profile
from blog.models import Post
from core import validators
from shop.models import Brand, Category, Product

pytestmark = pytest.mark.django_db

AVATAR_URL = "/api/dashboard/profile/upload-avatar/"


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


# ─── payload builders ────────────────────────────────────────────────────────
def _encode(fmt, size=(120, 90), **kw):
    buf = io.BytesIO()
    Image.new("RGB", size, "red").save(buf, fmt, **kw)
    return buf.getvalue()


@functools.lru_cache(maxsize=None)
def _noise(fmt, side):
    """Incompressible image: ~3 bytes per pixel as PNG, so `side` sets the size."""
    buf = io.BytesIO()
    Image.frombytes("RGB", (side, side), os.urandom(side * side * 3)).save(buf, fmt)
    return buf.getvalue()


def _png_declaring(width, height):
    def chunk(kind, body):
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\x00"))
        + chunk(b"IEND", b"")
    )


def _file(data, name="photo.jpg", content_type="image/jpeg"):
    return SimpleUploadedFile(name, data, content_type=content_type)


def _stored(root):
    return [
        p
        for p in root.rglob("*")
        if p.is_file() and "CACHE" not in p.relative_to(root).parts
    ]


# ─── the endpoints ───────────────────────────────────────────────────────────
class Endpoint:
    def __init__(self, id, url, field, limit_mb, ok_status, payload, client, rows):
        self.id, self.url, self.field = id, url, field
        self.limit_mb, self.ok_status = limit_mb, ok_status
        self.payload, self.client, self.rows = payload, client, rows
        self.serializer_module = "dashboard.serializers.validate_uploaded_image"

    def send(self, request, file):
        client = request.getfixturevalue(self.client)
        data = {**self.payload(request), self.field: file}
        return client.post(self.url, data, format="multipart")


ENDPOINTS = [
    Endpoint(
        "avatar",
        AVATAR_URL,
        "image",
        validators.AVATAR_MAX_MB,
        200,
        lambda r: {},
        "customer_client",
        lambda: Profile.objects.exclude(image="profiles/default.webp").count(),
    ),
    Endpoint(
        "admin-product-thumbnail",
        "/api/dashboard/admin/products/",
        "thumbnail",
        validators.PRODUCT_IMAGE_MAX_MB,
        201,
        lambda r: {
            "name": "Probe",
            "category": r.getfixturevalue("make_category")().id,
            "price": 100000,
        },
        "admin_client",
        lambda: Product.objects.count(),
    ),
    Endpoint(
        "admin-category-image",
        "/api/dashboard/admin/categories/",
        "image",
        validators.CATEGORY_IMAGE_MAX_MB,
        201,
        lambda r: {"name": "Probe category"},
        "admin_client",
        lambda: Category.objects.count(),
    ),
    Endpoint(
        "admin-brand-logo",
        "/api/dashboard/admin/brands/",
        "logo",
        validators.BRAND_LOGO_MAX_MB,
        201,
        lambda r: {"name": "Probe brand"},
        "admin_client",
        lambda: Brand.objects.count(),
    ),
    Endpoint(
        "admin-blog-cover",
        "/api/dashboard/admin/blog/posts/",
        "cover_image",
        validators.BLOG_COVER_MAX_MB,
        201,
        lambda r: {"title": "Probe post", "content": "body"},
        "admin_client",
        lambda: Post.objects.count(),
    ),
]
IDS = [e.id for e in ENDPOINTS]


@pytest.fixture(params=ENDPOINTS, ids=IDS)
def endpoint(request):
    return request.param


def _baseline(endpoint):
    return endpoint.rows()


def _error_text(response, field):
    assert field in response.data, response.data
    return " ".join(str(e) for e in response.data[field])


# ─── a valid image still works (positive control) ────────────────────────────
def test_valid_image_is_accepted_and_stored(request, endpoint, media_root):
    response = endpoint.send(request, _file(_encode("JPEG")))
    assert response.status_code == endpoint.ok_status, response.data
    stored = _stored(media_root)
    assert len(stored) == 1
    with Image.open(stored[0]) as img:
        assert img.format == "WEBP"  # converted on save (Task 20.1.1.2)


# ─── hostile / broken content is rejected ────────────────────────────────────
HOSTILE = {
    "html-claiming-jpeg": (
        b"<html><script>alert(document.cookie)</script></html>",
        "image/jpeg",
    ),
    "php-claiming-png": (b"<?php system($_GET['c']); ?>", "image/png"),
    "svg-with-script": (
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        "image/svg+xml",
    ),
    "random-bytes-claiming-webp": (os.urandom(2048), "image/webp"),
}


@pytest.mark.parametrize("case", HOSTILE)
def test_non_image_content_is_rejected_whatever_the_content_type_says(
    request, endpoint, case, media_root
):
    data, claimed = HOSTILE[case]
    before = _baseline(endpoint)
    response = endpoint.send(request, _file(data, "evil.jpg", claimed))
    assert response.status_code == 400
    assert endpoint.field in response.data
    assert _baseline(endpoint) == before
    assert _stored(media_root) == []


def test_valid_gif_with_a_spoofed_jpeg_content_type_is_rejected(
    request, endpoint, media_root
):
    # Only the shared validator catches this: DRF's ImageField accepts any
    # format Pillow can read.
    before = _baseline(endpoint)
    response = endpoint.send(request, _file(_encode("GIF"), "x.jpg", "image/jpeg"))
    assert response.status_code == 400
    assert "Unsupported image format: GIF" in _error_text(response, endpoint.field)
    assert _baseline(endpoint) == before
    assert _stored(media_root) == []


@pytest.mark.parametrize(
    "tolerant", [False, True], ids=["strict", "weasyprint-tolerant"]
)
def test_truncated_jpeg_with_a_valid_header_is_rejected(
    request, endpoint, media_root, monkeypatch, tolerant
):
    # weasyprint sets Pillow's global LOAD_TRUNCATED_IMAGES=True once imported (PDF
    # invoices); the rejection must not depend on that.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", tolerant)
    # DRF's ImageField (Pillow verify()) lets this through — verify() is a
    # no-op for JPEG. Before the shared validator the avatar endpoint answered
    # 200 and stored the broken file.
    full = _noise("JPEG", 300)
    before = _baseline(endpoint)
    response = endpoint.send(request, _file(full[: int(len(full) * 0.6)]))
    assert response.status_code == 400
    assert "not an image or is corrupted" in _error_text(response, endpoint.field)
    assert _baseline(endpoint) == before
    assert _stored(media_root) == []


def test_tiny_file_declaring_an_absurd_pixel_count_is_rejected(
    request, endpoint, media_root
):
    before = _baseline(endpoint)
    response = endpoint.send(
        request, _file(_png_declaring(7000, 7000), "bomb.png", "image/png")
    )
    assert response.status_code == 400
    assert "megapixels" in _error_text(response, endpoint.field)
    assert _baseline(endpoint) == before
    assert _stored(media_root) == []


def test_oversized_image_is_rejected_at_this_endpoints_limit(
    request, endpoint, media_root
):
    # A genuinely valid image, just larger than THIS endpoint's limit.
    side = {2: 900, 5: 1450, 10: 2000}[endpoint.limit_mb]
    data = _noise("PNG", side)
    assert len(data) > endpoint.limit_mb * 1024 * 1024
    before = _baseline(endpoint)
    response = endpoint.send(request, _file(data, "big.png", "image/png"))
    assert response.status_code == 400
    assert f"under {endpoint.limit_mb} MB" in _error_text(response, endpoint.field)
    assert _baseline(endpoint) == before
    assert _stored(media_root) == []


# ─── wiring + deliberate per-context limits ──────────────────────────────────
def test_each_endpoint_calls_the_shared_validator_with_its_own_limit(
    request, endpoint, monkeypatch
):
    calls = []
    real = validators.validate_uploaded_image

    def spy(value, max_mb=validators.MAX_IMAGE_SIZE_MB):
        calls.append(max_mb)
        return real(value, max_mb)

    monkeypatch.setattr(endpoint.serializer_module, spy)
    response = endpoint.send(request, _file(_encode("JPEG")))
    assert response.status_code == endpoint.ok_status, response.data
    assert calls == [endpoint.limit_mb]


def test_limits_differ_by_context_on_purpose(request, media_root):
    # The same 3 MB image: fine for a category tile (5 MB), too big for a logo (2 MB).
    data = _noise("PNG", 1000)
    assert 2 * 1024 * 1024 < len(data) < 5 * 1024 * 1024
    by_id = {e.id: e for e in ENDPOINTS}
    ok = by_id["admin-category-image"].send(request, _file(data, "a.png", "image/png"))
    too_big = by_id["admin-brand-logo"].send(request, _file(data, "a.png", "image/png"))
    assert ok.status_code == 201
    assert too_big.status_code == 400

    # And a 6 MB photo: fine for a merchant product (10 MB), too big for an avatar (5 MB).
    photo = _noise("PNG", 1450)
    assert 5 * 1024 * 1024 < len(photo) < 10 * 1024 * 1024
    assert (
        by_id["admin-product-thumbnail"]
        .send(request, _file(photo, "p.png", "image/png"))
        .status_code
        == 201
    )
    assert (
        by_id["avatar"].send(request, _file(photo, "p.png", "image/png")).status_code
        == 400
    )


# ─── the avatar file is intact after validation (seek(0) end to end) ─────────
def test_avatar_file_on_disk_is_complete_after_validation(
    customer_client, customer, media_root
):
    # A WebP upload is stored byte-for-byte (already WebP, so no conversion): the
    # strongest check that validating the stream did not consume or alter it.
    data = _encode("WEBP", size=(321, 123), quality=80)
    response = customer_client.post(
        AVATAR_URL, {"image": _file(data, "me.webp", "image/webp")}, format="multipart"
    )
    assert response.status_code == 200, response.data
    profile = Profile.objects.get(user=customer)
    with open(profile.image.path, "rb") as f:
        assert f.read() == data


def test_avatar_jpeg_is_stored_complete_not_truncated(
    customer_client, customer, media_root
):
    response = customer_client.post(
        AVATAR_URL,
        {"image": _file(_encode("JPEG", size=(321, 123)))},
        format="multipart",
    )
    assert response.status_code == 200, response.data
    profile = Profile.objects.get(user=customer)
    with Image.open(profile.image.path) as img:
        img.load()  # a full decode — raises if the stored file is damaged
        assert img.size == (321, 123)


def test_rejected_avatar_leaves_the_existing_avatar_untouched(
    customer_client, customer, media_root
):
    ok = customer_client.post(
        AVATAR_URL,
        {"image": _file(_encode("PNG"), "a.png", "image/png")},
        format="multipart",
    )
    assert ok.status_code == 200
    profile = Profile.objects.get(user=customer)
    before_name = profile.image.name
    full = _noise("JPEG", 300)
    bad = customer_client.post(
        AVATAR_URL, {"image": _file(full[:1000])}, format="multipart"
    )
    assert bad.status_code == 400
    profile.refresh_from_db()
    assert profile.image.name == before_name
