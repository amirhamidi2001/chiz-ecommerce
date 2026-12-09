"""
core/admin_mixins.py
────────────────────
Content-based image validation for the Django admin.

Image fields are written through two doors: DRF serializers (each calls
core.validators.validate_uploaded_image from a `validate_<field>` hook) and the
admin. Django's stock admin form field only checks that Pillow can open the file:
it accepts GIF/BMP/TIFF, enforces no size cap, and misses a truncated JPEG. This
mixin adds the same validator, with the same per-context size limit the field's
API path uses, to the admin's form field.

It is applied to the form field rather than the model field on purpose: a model
validator is also copied into every ModelSerializer for that field by DRF, which
would decode each API upload twice, and adding one needs a migration.
(ProductImage.image, which has no API at all, uses the model-field form instead.)
"""

from core.validators import UploadedImageValidator


class ContentValidatedImageAdminMixin:
    """Set `image_upload_limits = {"<field name>": <max MB>}` on the ModelAdmin."""

    image_upload_limits: dict = {}

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        form_field = super().formfield_for_dbfield(db_field, request, **kwargs)
        max_mb = self.image_upload_limits.get(db_field.name)
        if form_field is not None and max_mb is not None:
            # Already-stored files are skipped by the validator itself, so an
            # unrelated edit never re-validates a legacy image.
            form_field.validators.append(UploadedImageValidator(max_mb))
        return form_field
