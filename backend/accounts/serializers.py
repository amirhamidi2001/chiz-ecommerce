import re

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.translation import gettext as _
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from core.images import image_variant_url

from .services.referrals import find_referrer, normalize_referral_code
from .tokens import password_reset_token
from .validators import iranian_phone_regex, normalize_iranian_phone

User = get_user_model()


# ─── Register ─────────────────────────────────────────────────────────────────


class RegisterSerializer(serializers.ModelSerializer):
    # Explicitly required=True: since User.email is now nullable at the
    # model level (Task 2.3.1.2, to support phone-only OTP accounts),
    # DRF's ModelSerializer would otherwise auto-infer email as
    # optional here too (blank=True/null=True on the model normally
    # maps to required=False) — that's correct for the OTP serializers,
    # but wrong for registration, which must always require an email.
    #
    # UniqueValidator is also now explicit: declaring `email` here
    # (rather than letting ModelSerializer auto-generate it) means DRF
    # no longer auto-attaches the model's unique=True constraint as a
    # validator, so a duplicate email would otherwise only be caught by
    # a raw DB IntegrityError (500) instead of a clean 400 — this
    # restores the original pre-Task-2.3.1.2 behavior of catching it at
    # validation time.
    email = serializers.EmailField(
        required=True,
        validators=[UniqueValidator(queryset=User.objects.all())],
    )
    password = serializers.CharField(write_only=True, required=True)
    first_name = serializers.CharField(required=True, write_only=True)
    last_name = serializers.CharField(required=True, write_only=True)
    # Optional "REF000123". Blank is accepted (the signup form always sends the
    # field); anything else must belong to a real, active user — checked HERE,
    # before the account exists, so a bad code never leaves a half-created signup.
    referral_code = serializers.CharField(
        required=False, allow_blank=True, write_only=True
    )

    class Meta:
        model = User
        fields = ["email", "password", "first_name", "last_name", "referral_code"]

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate_referral_code(self, value):
        value = normalize_referral_code(value)
        if not value:
            return ""
        if not re.match(r"^REF\d{6,}$", value):
            raise serializers.ValidationError(_("Invalid referral code format."))
        if find_referrer(value) is None:
            raise serializers.ValidationError(_("Referral code not found."))
        return value

    def create(self, validated_data):
        first_name = validated_data.pop("first_name")
        last_name = validated_data.pop("last_name")
        # Consumed by RegisterView (which builds the Referral); not a User field.
        validated_data.pop("referral_code", None)
        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
        )
        # Update the auto-created profile
        profile = user.profile
        profile.first_name = first_name
        profile.last_name = last_name
        profile.save(update_fields=["first_name", "last_name"])
        return user


# ─── Profile (accounts app — used by ProfileView) ─────────────────────────────


class ProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    is_verified = serializers.BooleanField(source="user.is_verified", read_only=True)
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        from accounts.models import Profile  # local import avoids circular

        model = Profile
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "phone_number",
            "avatar_url",
            "order_updates",
            "promotions",
            "newsletter",
            "is_verified",
        ]
        read_only_fields = ["id", "email", "is_verified", "avatar_url"]

    def get_avatar_url(self, obj) -> str | None:
        # Avatars are small everywhere -> the fixed 150x150 WEBP variant.
        return image_variant_url(
            obj, "image_avatar", "image", self.context.get("request")
        )

    def validate_phone_number(self, value):
        if value:
            # Basic phone number validation – adapt regex to your requirements
            if not re.match(r"^\+?1?\d{9,15}$", value):
                raise serializers.ValidationError(_("Enter a valid phone number."))
        return value


# ─── Current user (used by GET /api/auth/user/) ───────────────────────────────


