"""
django-imagekit thumbnail variants (ImageSpecField) — model + serializer tests.

What these pin down:
  * every spec produces a correctly SIZED, correctly FORMATTED (WEBP) file when
    it is first accessed, and nothing is generated before that (lazy default);
  * list/grid-context serializers return the MEDIUM variant URL — never the
    original full-size upload — and every other audited serializer returns the
    variant that matches how the frontend renders it;
  * a broken/missing source degrades to the original URL instead of a 500.
"""

import io
import os

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIRequestFactory

from accounts.models import Profile
from blog.models import Post
from shop.models import ReviewImage
from shop.serializers import (
    BrandSerializer,
    CategorySerializer,
    ProductDetailSerializer,
    ProductImageSerializer,
    ProductListSerializer,
    ProductSuggestSerializer,
    ReviewImageSerializer,
)
from shop.tests.factories import (
    BrandFactory,
    CategoryFactory,
    ProductFactory,
    ReviewFactory,
    UserFactory,
)

pytestmark = pytest.mark.django_db

SOURCE_SIZE = (2000, 1500)  # landscape, so Fill (crop) and Fit (keep ratio) differ


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    """Keep uploads AND the generated CACHE/images tree out of the real MEDIA_ROOT."""
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


def _upload(name="photo.jpg", size=SOURCE_SIZE, fmt="JPEG", mode="RGB", color="red"):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format=fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=f"image/{fmt.lower()}")


def _open(variant_file):
    """Open the generated variant from disk and return (format, (w, h), mode)."""
    with Image.open(variant_file.path) as img:
        return img.format, img.size, img.mode


def _request():
    return APIRequestFactory().get("/")


# ─── Model tests: size + format per ImageSpecField ───────────────────────────
def _product(**kw):
    return ProductFactory(thumbnail=_upload("t.jpg"), **kw)


def _product_image():
    from shop.models import ProductImage

    return ProductImage.objects.create(product=ProductFactory(), image=_upload("g.jpg"))


def _category():
    return CategoryFactory(image=_upload("c.jpg"))


def _brand_logo():
    return BrandFactory(logo=_upload("l.png", size=(600, 300), fmt="PNG"))


def _profile():
    user = UserFactory()
    profile = Profile.objects.get(user=user)
    profile.image = _upload("a.jpg")
    profile.save()
    return profile


def _post():
    return Post.objects.create(
        title="Cover", content="x", cover_image=_upload("p.jpg"), status="published"
    )


def _review_image():
    return ReviewImage.objects.create(review=ReviewFactory(), image=_upload("r.jpg"))


# (factory, spec attribute, expected output size) — SOURCE_SIZE is 2000x1500
# unless the factory says otherwise. "Fill" specs crop to the exact box; "Fit"
# specs keep the aspect ratio inside a bounding box.
VARIANT_CASES = [
    pytest.param(_product, "thumbnail_small", (200, 200), id="Product.thumbnail_small"),
    pytest.param(
        _product, "thumbnail_medium", (400, 400), id="Product.thumbnail_medium"
    ),
    pytest.param(
        _product, "thumbnail_large", (1200, 900), id="Product.thumbnail_large(fit)"
    ),
    pytest.param(
        _product_image, "image_small", (200, 200), id="ProductImage.image_small"
    ),
    pytest.param(
        _product_image, "image_medium", (400, 400), id="ProductImage.image_medium"
    ),
    pytest.param(
        _product_image, "image_large", (1200, 900), id="ProductImage.image_large(fit)"
    ),
    pytest.param(_category, "image_thumbnail", (400, 400), id="Category.image"),
    pytest.param(_brand_logo, "logo_thumbnail", (300, 150), id="Brand.logo(fit)"),
    pytest.param(_profile, "image_avatar", (150, 150), id="Profile.image"),
    pytest.param(
        _post, "cover_image_thumbnail", (600, 400), id="Post.cover_image_thumbnail"
    ),
    pytest.param(
        _post, "cover_image_hero", (1200, 900), id="Post.cover_image_hero(fit)"
    ),
    pytest.param(_review_image, "image_thumbnail", (300, 300), id="ReviewImage.image"),
]


@pytest.mark.parametrize("make, spec, expected_size", VARIANT_CASES)
def test_variant_is_correctly_sized_webp(make, spec, expected_size):
    instance = make()
    fmt, size, _mode = _open(getattr(instance, spec))
    assert fmt == "WEBP"
    assert size == expected_size


def test_brand_logo_variant_keeps_transparency():
    brand = BrandFactory(
        logo=_upload(
            "alpha.png", size=(600, 300), fmt="PNG", mode="RGBA", color=(0, 0, 0, 0)
        )
    )
    fmt, size, mode = _open(brand.logo_thumbnail)
    assert (fmt, size) == ("WEBP", (300, 150))
    assert mode == "RGBA"


@pytest.mark.parametrize(
    "spec", ["thumbnail_small", "thumbnail_medium", "thumbnail_large"]
)
def test_small_originals_are_never_upscaled(spec):
    product = ProductFactory(thumbnail=_upload("tiny.jpg", size=(120, 90)))
    _fmt, size, _mode = _open(getattr(product, spec))
    assert size[0] <= 120 and size[1] <= 120


