"""
Save-time WebP conversion of stored ORIGINAL uploads (core.images.WebPConversionMixin)
on all 7 image-bearing models: Category.image, Brand.logo, Product.thumbnail,
ProductImage.image, ReviewImage.image, Profile.image, Post.cover_image.

Every format check opens the SAVED file with Pillow — the filename is never
trusted as proof of the format.
"""

import io
from unittest import mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory
from django.views.static import serve
from PIL import Image

from accounts.models import Profile
from blog.models import Post
from core import images as core_images
from shop.models import ProductImage, ReviewImage
from shop.tests.factories import (
    BrandFactory,
    CategoryFactory,
    ProductFactory,
    ReviewFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


# ─── helpers ─────────────────────────────────────────────────────────────────
def _bytes(size=(64, 48), fmt="PNG", mode="RGB", color="red", **save_kw):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt, **save_kw)
    return buf.getvalue()


def upload(name="photo.png", **kw):
    fmt = (
        kw.pop("fmt", None)
        or {"jpg": "JPEG", "png": "PNG", "webp": "WEBP"}[name.rsplit(".", 1)[1]]
    )
    return SimpleUploadedFile(name, _bytes(fmt=fmt, **kw), content_type="image/x")


def _make_profile(up):
    profile = Profile.objects.get(user=UserFactory())
    profile.image = up
    profile.save()
    return profile


# (id, factory(upload) -> instance, image field name)
MODELS = [
    pytest.param(lambda up: CategoryFactory(image=up), "image", id="Category.image"),
    pytest.param(lambda up: BrandFactory(logo=up), "logo", id="Brand.logo"),
    pytest.param(lambda up: ProductFactory(thumbnail=up), "thumbnail", id="Product"),
    pytest.param(
        lambda up: ProductImage.objects.create(product=ProductFactory(), image=up),
        "image",
        id="ProductImage.image",
    ),
    pytest.param(
        lambda up: ReviewImage.objects.create(review=ReviewFactory(), image=up),
        "image",
        id="ReviewImage.image",
    ),
    pytest.param(_make_profile, "image", id="Profile.image"),
    pytest.param(
        lambda up: Post.objects.create(
            title="Post", content="body", cover_image=up, status="published"
        ),
        "cover_image",
        id="Post.cover_image",
    ),
]


def saved(instance, field):
    """(name, Pillow image) of what is actually stored on disk for the field."""
    file = getattr(instance, field)
    return file.name, Image.open(file.path)


# ─── 1. uploads are stored as genuine WebP ───────────────────────────────────
@pytest.mark.parametrize("make, field", MODELS)
@pytest.mark.parametrize("filename", ["photo.jpg", "photo.png"])
def test_upload_is_stored_as_real_webp(make, field, filename):
    instance = make(upload(filename))
    name, img = saved(instance, field)
    assert img.format == "WEBP"  # real format, not just the extension
    assert name.endswith(".webp")
    assert "photo" in name  # original stem kept


# ─── 2. transparency survives ────────────────────────────────────────────────
def _half_transparent_png():
    img = Image.new("RGBA", (40, 40), (255, 0, 0, 255))
    img.paste((0, 0, 0, 0), (0, 0, 20, 40))  # left half fully transparent
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return SimpleUploadedFile("logo.png", buf.getvalue(), content_type="image/png")


@pytest.mark.parametrize("make, field", MODELS)
def test_png_alpha_is_preserved(make, field):
    instance = make(_half_transparent_png())
    _name, img = saved(instance, field)
    assert img.format == "WEBP"
    assert img.mode == "RGBA"
    assert img.getpixel((2, 20))[3] == 0  # still transparent where it was
    assert img.getpixel((38, 20))[3] == 255  # still opaque where it was


def test_palette_png_with_transparency_keeps_alpha():
    img = Image.new("P", (20, 20), 0)
    img.putpalette([255, 0, 0, 0, 255, 0] + [0] * 250)
    buf = io.BytesIO()
    img.save(buf, format="PNG", transparency=0)  # palette index 0 = transparent
    product = ProductFactory(thumbnail=SimpleUploadedFile("p.png", buf.getvalue()))
    _name, out = saved(product, "thumbnail")
    assert out.format == "WEBP" and out.mode == "RGBA"
    assert out.getpixel((5, 5))[3] == 0


def test_opaque_upload_does_not_gain_an_alpha_channel():
    product = ProductFactory(thumbnail=upload("o.jpg"))
    assert saved(product, "thumbnail")[1].mode == "RGB"


