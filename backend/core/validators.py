"""
core/validators.py
──────────────────
Shared validation for uploaded files: images (used by every image upload path in
shop, accounts/dashboard, blog and the Django admin) and the bulk-import
spreadsheet (validate_uploaded_spreadsheet, at the bottom).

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

import codecs
import csv
import logging
import threading
import zipfile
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


# ═══════════════════════════════════════════════════════════════════════════════
# Bulk-import spreadsheets (.csv / .xlsx)
# ═══════════════════════════════════════════════════════════════════════════════
#
# HOW STRONG IS THIS, HONESTLY?  Much weaker than the image check above, and it
# differs by format:
#
#   .xlsx  is a ZIP of XML parts: a real binary container. Checking the ZIP
#          signature, opening it with openpyxl and reading the header row rejects
#          anything that is not a well-formed workbook. Genuinely content-based.
#
#   .csv   is just delimited text with no signature to verify. The best available
#          checks are "decodes as UTF-8", "contains no NUL bytes" and
#          csv.Sniffer's heuristic - and the Sniffer is barely a filter at all:
#          measured on this project's own Python, it accepts ordinary prose, JSON,
#          HTML, even a lone word or a single character as "CSV"; of everything
#          tried it rejected only whitespace and a PDF's text header. The checks
#          that do real work for CSV are the UTF-8 decode and the NUL-byte test,
#          which stop images, PDFs, archives and other binary formats renamed
#          .csv. A crafted text file WILL pass. That is a known, accepted limit
#          of validating text formats, not a bug to fix here.
#
# So this validator's job is narrow: turn the obviously wrong upload (an image
# renamed .csv, a text file renamed .xlsx, a non-UTF-8 file) into a clear 400
# early. It is not the defence against hostile content. That defence is
# downstream and does not depend on the file's type: dashboard/product_import.py
# requires the header row to match the import schema exactly (unknown or
# duplicate columns are rejected), caps the row count, and pushes every cell
# through the same model field validation as any other write - a cell is data,
# never code.
#
# Messages deliberately match dashboard/product_import.FileError's wording (the
# importer re-checks the same things as defence in depth, and its tests and the
# admin UI rely on the text). They are plain English like the rest of the
# importer's admin-facing messages, not translated.

ALLOWED_IMPORT_EXTENSIONS = frozenset({".csv", ".xlsx"})
# One source of truth: dashboard/product_import.MAX_IMPORT_BYTES derives from this
# (and docs/bulk-product-import.md documents it). 5 MB, not a larger number: a
# bigger cap here would be dead code, because the importer rejects above 5 MB too.
MAX_IMPORT_FILE_SIZE_MB = 5
# An .xlsx is a ZIP, so a few KB can DECLARE gigabytes (a "zip bomb"). Real import
# files are far below this even uncompressed; Python's zipfile never reads past a
# member's declared size, so the declared figure is a meaningful ceiling.
MAX_XLSX_UNCOMPRESSED_MB = 100

_CSV_SNIFF_BYTES = 8192
_XLSX_MAGIC = b"PK\x03\x04"


def _import_error(message, code):
    return ValidationError(message, code=code)


def _validate_xlsx_structure(value):
    from openpyxl import load_workbook

    head = value.read(len(_XLSX_MAGIC))
    value.seek(0)
    if head != _XLSX_MAGIC:
        raise _import_error("This is not a valid .xlsx file.", "invalid_spreadsheet")

    workbook = None
    try:
        with zipfile.ZipFile(value) as archive:
            declared = sum(member.file_size for member in archive.infolist())
        if declared > MAX_XLSX_UNCOMPRESSED_MB * 1024 * 1024:
            raise _import_error(
                "This .xlsx file is too large once unpacked.", "spreadsheet_too_large"
            )
        value.seek(0)
        workbook = load_workbook(value, read_only=True, data_only=True)
        # read_only loading is lazy: it checks the container and workbook parts but
        # never touches a sheet. Reading the first row also parses the sheet XML.
        next(workbook.worksheets[0].iter_rows(values_only=True), None)
    except ValidationError:
        raise
    except Exception:  # noqa: BLE001 — untrusted input; the exception types are
        # unbounded (BadZipFile, KeyError for a ZIP that is not a workbook,
        # xml ParseError, OSError, IndexError for "no sheets", zlib.error, ...) and
        # every one of them means "not a usable workbook".
        logger.debug("Rejected upload: not a valid xlsx", exc_info=True)
        raise _import_error("This is not a valid .xlsx file.", "invalid_spreadsheet")
    finally:
        if workbook is not None:
            workbook.close()
        value.seek(0)


def _validate_csv_structure(value):
    value.seek(0)
    sample = value.read(_CSV_SNIFF_BYTES)
    value.seek(0)

    if b"\x00" in sample:  # NUL is valid UTF-8, but never appears in a text table
        raise _import_error("This is not a valid CSV file.", "invalid_spreadsheet")

    # An incremental decoder, not sample.decode(): the 8 KB cut can land in the middle
    # of a multi-byte character, and Persian text is multi-byte throughout - a plain
    # decode() would reject a perfectly valid file whenever that happens.
    try:
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(sample, final=False)
    except UnicodeDecodeError:
        raise _import_error(
            "The CSV must be UTF-8 encoded (in Excel: Save As \u2192 CSV UTF-8).",
            "invalid_csv_encoding",
        )

    if not text.strip():
        return  # nothing to sniff; the importer reports a missing header row itself
    try:
        csv.Sniffer().sniff(text)
    except csv.Error:
        raise _import_error("This is not a valid CSV file.", "invalid_spreadsheet")


def validate_uploaded_spreadsheet(value, max_mb: float = MAX_IMPORT_FILE_SIZE_MB):
    """
    Validate a bulk-import upload by its content, before anything parses it as
    data. Returns `value` rewound to the start.

    Order (cheapest first): size -> extension allow-list -> format-specific
    structure. The extension only selects WHICH structural check runs; a file is
    never accepted on its name alone, and an extension outside the allow-list is
    refused whatever the bytes are.

    Raises django.core.exceptions.ValidationError (codes: import_file_too_large,
    unsupported_spreadsheet_format, invalid_spreadsheet, invalid_csv_encoding,
    spreadsheet_too_large). Django's error, like the image validator, so the same
    function works as a DRF `validate_<field>` hook.
    """
    if value.size > max_mb * 1024 * 1024:
        raise _import_error(
            f"The file is larger than {max_mb:g} MB; split it into smaller files.",
            "import_file_too_large",
        )

    name = (getattr(value, "name", "") or "").lower()
    extension = name[name.rfind(".") :] if "." in name else ""
    if extension == ".xls":
        raise _import_error(
            "Old .xls files are not supported; save as .xlsx or .csv.",
            "unsupported_spreadsheet_format",
        )
    if extension not in ALLOWED_IMPORT_EXTENSIONS:
        raise _import_error(
            "Unsupported file type; upload a .csv or .xlsx file.",
            "unsupported_spreadsheet_format",
        )

    if extension == ".xlsx":
        _validate_xlsx_structure(value)
    else:
        _validate_csv_structure(value)
    return value