def test_variants_are_generated_lazily_and_then_reused(media_root):
    product = _product()
    cache_dir = media_root / "CACHE"
    assert not cache_dir.exists()  # nothing generated at upload time

    first_path = product.thumbnail_medium.path  # first access generates it
    assert (media_root / "CACHE").exists()
    mtime = os.stat(first_path).st_mtime_ns

    # Second access (fresh instance, as on the next request) serves the cache.
    again = type(product).objects.get(pk=product.pk)
    assert again.thumbnail_medium.path == first_path
    assert os.stat(first_path).st_mtime_ns == mtime


def test_variant_is_much_smaller_than_the_original():
    big = ProductFactory(
        thumbnail=SimpleUploadedFile(
            "noise.jpg",
            _noisy_jpeg((2400, 2400)),
            content_type="image/jpeg",
        )
    )
    original_bytes = big.thumbnail.size
    variant_bytes = len(big.thumbnail_small.read())
    assert variant_bytes < original_bytes / 10


def _noisy_jpeg(size):
    img = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


# ─── Serializer tests: right variant per use context ─────────────────────────
def _abs(path):
    return _request().build_absolute_uri(path)


def test_list_serializer_returns_medium_variant_not_original():
    product = _product()
    data = ProductListSerializer(product, context={"request": _request()}).data
    url = data["thumbnail_url"]
    assert url == _abs(product.thumbnail_medium.url)
    assert "/CACHE/images/" in url and url.endswith(".webp")
    assert url != _abs(product.thumbnail.url)
    # ...and what that URL points at really is the 400px variant.
    assert _open(product.thumbnail_medium)[1] == (400, 400)


def test_suggest_serializer_returns_small_variant():
    product = _product()
    data = ProductSuggestSerializer(product, context={"request": _request()}).data
    assert data["thumbnail_url"] == _abs(product.thumbnail_small.url)


def test_detail_serializer_returns_large_variant_and_gallery_variants():
    product = _product()
    from shop.models import ProductImage

    gallery = ProductImage.objects.create(product=product, image=_upload("g1.jpg"))
    request = _request()
    data = ProductDetailSerializer(product, context={"request": request}).data

    assert data["thumbnail_url"] == _abs(product.thumbnail_large.url)
    image = data["images"][0]
    assert image["image"] == _abs(gallery.image.url)  # original kept for zoom
    assert image["image_small"] == _abs(gallery.image_small.url)
    assert image["image_medium"] == _abs(gallery.image_medium.url)
    assert image["image_large"] == _abs(gallery.image_large.url)
    assert len({image["image"], image["image_small"], image["image_large"]}) == 3


def test_product_without_thumbnail_serializes_to_none_without_error():
    product = ProductFactory(thumbnail=None)
    ctx = {"request": _request()}
    assert ProductListSerializer(product, context=ctx).data["thumbnail_url"] is None
    assert ProductSuggestSerializer(product, context=ctx).data["thumbnail_url"] is None
    assert ProductDetailSerializer(product, context=ctx).data["thumbnail_url"] is None


def test_category_brand_and_review_image_variants_are_exposed():
    ctx = {"request": _request()}
    category = _category()
    assert CategorySerializer(category, context=ctx).data["image_thumbnail"] == _abs(
        category.image_thumbnail.url
    )
    brand = _brand_logo()
    assert BrandSerializer(brand, context=ctx).data["logo_thumbnail"] == _abs(
        brand.logo_thumbnail.url
    )
    review_image = _review_image()
    assert ReviewImageSerializer(review_image, context=ctx).data[
        "image_thumbnail"
    ] == _abs(review_image.image_thumbnail.url)
    # No image -> None, not an exception.
    assert (
        CategorySerializer(CategoryFactory(image=None), context=ctx).data[
            "image_thumbnail"
        ]
        is None
    )


def test_product_gallery_serializer_handles_missing_files():
    from shop.models import ProductImage

    gallery = ProductImage.objects.create(
        product=ProductFactory(), image=_upload("g.jpg")
    )
    gallery.image.delete(save=False)  # remove the original from disk
    data = ProductImageSerializer(gallery, context={"request": _request()}).data
    # Falls back to the (now dangling) original URL rather than raising.
    assert data["image_small"] == data["image"]


# ─── Through the real list endpoint (browse/grid context) ────────────────────
def test_product_list_endpoint_serves_medium_variants(api_client):
    products = [_product() for _ in range(3)]
    response = api_client.get(reverse("product-list"))
    assert response.status_code == 200
    by_slug = {row["slug"]: row for row in response.data["results"]}
    for product in products:
        url = by_slug[product.slug]["thumbnail_url"]
        assert "/CACHE/images/" in url, url
        assert url.endswith(".webp")
        assert product.thumbnail.name not in url
        # The served file is the genuinely downscaled one, not a CSS-shrunk original.
        assert _open(product.thumbnail_medium)[1] == (400, 400)