# ─── 3. re-saving an unchanged image does NOT re-encode ──────────────────────
@pytest.mark.parametrize("make, field", MODELS)
def test_plain_resave_does_not_reconvert(make, field):
    instance = make(upload("photo.jpg"))
    stored_path = getattr(instance, field).path
    with open(stored_path, "rb") as f:
        before = f.read()

    # Positive control first, so the "not called" assertions below cannot pass
    # vacuously: a NEW upload must invoke the converter exactly once.
    with mock.patch.object(
        core_images, "convert_to_webp", wraps=core_images.convert_to_webp
    ) as spy:
        setattr(instance, field, upload("other.jpg"))
        instance.save()
        assert spy.call_count == 1

    instance = type(instance).objects.get(pk=instance.pk)  # fresh, like a new request
    stored_path = getattr(instance, field).path
    with open(stored_path, "rb") as f:
        before = f.read()
    with mock.patch.object(core_images, "convert_to_webp") as spy:
        instance.save()  # nothing changed
        instance.save()  # ...and again
        assert not spy.called
    with open(stored_path, "rb") as f:
        assert f.read() == before  # byte-identical: no generation loss


def test_resave_of_unrelated_field_and_update_fields_do_not_reconvert():
    product = ProductFactory(thumbnail=upload("photo.png"))
    with mock.patch.object(core_images, "convert_to_webp") as spy:
        product.name = "Renamed"
        product.save()
        product.save(update_fields=["name"])
        assert not spy.called


# ─── 4. a NEW upload replacing an existing WebP is converted ─────────────────
@pytest.mark.parametrize("make, field", MODELS)
def test_new_upload_replaces_existing_converted_webp(make, field):
    instance = make(upload("first.png", color="red"))
    first_name = getattr(instance, field).name
    assert first_name.endswith(".webp")  # existing value is a .webp-named file

    setattr(instance, field, upload("second.jpg", color="blue"))
    instance.save()

    name, img = saved(instance, field)
    assert name != first_name and "second" in name and name.endswith(".webp")
    assert img.format == "WEBP"
    r, g, b = img.convert("RGB").getpixel((5, 5))
    assert b > 200 and r < 60  # the NEW (blue) image, not the old (red) one


def test_genuine_webp_upload_is_stored_untouched():
    up = upload("fresh.webp")
    original_bytes = up.read()
    up.seek(0)
    with mock.patch.object(core_images, "convert_to_webp") as spy:
        product = ProductFactory(thumbnail=up)
        assert not spy.called  # already WebP: no second lossy pass
    with open(product.thumbnail.path, "rb") as f:
        assert f.read() == original_bytes


def test_png_disguised_with_webp_extension_is_still_converted():
    # A filename-suffix guard (`name.endswith(".webp")`) would skip this one and
    # store PNG bytes under a .webp name — wrong MIME/format for every consumer.
    disguised = SimpleUploadedFile("sneaky.webp", _bytes(fmt="PNG"))
    product = ProductFactory(thumbnail=disguised)
    _name, img = saved(product, "thumbnail")
    assert img.format == "WEBP"


# ─── extras: edge cases the converter handles deliberately ───────────────────
def test_exif_orientation_is_baked_into_the_pixels():
    img = Image.new("RGB", (200, 100), "green")
    exif = img.getexif()
    exif[0x0112] = 6  # "rotate 90° to display" — how a portrait phone photo is stored
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    product = ProductFactory(thumbnail=SimpleUploadedFile("phone.jpg", buf.getvalue()))
    assert saved(product, "thumbnail")[1].size == (100, 200)


def test_animated_gif_is_left_alone():
    frames = [Image.new("RGB", (20, 20), c) for c in ("red", "blue")]
    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:])
    product = ProductFactory(thumbnail=SimpleUploadedFile("anim.gif", buf.getvalue()))
    name, img = saved(product, "thumbnail")
    assert name.endswith(".gif") and img.format == "GIF" and img.is_animated


def test_undecodable_file_is_stored_as_uploaded_without_error():
    product = ProductFactory(thumbnail=SimpleUploadedFile("bad.png", b"not an image"))
    assert product.thumbnail.name.endswith("bad.png")


def test_converter_failure_falls_back_to_the_original_upload(caplog):
    with mock.patch.object(core_images, "convert_to_webp", side_effect=OSError("boom")):
        product = ProductFactory(thumbnail=upload("photo.jpg"))
    assert saved(product, "thumbnail")[1].format == "JPEG"
    assert "WebP conversion failed" in caplog.text


def test_thumbnail_variants_still_generate_from_a_converted_source():
    product = ProductFactory(thumbnail=upload("big.jpg", size=(900, 700)))
    variant = Image.open(product.thumbnail_medium.path)
    assert variant.format == "WEBP" and variant.size == (400, 400)


# ─── served MIME type ────────────────────────────────────────────────────────
def test_converted_file_is_served_as_image_webp(media_root):
    product = ProductFactory(thumbnail=upload("photo.jpg"))
    response = serve(
        RequestFactory().get("/media/x"),
        path=product.thumbnail.name,
        document_root=str(media_root),
    )
    assert response["Content-Type"] == "image/webp"
