"""
core/validators.py
──────────────────
Shared validation for uploaded image files, used by every upload path in
shop, accounts/dashboard and blog.

The rule: decide from the file's CONTENT, never from anything the client says
about it. The Content-Type header and the filename are chosen by whoever sends
the request, so this module reads neither. Pillow inspects the bytes and reports
the real format, dimensions and whether the data decodes.

What it checks, in order (cheapest first):

  1. size            — over the per-context limit -> rejected before any parsing
  2. real format     — must be JPEG, PNG or WebP (GIF, BMP, TIFF, ICO, ... are
                       valid images but not accepted here)
  3. pixel count     — a few KB of PNG can declare tens of thousands of pixels
                       per side; Pillow only WARNS between ~89 and ~179 MP, so
                       an explicit cap is needed (see MAX_IMAGE_PIXELS)
  4. integrity       — `verify()`, then a full decode. Both are needed:
                       `verify()` catches damaged PNG/WebP but is effectively a
                       no-op for JPEG, so a truncated JPEG with a valid header
                       passes it and is only caught by actually decoding.

Errors are Django `ValidationError`s so the same function works as a DRF
`validate_<field>` hook, inside `ListField` children, and as a model-field
validator (Django admin forms). DRF converts them to normal 400 responses.
"""

import logging
import threading
from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible
from django.utils.translation import gettext as _
from PIL import Image, ImageFile

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})
MAX_IMAGE_SIZE_MB = 5

# 40 megapixels (e.g. 8000 x 5000). Larger than any phone/DSLR photo a customer
# or merchant would reasonably upload here, small enough that the full decode in
# step 4 (and the later WebP conversion / thumbnailing) stays bounded: ~120 MB of
# RGB in memory at the limit.
MAX_IMAGE_PIXELS = 40_000_000

# ─── Per-context size limits (MB) ─────────────────────────────────────────────
# Deliberate, per use, not one number copied everywhere:
AVATAR_MAX_MB = 5  # shown at 150px, but customers upload straight from a phone camera
REVIEW_PHOTO_MAX_MB = 5  # Epic 10 spec; up to 5 per review, so 25 MB worst case
CATEGORY_IMAGE_MAX_MB = 5  # category tiles render at ~400px
BRAND_LOGO_MAX_MB = 2  # logos are small flat graphics; 2 MB is generous
PRODUCT_IMAGE_MAX_MB = 10  # merchant product photography: the source for every
#                            thumbnail size, so higher quality is worth the room
BLOG_COVER_MAX_MB = 10  # editorial hero photography, same reasoning


# Pillow's "tolerate truncated files" switch is a PROCESS-WIDE global, and a
# dependency of this project flips it on: weasyprint (PDF invoices) sets
# `ImageFile.LOAD_TRUNCATED_IMAGES = True` when it is imported. Once a worker has
# imported it, `Image.load()` pads a truncated JPEG with grey instead of raising,
# so whether a damaged upload was rejected would depend on whether that worker had
# rendered a PDF yet. The integrity check therefore forces strict decoding itself,
# for the duration of the check only, and restores whatever it found.
_STRICT_DECODE_LOCK = threading.Lock()


@contextmanager
def _strict_decoding():
    with _STRICT_DECODE_LOCK:
        previous = ImageFile.LOAD_TRUNCATED_IMAGES
        ImageFile.LOAD_TRUNCATED_IMAGES = False
        try:
            yield
        finally:
            ImageFile.LOAD_TRUNCATED_IMAGES = previous


def _invalid_image():
    return ValidationError(
        _(
            "Upload a valid image. The file you uploaded is not an image or is corrupted."
        ),
        code="invalid_image",
    )


def validate_uploaded_image(value, max_mb: float = MAX_IMAGE_SIZE_MB):
    """
    Validate an uploaded image by its actual content. Returns `value`, with the
    file pointer rewound to the start so Django can still save it.

    Raises django.core.exceptions.ValidationError (codes: image_too_large,
    invalid_image, unsupported_image_format, image_dimensions_too_large).
    """
    if value.size > max_mb * 1024 * 1024:
        raise ValidationError(
            _("Image must be under %(max_mb)s MB.") % {"max_mb": f"{max_mb:g}"},
            code="image_too_large",
        )

    # Everything that touches the untrusted bytes is inside this block, and any
    # failure to parse them means "not a valid image" — Pillow's plugins raise a
    # wide range of exception types on malformed input (OSError, SyntaxError,
    # ValueError, struct.error, EOFError, DecompressionBombError, ...).
    detected_format = None
    try:
        value.seek(0)
        with Image.open(value) as probe:  # header only: no pixel data read yet
            detected_format = probe.format
            width, height = probe.size
        too_big = False
    except Image.DecompressionBombError:
        # Pillow's own hard limit (~179 MP) — Image.open refuses to even parse it.
        raise ValidationError(
            _("Image dimensions are too large. Maximum is %(max_mp)s megapixels.")
            % {"max_mp": MAX_IMAGE_PIXELS // 1_000_000},
            code="image_dimensions_too_large",
        )
    except Exception:  # noqa: BLE001 — see comment above
        logger.debug("Rejected upload: not a parseable image", exc_info=True)
        value.seek(0)
        raise _invalid_image()

    # Format first (cheap, header-only): never decode something we won't accept.
    if detected_format not in ALLOWED_IMAGE_FORMATS:
        value.seek(0)
        raise ValidationError(
            _(
                "Unsupported image format: %(format)s. "
                "Only JPEG, PNG and WebP images are allowed."
            )
            % {"format": detected_format},
            code="unsupported_image_format",
        )

    if width * height > MAX_IMAGE_PIXELS:
        value.seek(0)
        raise ValidationError(
            _("Image dimensions are too large. Maximum is %(max_mp)s megapixels.")
            % {"max_mp": MAX_IMAGE_PIXELS // 1_000_000},
            code="image_dimensions_too_large",
        )

    try:
        with _strict_decoding():
            value.seek(0)
            with Image.open(value) as img:
                img.verify()  # structure/CRC check; leaves `img` unusable afterwards
            value.seek(0)
            with Image.open(value) as img:
                img.load()  # full decode — the only thing that catches truncated JPEGs
    except Exception:  # noqa: BLE001 — untrusted input, any failure = invalid
        logger.debug("Rejected upload: failed integrity check", exc_info=True)
        raise _invalid_image()
    finally:
        # Pillow reads from the CURRENT position and Django's save reads from it
        # too: always leave the file at the start, success or failure.
        value.seek(0)

    return value


@deconstructible
class UploadedImageValidator:
    """
    Model-field form of `validate_uploaded_image`, for a field that has no API
    serializer in front of it (ProductImage.image is uploaded only through the
    Django admin). Only NEW uploads are checked: a file that is already stored
    (an unrelated edit re-running `full_clean()`) is left alone so legacy files
    never block an admin save.
    """

    def __init__(self, max_mb: float = MAX_IMAGE_SIZE_MB):
        self.max_mb = max_mb

    def __call__(self, value):
        if getattr(value, "_committed", False):
            return
        validate_uploaded_image(value, self.max_mb)

    def __eq__(self, other):
        return isinstance(other, UploadedImageValidator) and self.max_mb == other.max_mb

    def __hash__(self):
        return hash((type(self), self.max_mb))