# ─── Safety nets in core.images.image_variant_url ────────────────────────────
def test_default_avatar_is_served_as_is_without_generation(media_root):
    profile = Profile.objects.get(user=UserFactory())
    assert profile.image.name == "profiles/default.webp"
    from core.images import image_variant_url

    url = image_variant_url(profile, "image_avatar", "image", _request())
    assert url == _abs(profile.image.url)
    assert not (media_root / "CACHE").exists()


def test_generation_failure_falls_back_to_original_url():
    product = _product()
    product.thumbnail.delete(save=False)
    product.thumbnail = "products/thumbnails/does-not-exist.jpg"  # dangling reference
    from core.images import image_variant_url

    url = image_variant_url(product, "thumbnail_medium", "thumbnail", _request())
    assert url == _abs(product.thumbnail.url)


# ─── Blog + account serializers ──────────────────────────────────────────────
def test_blog_list_uses_card_thumbnail_and_detail_uses_hero():
    from blog.serializers import PostDetailSerializer, PostListSerializer

    post = _post()
    ctx = {"request": _request()}
    assert PostListSerializer(post, context=ctx).data["cover_image_url"] == _abs(
        post.cover_image_thumbnail.url
    )
    assert PostDetailSerializer(post, context=ctx).data["cover_image_url"] == _abs(
        post.cover_image_hero.url
    )
    # A post without a cover serializes to None.
    bare = Post.objects.create(title="Bare", content="x", status="published")
    assert PostListSerializer(bare, context=ctx).data["cover_image_url"] is None


def test_shop_this_look_card_uses_medium_variant():
    from blog.models import PostProductTag
    from blog.serializers import PostProductTagSerializer

    tag = PostProductTag.objects.create(post=_post(), product=_product(), order=1)
    data = PostProductTagSerializer(tag, context={"request": _request()}).data
    assert data["product_thumbnail"] == _abs(tag.product.thumbnail_medium.url)


def test_profile_avatar_url_is_the_avatar_variant():
    from accounts.serializers import ProfileSerializer

    profile = _profile()
    data = ProfileSerializer(profile, context={"request": _request()}).data
    assert data["avatar_url"] == _abs(profile.image_avatar.url)
    assert _open(profile.image_avatar)[1] == (150, 150)


# ─── srcset support: ALL size variants are exposed together ──────────────────
def test_list_and_detail_serializers_expose_all_three_thumbnail_sizes():
    product = _product()
    ctx = {"request": _request()}
    for serializer in (ProductListSerializer, ProductDetailSerializer):
        data = serializer(product, context=ctx).data
        assert data["thumbnail_small_url"] == _abs(product.thumbnail_small.url)
        assert data["thumbnail_medium_url"] == _abs(product.thumbnail_medium.url)
        assert data["thumbnail_large_url"] == _abs(product.thumbnail_large.url)
        assert (
            len(
                {
                    data["thumbnail_small_url"],
                    data["thumbnail_medium_url"],
                    data["thumbnail_large_url"],
                }
            )
            == 3
        )
    # Their intrinsic widths are what the frontend's w-descriptors declare.
    assert _open(product.thumbnail_small)[1][0] == 200
    assert _open(product.thumbnail_medium)[1][0] == 400
    assert _open(product.thumbnail_large)[1][0] == 1200


def test_list_thumbnail_url_is_still_the_medium_variant():
    product = _product()
    data = ProductListSerializer(product, context={"request": _request()}).data
    assert data["thumbnail_url"] == data["thumbnail_medium_url"]


def test_variant_fields_are_none_without_a_thumbnail():
    product = ProductFactory(thumbnail=None)
    data = ProductListSerializer(product, context={"request": _request()}).data
    assert data["thumbnail_small_url"] is None
    assert data["thumbnail_medium_url"] is None
    assert data["thumbnail_large_url"] is None


def test_blog_exposes_both_cover_sizes_on_list_and_detail():
    from blog.serializers import PostDetailSerializer, PostListSerializer

    post = _post()
    ctx = {"request": _request()}
    for serializer in (PostListSerializer, PostDetailSerializer):
        data = serializer(post, context=ctx).data
        assert data["cover_image_thumbnail_url"] == _abs(post.cover_image_thumbnail.url)
        assert data["cover_image_hero_url"] == _abs(post.cover_image_hero.url)
    assert _open(post.cover_image_thumbnail)[1][0] == 600
    assert _open(post.cover_image_hero)[1][0] == 1200


def test_wishlist_product_serializer_exposes_all_three_sizes():
    from dashboard.serializers import WishlistProductSerializer

    product = _product()
    data = WishlistProductSerializer(product, context={"request": _request()}).data
    assert data["thumbnail_url"] == data["thumbnail_medium_url"]
    assert data["thumbnail_small_url"] == _abs(product.thumbnail_small.url)
    assert data["thumbnail_large_url"] == _abs(product.thumbnail_large.url)
    bare = WishlistProductSerializer(
        ProductFactory(thumbnail=None), context={"request": _request()}
    ).data
    assert bare["thumbnail_small_url"] is None
