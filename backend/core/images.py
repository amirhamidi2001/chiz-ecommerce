"""
core/images.py
──────────────
Image helpers shared across apps (shop, accounts, blog):

  * `image_variant_url`  — serializer-side helper for django-imagekit thumbnails;
  * `convert_to_webp` / `WebPConversionMixin` — store uploaded ORIGINALS as WebP.

Serializer-side helper for django-imagekit thumbnail variants.

Why a helper instead of `obj.thumbnail_medium.url` inline:

  * `ImageSpecField` ALWAYS returns a file object, even when the source image
    is empty, and touching its `.url` then tries to generate a thumbnail from
    nothing and raises. Every call site would need the same emptiness guard.
  * Generation can fail at request time (original missing from disk, corrupt
    upload, unsupported format). One bad image must degrade to "serve the
    original" — it must not turn a whole product-list response into a 500.
  * Rows still on a field's `default` (e.g. Profile's shared default avatar)
    are served as-is: the default is tiny and may not exist on disk.
"""

import logging
import os
from io import BytesIO

from django.core.files.base import ContentFile
from django.db.models.fields import NOT_PROVIDED
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)


def _absolute(url, request):
    return request.build_absolute_uri(url) if request else url


def image_variant_url(instance, variant, source, request=None):
    """
    Return the URL of ``instance.<variant>`` (an ImageSpecField), generating
    the thumbnail on first access.

    Falls back to the ORIGINAL file's URL if the variant cannot be produced,
    and returns ``None`` when the instance has no source image at all.
    """
    source_file = getattr(instance, source, None)
    if not source_file:
        return None

    try:
        original_url = source_file.url
    except ValueError:
        return None

    field_default = instance._meta.get_field(source).default
    if field_default is not NOT_PROVIDED and source_file.name == field_default:
        return _absolute(original_url, request)

    try:
        variant_url = getattr(instance, variant).url
    except Exception:  # noqa: BLE001 — never let a thumbnail 500 an API response
        logger.warning(
            "Thumbnail %s.%s failed for %r; serving the original instead.",
            type(instance).__name__,
            variant,
            source_file.name,
            exc_info=True,
        )
        return _absolute(original_url, request)
    return _absolute(variant_url, request)


# ─── Save-time WebP conversion of the stored original ────────────────────────
WEBP_QUALITY = 85


def _open_rewound(field_file):
    field_file.seek(0)
    return Image.open(field_file)


def should_convert_to_webp(field_file):
    """
    True only for a NEW upload that is not already WebP.

    * "New" is Django's own signal: a FieldFile assigned an uploaded/in-memory
      file has ``_committed = False`` until pre_save writes it to storage
      (FileField.pre_save uses exactly this test). Files loaded from the DB are
      committed, so a plain re-save never re-encodes — repeated lossy
      re-encoding would degrade the image a little on every save.
    * "Not already WebP" looks at the real bytes, not the filename, so a PNG
      uploaded as "photo.webp" is still converted and a genuine WebP upload is
      stored untouched (no needless second lossy pass).
    * Animated images (GIF/APNG) are left alone: a single-frame conversion
      would silently drop the animation.
    """
    if not field_file or getattr(field_file, "_committed", True):
        return False
    try:
        with _open_rewound(field_file) as img:
            return img.format != "WEBP" and not getattr(img, "is_animated", False)
    except (OSError, ValueError, Image.DecompressionBombError):
        return False  # not a decodable image — leave it for field validation
    finally:
        field_file.seek(0)


def convert_to_webp(image_field, quality: int = WEBP_QUALITY) -> ContentFile:
    """
    Convert an uploaded image to WebP and return a ContentFile ready to replace
    the field value (named ``<original stem>.webp``).

    Transparency is preserved (WebP has an alpha channel), and the EXIF
    orientation is applied to the pixels first: re-encoding drops EXIF, so
    without this a phone photo taken in portrait would come out sideways.
    """
    with _open_rewound(image_field) as img:
        img = ImageOps.exif_transpose(img)
        has_alpha = "A" in img.getbands() or img.has_transparency_data
        target_mode = "RGBA" if has_alpha else "RGB"
        if img.mode != target_mode:
            img = img.convert(target_mode)
        buffer = BytesIO()
        img.save(buffer, format="WEBP", quality=quality)
    stem = os.path.splitext(os.path.basename(image_field.name))[0]
    return ContentFile(buffer.getvalue(), name=f"{stem}.webp")


class WebPConversionMixin:
    """
    Model mixin: convert the image fields named in ``webp_fields`` to WebP in
    ``save()`` — only when a new file was assigned (see should_convert_to_webp).

    Put it BEFORE models.Model in the bases so its save() wraps the model's::

        class Product(WebPConversionMixin, models.Model):
            webp_fields = ("thumbnail",)

    Like any save() hook it does not run for queryset.update()/bulk_create().
    A file that cannot be converted is stored as uploaded (and logged) rather
    than failing the whole save.
    """

    webp_fields = ()
    webp_quality = WEBP_QUALITY

    def save(self, *args, **kwargs):
        for name in self.webp_fields:
            field_file = getattr(self, name)
            if not should_convert_to_webp(field_file):
                continue
            try:
                setattr(self, name, convert_to_webp(field_file, self.webp_quality))
            except Exception:  # noqa: BLE001 — keep the upload, skip the optimisation
                logger.warning(
                    "WebP conversion failed for %s.%s (%r); storing the original.",
                    type(self).__name__,
                    name,
                    field_file.name,
                    exc_info=True,
                )
        super().save(*args, **kwargs)
