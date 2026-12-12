"""Photo uploads on reviews: verified purchasers only, max 5, real images only."""

import io
import os

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image, ImageFile
from rest_framework import status
from rest_framework.test import APIRequestFactory

from core.validators import validate_uploaded_image
from shop.models import Review, ReviewImage
from shop.serializers import ReviewSerializer
from shop.tests.factories import ProductFactory, ReviewFactory
from shop.tests.test_review_moderation import _order_for

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    """Keep uploaded files out of the real MEDIA_ROOT."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


def _image_file(name="photo.png", fmt="PNG", content_type=None, size=(64, 64)):
    """A genuine image with random pixels (so it's not trivially tiny)."""
    img = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return SimpleUploadedFile(
        name, buf.getvalue(), content_type=content_type or f"image/{fmt.lower()}"
    )


def _stored_files(root):
    # Uploaded originals only — imagekit's generated thumbnails live under CACHE/.
    return [
        p
        for p in root.rglob("*")
        if p.is_file() and "CACHE" not in p.relative_to(root).parts
    ]


def _post(client, product, images=None, **extra):
    data = {"rating": 5, "headline": "Gorgeous", "comment": "Great shade.", **extra}
    if images is not None:
        data["images"] = images
    return client.post(
        reverse("product-review-create", kwargs={"slug": product.slug}),
        data,
        format="multipart",
    )


@pytest.fixture
def verified_product(user):
    product = ProductFactory()
    _order_for(user, product)
    return product


class TestVerifiedPurchaserUploads:
    @pytest.mark.parametrize("count", [1, 3, 5])
    def test_images_are_created_and_linked(
        self, auth_client, user, verified_product, count, media_root
    ):
        res = _post(
            auth_client,
            verified_product,
            [_image_file(f"p{i}.png") for i in range(count)],
        )

        assert res.status_code == status.HTTP_201_CREATED
        review = Review.objects.get(product=verified_product, user=user)
        assert review.is_verified_purchase is True
        assert review.images.count() == count
        assert ReviewImage.objects.filter(review=review).count() == count
        assert len(_stored_files(media_root)) == count
        # The create response echoes the photos back with absolute URLs.
        assert len(res.data["images"]) == count
        assert all(i["image"].startswith("http") for i in res.data["images"])

    def test_jpeg_and_webp_are_accepted(self, auth_client, verified_product):
        files = [
            _image_file("a.jpg", "JPEG"),
            _image_file("b.webp", "WEBP"),
        ]
        res = _post(auth_client, verified_product, files)
        assert res.status_code == status.HTTP_201_CREATED
        assert ReviewImage.objects.count() == 2

    def test_review_without_images_still_works(self, auth_client, verified_product):
        res = _post(auth_client, verified_product)
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data["images"] == []
        assert ReviewImage.objects.count() == 0


class TestNonVerifiedPurchaserCannotUpload:
    def test_rejected_with_specific_message_and_nothing_is_saved(
        self, auth_client, media_root
    ):
        product = ProductFactory()  # user has no delivered order for it

        res = _post(auth_client, product, [_image_file(), _image_file("b.png")])

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "Only verified purchasers" in str(res.data["images"])
        # Nothing written at all — not partially successful.
        assert Review.objects.count() == 0
        assert ReviewImage.objects.count() == 0
        assert _stored_files(media_root) == []

    def test_text_only_review_from_non_verified_user_still_works(
        self, auth_client, user
    ):
        product = ProductFactory()

        res = _post(auth_client, product)

        assert res.status_code == status.HTTP_201_CREATED
        assert Review.objects.get(product=product, user=user).is_approved is False


class TestImageValidation:
    def test_more_than_five_images_is_rejected(
        self, auth_client, verified_product, media_root
    ):
        res = _post(
            auth_client, verified_product, [_image_file(f"p{i}.png") for i in range(6)]
        )

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "images" in res.data
        assert Review.objects.count() == 0
        assert _stored_files(media_root) == []

    def test_text_file_with_image_extension_and_content_type_is_rejected(
        self, auth_client, verified_product
    ):
        fake = SimpleUploadedFile(
            "totally-a-photo.jpg",
            b"just some text, not pixels",
            content_type="image/jpeg",
        )

        res = _post(auth_client, verified_product, [fake])

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "images" in res.data
        assert Review.objects.count() == 0

    def test_pdf_disguised_as_png_is_rejected(self, auth_client, verified_product):
        fake = SimpleUploadedFile(
            "scan.png", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n", content_type="image/png"
        )

        res = _post(auth_client, verified_product, [fake])

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert Review.objects.count() == 0

    def test_real_image_in_disallowed_format_is_rejected(
        self, auth_client, verified_product
    ):
        gif = _image_file("anim.gif", "GIF")

        res = _post(auth_client, verified_product, [gif])

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "Only JPEG, PNG and WebP" in str(res.data["images"])
        assert Review.objects.count() == 0

    def test_one_bad_file_rejects_the_whole_submission(
        self, auth_client, verified_product, media_root
    ):
        good = _image_file("ok.png")
        bad = SimpleUploadedFile("bad.png", b"nope", content_type="image/png")

        res = _post(auth_client, verified_product, [good, bad])

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert Review.objects.count() == 0
        assert _stored_files(media_root) == []

    def test_oversized_image_is_rejected(
        self, auth_client, verified_product, monkeypatch
    ):
        monkeypatch.setattr("shop.serializers.REVIEW_PHOTO_MAX_MB", 100 / (1024 * 1024))

        res = _post(auth_client, verified_product, [_image_file()])

        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "under" in str(res.data["images"])
        assert Review.objects.count() == 0


class TestSharedValidatorOnReviewPhotos:
    @pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
    def test_accepts_allowed_formats(self, fmt):
        validate_uploaded_image(_image_file(f"x.{fmt.lower()}", fmt))

    def test_rejects_garbage_regardless_of_name_and_content_type(self):
        fake = SimpleUploadedFile("x.png", b"\x00\x01\x02", content_type="image/png")
        with pytest.raises(DjangoValidationError) as exc:
            validate_uploaded_image(fake)
        assert exc.value.code == "invalid_image"

    def test_rewinds_file_after_checking(self):
        f = _image_file()
        validate_uploaded_image(f)
        assert f.tell() == 0


class TestReviewSerializerOutput:
    def _context(self):
        request = APIRequestFactory().get("/")
        return {"request": request}

    def test_includes_nested_image_urls(self):
        review = ReviewFactory(is_approved=True)
        a = ReviewImage.objects.create(review=review, image=_image_file("a.png"))
        b = ReviewImage.objects.create(review=review, image=_image_file("b.png"))

        data = ReviewSerializer(review, context=self._context()).data

        assert [i["id"] for i in data["images"]] == [a.id, b.id]
        assert all(
            i["image"].startswith("http://testserver/media/reviews/images/")
            for i in data["images"]
        )

    def test_empty_list_when_review_has_no_images(self):
        review = ReviewFactory(is_approved=True)

        data = ReviewSerializer(review, context=self._context()).data

        assert data["images"] == []

    def test_product_detail_exposes_images_for_approved_reviews_only(self, api_client):
        product = ProductFactory()
        approved = ReviewFactory(product=product, is_approved=True)
        pending = ReviewFactory(product=product, is_approved=False)
        ReviewImage.objects.create(review=approved, image=_image_file("a.png"))
        ReviewImage.objects.create(review=pending, image=_image_file("p.png"))

        res = api_client.get(reverse("product-detail", kwargs={"slug": product.slug}))

        assert res.status_code == status.HTTP_200_OK
        assert [r["id"] for r in res.data["reviews"]] == [approved.id]
        assert len(res.data["reviews"][0]["images"]) == 1


class TestReviewPhotoContentValidation:
    """
    The review endpoint takes a LIST of photos, so the shared content-based
    validator runs once per item. DRF's child ImageField only proves Pillow can
    open each file; the cases below are the ones only the shared validator
    catches (formats, truncation, pixel count, size) — real requests, real limits.
    """

    @pytest.fixture(autouse=True)
    def tolerant_pillow(self, monkeypatch):
        # The harsher state: weasyprint (imported once a worker renders a PDF)
        # turns Pillow's tolerance for truncated files ON process-wide.
        monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)

    @staticmethod
    def _gif():
        buf = io.BytesIO()
        Image.new("RGB", (16, 16), "red").save(buf, "GIF")
        return SimpleUploadedFile("x.jpg", buf.getvalue(), content_type="image/jpeg")

    @staticmethod
    def _truncated_jpeg():
        buf = io.BytesIO()
        img = Image.frombytes("RGB", (300, 300), os.urandom(300 * 300 * 3))
        img.save(buf, "JPEG")
        data = buf.getvalue()
        return SimpleUploadedFile(
            "cut.jpg", data[: int(len(data) * 0.6)], content_type="image/jpeg"
        )

    @staticmethod
    def _pixel_bomb():
        import struct
        import zlib

        def chunk(kind, body):
            crc = zlib.crc32(kind + body) & 0xFFFFFFFF
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

        header = struct.pack(">IIBBBBB", 7000, 7000, 8, 0, 0, 0, 0)
        data = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"\x00\x00"))
            + chunk(b"IEND", b"")
        )
        return SimpleUploadedFile("bomb.png", data, content_type="image/png")

    @pytest.mark.parametrize(
        "make_bad, expected",
        [
            ("_gif", "Unsupported image format: GIF"),
            ("_truncated_jpeg", "not an image or is corrupted"),
            ("_pixel_bomb", "megapixels"),
        ],
    )
    def test_bad_photo_is_rejected_and_nothing_is_saved(
        self, auth_client, verified_product, media_root, make_bad, expected
    ):
        res = _post(auth_client, verified_product, [getattr(self, make_bad)()])
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert expected in str(res.data["images"])
        assert Review.objects.count() == 0
        assert ReviewImage.objects.count() == 0
        assert _stored_files(media_root) == []

    def test_one_bad_photo_in_the_list_rejects_the_whole_review(
        self, auth_client, verified_product, media_root
    ):
        files = [_image_file("ok1.png"), self._gif(), _image_file("ok2.png")]
        res = _post(auth_client, verified_product, files)
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert Review.objects.count() == 0
        assert _stored_files(media_root) == []

    def test_photo_over_the_real_5_mb_limit_is_rejected(
        self, auth_client, verified_product, media_root
    ):
        big = _image_file("big.png", size=(1450, 1450))  # ~6.3 MB of noise
        assert big.size > 5 * 1024 * 1024
        res = _post(auth_client, verified_product, [big])
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert "under 5 MB" in str(res.data["images"])
        assert Review.objects.count() == 0
        assert _stored_files(media_root) == []

    def test_every_photo_goes_through_the_shared_validator(
        self, auth_client, verified_product, monkeypatch
    ):
        from core import validators

        calls = []
        real = validators.validate_uploaded_image

        def spy(value, max_mb=validators.MAX_IMAGE_SIZE_MB):
            calls.append(max_mb)
            return real(value, max_mb)

        monkeypatch.setattr("shop.serializers.validate_uploaded_image", spy)
        res = _post(
            auth_client, verified_product, [_image_file(f"{i}.png") for i in range(3)]
        )
        assert res.status_code == status.HTTP_201_CREATED
        assert calls == [validators.REVIEW_PHOTO_MAX_MB] * 3

    def test_stored_review_photo_is_complete(
        self, auth_client, verified_product, media_root
    ):
        res = _post(
            auth_client, verified_product, [_image_file("p.png", size=(80, 60))]
        )
        assert res.status_code == status.HTTP_201_CREATED
        (stored,) = _stored_files(media_root)
        with Image.open(stored) as img:
            img.load()  # raises if validation had consumed/truncated the stream
            assert img.size == (80, 60)
