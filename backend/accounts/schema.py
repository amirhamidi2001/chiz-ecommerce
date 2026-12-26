from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from core.schema import VALIDATION_ERROR, DetailSerializer, error

from . import serializers as s

THROTTLED = error("Rate limit exceeded.")


class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class RegisterResultSerializer(TokenPairSerializer):
    email = serializers.EmailField()
    first_name = serializers.CharField(allow_blank=True)
    last_name = serializers.CharField(allow_blank=True)
    welcome_coupon_code = serializers.CharField(allow_null=True)


class OTPVerifyResultSerializer(TokenPairSerializer):
    is_new_user = serializers.BooleanField()


class ReferralInfoSerializer(serializers.Serializer):
    referral_code = serializers.CharField()
    referral_link = serializers.URLField()
    referrals_count = serializers.IntegerField()


class LockedOutSerializer(serializers.Serializer):
    detail = serializers.CharField()
    code = serializers.CharField(help_text="`account_locked`")
    retry_after = serializers.IntegerField(help_text="Seconds.")


def _post(summary, request, responses, description=None, **kwargs):
    return extend_schema_view(
        post=extend_schema(
            summary=summary,
            description=description,
            request=request,
            responses=responses,
            **kwargs
        )
    )


register = _post(
    "Register with email and password",
    s.RegisterSerializer,
    {201: RegisterResultSerializer, 400: VALIDATION_ERROR, 429: THROTTLED},
    "Returns tokens and merges the guest cart and wishlist into the new account.",
)
login = _post(
    "Log in with email and password",
    TokenObtainPairSerializer,
    {
        200: TokenPairSerializer,
        401: error("Wrong credentials."),
        429: OpenApiResponse(
            LockedOutSerializer, description="Account locked, or rate limited."
        ),
    },
    "Merges the guest cart and wishlist. Five failures lock the account for an hour.",
)
otp_request = _post(
    "Send a login code by SMS",
    s.OTPRequestSerializer,
    {
        200: DetailSerializer,
        400: VALIDATION_ERROR,
        429: error("Cooldown or rate limit."),
    },
    "Answers 200 even if the SMS provider fails.",
)
otp_verify = _post(
    "Log in or register with an SMS code",
    s.OTPVerifySerializer,
    {
        200: OTPVerifyResultSerializer,
        201: OTPVerifyResultSerializer,
        400: VALIDATION_ERROR,
    },
    "201 when a new account was created. Merges the guest cart and wishlist.",
)
change_password = _post(
    "Change password",
    s.ChangePasswordSerializer,
    {200: DetailSerializer, 400: VALIDATION_ERROR},
)
password_reset = _post(
    "Request a password-reset email",
    s.PasswordResetRequestSerializer,
    {200: DetailSerializer, 400: VALIDATION_ERROR, 429: THROTTLED},
    "Same response whether or not the account exists.",
)
password_reset_confirm = _post(
    "Set a new password with a reset token",
    s.PasswordResetConfirmSerializer,
    {200: DetailSerializer, 400: VALIDATION_ERROR, 429: THROTTLED},
)
newsletter_subscribe = _post(
    "Subscribe to the newsletter",
    s.NewsletterSubscribeSerializer,
    {200: DetailSerializer, 400: VALIDATION_ERROR, 429: THROTTLED},
    "Same response whether or not the email has an account.",
)
newsletter_unsubscribe = _post(
    "Unsubscribe from the newsletter",
    s.NewsletterSubscribeSerializer,
    {200: DetailSerializer, 400: VALIDATION_ERROR, 429: THROTTLED},
)

current_user = extend_schema_view(
    get=extend_schema(
        summary="Get the logged-in user", responses=s.CurrentUserSerializer
    )
)
referral = extend_schema_view(
    get=extend_schema(
        summary="Get referral code, link and count", responses=ReferralInfoSerializer
    )
)