class CurrentUserSerializer(serializers.ModelSerializer):
    """
    Lightweight serializer returned by GET /api/auth/user/.

    AuthContext reads:
      • user.type          → isAdmin check  (type 2 = Admin, 3 = Superuser)
      • user.is_verified   → verified badge
      • user.first_name    → greeting / sidebar display name
      • user.last_name
      • user.avatar_url    → sidebar avatar
    """

    first_name = serializers.SerializerMethodField()
    last_name = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "phone_number",
            "type",
            "is_verified",
            "is_active",
            "is_staff",
            "first_name",
            "last_name",
            "avatar_url",
        ]
        read_only_fields = fields

    def _profile(self, obj):
        try:
            return obj.profile
        except Exception:
            return None

    def get_first_name(self, obj) -> str:
        p = self._profile(obj)
        return p.first_name if p else ""

    def get_last_name(self, obj) -> str:
        p = self._profile(obj)
        return p.last_name if p else ""

    def get_avatar_url(self, obj) -> str | None:
        p = self._profile(obj)
        if not p:
            return None
        return image_variant_url(
            p, "image_avatar", "image", self.context.get("request")
        )


# ─── Change password ──────────────────────────────────────────────────────────


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, required=True)
    new_password = serializers.CharField(write_only=True, required=True)
    confirm_password = serializers.CharField(write_only=True, required=True)

    def validate_current_password(self, value):
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError(_("Current password is incorrect."))
        return value

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": _("Passwords do not match.")}
            )
        user = self.context["request"].user
        try:
            validate_password(attrs["new_password"], user)
        except DjangoValidationError as e:
            raise serializers.ValidationError({"new_password": e.messages})
        return attrs

    def save(self, **kwargs):
        user = self.context["request"].user
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        return user


# ─── Password reset request ───────────────────────────────────────────────────


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)

    def validate_email(self, value):
        return value.lower().strip()

    def get_user(self):
        try:
            return User.objects.get(email=self.validated_data["email"])
        except User.DoesNotExist:
            return None


# ─── Password reset confirm ───────────────────────────────────────────────────


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(required=True)
    token = serializers.CharField(required=True)
    new_password = serializers.CharField(write_only=True, required=True)
    confirm_password = serializers.CharField(write_only=True, required=True)

    def validate(self, attrs):
        # Decode UID
        try:
            uid = force_str(urlsafe_base64_decode(attrs["uid"]))
            user = User.objects.get(pk=uid)
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            raise serializers.ValidationError({"uid": _("Invalid reset link.")})

        # Validate token
        if not password_reset_token.check_token(user, attrs["token"]):
            raise serializers.ValidationError(
                {"token": _("Reset link is invalid or has expired.")}
            )

        # Validate passwords match
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": _("Passwords do not match.")}
            )

        validate_password(attrs["new_password"], user)
        attrs["user"] = user
        return attrs

    def save(self, **kwargs):
        user = self.validated_data["user"]
        user.set_password(self.validated_data["new_password"])
        user.save(update_fields=["password"])
        return user


# ─── OTP request ────────────────────────────────────────────────────────────────


def _validate_and_normalize_iranian_phone(value):
    """
    Shared by OTPRequestSerializer and OTPVerifySerializer.

    iranian_phone_regex is a plain django.core.validators.RegexValidator;
    calling it directly raises django's ValidationError, so it's
    translated into DRF's ValidationError here rather than relying on
    the `validators=[...]` field kwarg — that path only validates and
    can't also transform the value the way validate_<field>() can, and
    normalization (below) needs to happen right here so the normalized
    form ends up in validated_data.
    """
    try:
        iranian_phone_regex(value)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.messages[0] if exc.messages else str(exc))
    return normalize_iranian_phone(value)


class OTPRequestSerializer(serializers.Serializer):
    """
    Body: { phone_number }

    Used for both login and registration — a single endpoint on purpose
    (see OTPRequestView's docstring for why the split happens at
    verify-time, not here).
    """

    phone_number = serializers.CharField()

    def validate_phone_number(self, value):
        return _validate_and_normalize_iranian_phone(value)


class OTPVerifySerializer(serializers.Serializer):
    """
    Body: { phone_number, code }

    Used to verify a previously-requested OTP (OTPRequestSerializer /
    OTPRequestView) and complete login-or-registration in one step —
    see OTPVerifyView.
    """

    phone_number = serializers.CharField()
    code = serializers.CharField(max_length=6, min_length=6)

    def validate_phone_number(self, value):
        return _validate_and_normalize_iranian_phone(value)


# ─── Newsletter (guest capture) ───────────────────────────────────────────────


class NewsletterSubscribeSerializer(serializers.Serializer):
    """Body for both the subscribe and unsubscribe endpoints: { email }."""

    email = serializers.EmailField()
