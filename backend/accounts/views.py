import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import gettext as _
from rest_framework import generics, status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from cart.services import merge_session_cart_into_user_cart
from dashboard.services import merge_session_wishlist_into_user_wishlist
from notifications.email import (
    DEFAULT_RECIPIENT_NAME,
    EMAIL_LANGUAGE,
    send_notification_email_task,
)
from notifications.models import NotificationTemplate
from notifications.services import notify
from promotions.services import issue_welcome_coupon

from . import schema
from .lockout import is_locked_out, lockout_response, reset_failures
from .models import NewsletterSubscriber, Referral
from .serializers import (
    ChangePasswordSerializer,
    CurrentUserSerializer,
    NewsletterSubscribeSerializer,
    OTPRequestSerializer,
    OTPVerifySerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    ProfileSerializer,
    RegisterSerializer,
)
from .services.newsletter import mark_unsubscribed, reconcile_newsletter_subscription
from .services.otp import (
    OTPCooldownError,
    OTPExpiredError,
    OTPIncorrectCodeError,
    OTPMaxAttemptsExceededError,
    OTPNotFoundError,
    SMSDeliveryError,
    generate_otp,
    verify_otp,
)
from .services.referrals import find_referrer, process_referrer_reward
from .throttles import AuthSensitiveRateThrottle, PhoneOTPRequestThrottle
from .tokens import password_reset_token

User = get_user_model()

logger = logging.getLogger(__name__)


def _queue_email(**kwargs):
    """
    Queue an email on Celery — off the request path, so a slow or down SMTP
    server can no longer slow or fail the request.

    Never raises. Registration must not fail because an email couldn't be
    queued (the old inline send used fail_silently=True for the same reason),
    and the password-reset view must stay indistinguishable for known and
    unknown addresses: an error only for existing accounts would reveal them.
    """
    try:
        send_notification_email_task.delay(**kwargs)
    except Exception:  # noqa: BLE001 — see docstring
        logger.exception("Could not queue %s email", kwargs.get("event"))


# Used in the referrer's reward email when the new user left their first name blank.
DEFAULT_REFERRED_NAME = "یکی از دوستان شما"


def _send_welcome_email(user, welcome_coupon=None):
    """
    Queue a welcome email for a newly registered user, carrying their personal
    welcome coupon code when one was issued.

    Subject and plain-text part are rendered here under EMAIL_LANGUAGE
    (Persian), not the request's language: the HTML (rendered by the task, also
    in Persian) is RTL Persian only, and a subject/fallback that followed an
    English Accept-Language header would contradict it.
    """
    first_name = user.profile.first_name or DEFAULT_RECIPIENT_NAME
    with translation.override(EMAIL_LANGUAGE):
        subject = _("Welcome! Your account is ready.")
        text_message = _("Hi %(first_name)s, welcome! Your account is ready.") % {
            "first_name": first_name
        }
        if welcome_coupon is not None:
            text_message += " " + _("Your welcome coupon code: %(code)s") % {
                "code": welcome_coupon.code
            }
    context = {
        "first_name": first_name,
        "email": user.email,
        "shop_url": settings.FRONTEND_URL,
    }
    if welcome_coupon is not None:
        context["welcome_coupon_code"] = welcome_coupon.code
        context["welcome_coupon_valid_days"] = settings.PERSONAL_COUPON_VALID_DAYS
    _queue_email(
        recipient=user.email,
        subject=subject,
        body_text=text_message,
        template_name="accounts/emails/welcome.html",
        context=context,
        event=NotificationTemplate.Event.WELCOME,
        user_id=user.pk,
    )


def _send_password_reset_email(user, request):
    """Generate a reset link and queue the email carrying it (Persian, see above)."""
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = password_reset_token.make_token(user)

    reset_url = f"{settings.FRONTEND_URL}/reset-password/{uid}/{token}/"

    first_name = user.profile.first_name or DEFAULT_RECIPIENT_NAME
    with translation.override(EMAIL_LANGUAGE):
        subject = _("Reset your password")
        text_message = _("Reset your password here: %(url)s") % {"url": reset_url}
    _queue_email(
        recipient=user.email,
        subject=subject,
        body_text=text_message,
        template_name="accounts/emails/password_reset.html",
        context={"reset_url": reset_url, "first_name": first_name},
        event=NotificationTemplate.Event.PASSWORD_RESET,
        user_id=user.pk,
    )


# ─── Register ─────────────────────────────────────────────────────────────────


@schema.register
class RegisterView(APIView):
    """
    Body: { email, first_name, last_name, password, referral_code? }
    Returns: { email, first_name, last_name, welcome_coupon_code, access, refresh }

    welcome_coupon_code is the new user's personal single-use coupon, or null
    when no welcome-coupon template is configured. referral_code ("REF000123")
    is optional; when valid it records who referred the new user and rewards
    the referrer.
    """

    permission_classes = [AllowAny]
    # Tighter than the general anon rate — mass fake account creation is
    # a real, specific abuse vector for this endpoint (Task 2.4.1.4).
    throttle_classes = [AuthSensitiveRateThrottle]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        referrer = find_referrer(serializer.validated_data.get("referral_code", ""))

        # The account and its referral link are created together: a signup is
        # never left recorded without the referral it was made with.
        with transaction.atomic():
            user = serializer.save()
            referral = (
                Referral.objects.create(referrer=referrer, referred_user=user)
                if referrer is not None
                else None
            )

        # Everything below is a perk. None of it may fail the registration.
        welcome_coupon = _issue_welcome_coupon_safely(user)
        if referral is not None:
            _reward_referrer(referral, user)

        # A guest who subscribed to the newsletter before creating this
        # account gets their subscription linked and carried onto the profile.
        reconcile_newsletter_subscription(user)

        _send_welcome_email(user, welcome_coupon)
        merge_session_cart_into_user_cart(request, user)
        merge_session_wishlist_into_user_wishlist(request, user)

        refresh = RefreshToken.for_user(user)
        return Response(
            {
                "email": user.email,
                "first_name": user.profile.first_name,
                "last_name": user.profile.last_name,
                "welcome_coupon_code": welcome_coupon.code if welcome_coupon else None,
                "access": str(refresh.access_token),
                "refresh": str(refresh),
            },
            status=status.HTTP_201_CREATED,
        )


def _issue_welcome_coupon_safely(user):
    try:
        return issue_welcome_coupon(user)
    except Exception:  # noqa: BLE001 — a coupon problem must not fail signup
        logger.exception("Could not issue welcome coupon for user %s", user.pk)
        return None


def _reward_referrer(referral, new_user):
    """
    Give the referrer their reward coupon and tell them. At most once per
    referral (process_referrer_reward); never raises. The referred user's own
    reward is their normal welcome coupon.
    """
    try:
        coupon = process_referrer_reward(referral)
        if coupon is None:
            return
        notify(
            referral.referrer,
            NotificationTemplate.Event.REFERRAL_REWARD,
            {
                "coupon_code": coupon.code,
                "referred_user_name": new_user.profile.first_name
                or DEFAULT_REFERRED_NAME,
            },
        )
    except Exception:  # noqa: BLE001 — see docstring
        logger.exception(
            "Could not process referral reward for referral %s", referral.pk
        )


@schema.referral
class ReferralInfoView(APIView):
    """
    GET → { referral_code, referral_link, referrals_count } for the signed-in
    user: the code to share, the signup link that pre-fills it, and how many
    people have signed up with it.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        code = request.user.profile.referral_code
        return Response(
            {
                "referral_code": code,
                "referral_link": f"{settings.FRONTEND_URL}/register?ref={code}",
                "referrals_count": request.user.referrals_made.count(),
            }
        )


# ─── Login ────────────────────────────────────────────────────────────────────


@schema.login
class LoginView(TokenObtainPairView):
    """
    Body: { email, password }
    Returns: { access, refresh }
    """

    permission_classes = [AllowAny]
    # Tighter than the general anon rate — login is the classic
    # credential-stuffing target (Task 2.4.1.4). TokenObtainPairView
    # inherits DRF's normal APIView.throttle_classes machinery
    # unmodified (verified directly, not assumed — see
    # accounts/tests/test_views.py), so setting this here works exactly
    # like it does on a plain APIView.
    throttle_classes = [AuthSensitiveRateThrottle]

    def post(self, request, *args, **kwargs):
        # Mirrors rest_framework_simplejwt.views.TokenViewBase.post()
        # exactly (including its TokenError → InvalidToken handling) —
        # TokenObtainPairView doesn't expose the authenticated user in
        # the same way a plain APIView would (there's no request.user
        # set by the time post() runs; auth happens INSIDE the
        # serializer's validate()), so the user has to come from
        # serializer.user after is_valid() succeeds, which SimpleJWT's
        # TokenObtainSerializer sets internally.
        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as e:
            raise InvalidToken(e.args[0]) from e
        except AuthenticationFailed:
            # Account lockout (django-axes, accounts/lockout.py). axes already refused the
            # attempt inside authenticate() — even a correct password — but SimpleJWT turns
            # that into the generic "no active account" 401. Say what actually happened.
            email = getattr(request.data, "get", lambda _k: None)(
                get_user_model().USERNAME_FIELD
            )
            if isinstance(email, str) and is_locked_out(request, email):
                return lockout_response(request, email)
            raise

        # AXES_RESET_ON_SUCCESS only fires on Django's user_logged_in signal, which SimpleJWT
        # never sends — clear the failure count explicitly (accounts/lockout.py).
        reset_failures(request, request.data[get_user_model().USERNAME_FIELD])

        merge_session_cart_into_user_cart(request, serializer.user)
        merge_session_wishlist_into_user_wishlist(request, serializer.user)

        return Response(serializer.validated_data, status=status.HTTP_200_OK)


# ─── Current user  ←  NEW  ───────────────────────────────────────────────────


@schema.current_user
class CurrentUserView(APIView):
    """
    GET /api/auth/user/

    Returns the authenticated user's core fields.
    Called by AuthContext on every mount (token re-hydration) and
    immediately after login to populate the React user state.

    Response shape:
    {
        "id": 1,
        "email": "user@example.com",
        "type": 1,            ← AuthContext uses this for isAdmin check
        "is_verified": true,
        "is_active": true,
        "is_staff": false,
        "first_name": "Jane",
        "last_name": "Doe",
        "avatar_url": "http://…/media/profiles/jane.webp"
    }
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = CurrentUserSerializer(request.user, context={"request": request})
        return Response(serializer.data)


# ─── Profile ──────────────────────────────────────────────────────────────────


class ProfileView(generics.RetrieveUpdateAPIView):
    """
    GET  /api/auth/profile/   → return logged-in user's profile
    PATCH /api/auth/profile/  → update first_name, last_name, phone_number,
                                    order_updates, promotions, newsletter
    """

    serializer_class = ProfileSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "patch", "head", "options"]  # no PUT

    def get_object(self):
        return self.request.user.profile


# ─── Change password ──────────────────────────────────────────────────────────


@schema.change_password
class ChangePasswordView(APIView):
    """
    POST /api/auth/change-password/
    Body: { current_password, new_password, confirm_password }
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            {"detail": _("Password updated successfully.")},
            status=status.HTTP_200_OK,
        )


# ─── Password reset request ───────────────────────────────────────────────────


@schema.password_reset
class PasswordResetRequestView(APIView):
    """
    Body: { email }
    Always returns 200 to prevent user enumeration.
    """

    permission_classes = [AllowAny]
    # Tighter than the general anon rate — email-enumeration/spam is a
    # real abuse vector for this endpoint (Task 2.4.1.4).
    throttle_classes = [AuthSensitiveRateThrottle]

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.get_user()
        if user:
            _send_password_reset_email(user, request)

        return Response(
            {
                "detail": _(
                    "If an account with that email exists, a reset link has been sent."
                )
            },
            status=status.HTTP_200_OK,
        )


# ─── Password reset confirm ───────────────────────────────────────────────────


@schema.password_reset_confirm
class PasswordResetConfirmView(APIView):
    """
    Body: { uid, token, new_password, confirm_password }
    """

    permission_classes = [AllowAny]
    # Tighter than the general anon rate — same sensitive-endpoint
    # reasoning as PasswordResetRequestView above (Task 2.4.1.4);
    # guards against scripted token/uid guessing too.
    throttle_classes = [AuthSensitiveRateThrottle]

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            {"detail": _("Password has been reset successfully.")},
            status=status.HTTP_200_OK,
        )


# ─── OTP request ────────────────────────────────────────────────────────────────


@schema.otp_request
class OTPRequestView(APIView):
    """
    POST /api/auth/otp/request/
    Body: { phone_number }

    Requests a one-time code be sent to `phone_number`. Used for BOTH
    login and registration — the login-vs-register split happens at
    verify-time instead, not here (revealing whether a phone is
    registered at request-time would itself be a user-enumeration
    vector, same reasoning as PasswordResetRequestView above).

    Always returns a generic 200 response with no indication of whether
    the phone number is registered.
    """

    permission_classes = [AllowAny]
    # Deliberately combining both: setting throttle_classes here
    # REPLACES DEFAULT_THROTTLE_CLASSES for this view entirely — DRF
    # does not merge per-view throttle_classes with the global defaults.
    # PhoneOTPRequestThrottle alone caps requests PER PHONE NUMBER
    # (3/10min), but does not cap the total volume of requests a single
    # client can make by cycling through many different phone numbers
    # (each gets its own fresh 3-request allowance) — AnonRateThrottle
    # adds a general, IP-based backstop (the project-wide "anon" rate)
    # against that kind of high-volume enumeration/scanning.
    throttle_classes = [PhoneOTPRequestThrottle, AnonRateThrottle]

    def post(self, request):
        serializer = OTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone_number = serializer.validated_data["phone_number"]

        try:
            generate_otp(phone_number, purpose="login")
        except OTPCooldownError:
            return Response(
                {"detail": _("Please wait before requesting another code.")},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        except SMSDeliveryError:
            pass

        return Response(
            {"detail": _("Verification code sent.")},
            status=status.HTTP_200_OK,
        )


# ─── OTP verify ─────────────────────────────────────────────────────────────────


@schema.otp_verify
class OTPVerifyView(APIView):
    """
    POST /api/auth/otp/verify/
    Body: { phone_number, code }
    Returns: { access, refresh, is_new_user }
    """

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone_number = serializer.validated_data["phone_number"]
        code = serializer.validated_data["code"]

        try:
            verify_otp(phone_number, purpose="login", submitted_code=code)
        except OTPNotFoundError:
            return Response(
                {
                    "code": _(
                        "No pending verification code found for this number. "
                        "Please request a new one."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except OTPExpiredError:
            return Response(
                {"code": _("This code has expired. Please request a new one.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except OTPMaxAttemptsExceededError:
            return Response(
                {"code": _("Too many incorrect attempts. Please request a new code.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except OTPIncorrectCodeError:
            return Response(
                {"code": _("Incorrect code.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = User.objects.filter(phone_number=phone_number).first()
        is_new_user = user is None

        if is_new_user:
            user = User.objects.create_user(
                email=None,
                phone_number=phone_number,
                is_verified=True,
            )
        elif not user.is_verified:
            user.is_verified = True
            user.save(update_fields=["is_verified"])

        merge_session_cart_into_user_cart(request, user)
        merge_session_wishlist_into_user_wishlist(request, user)

        refresh = RefreshToken.for_user(user)
        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "is_new_user": is_new_user,
            },
            status=status.HTTP_201_CREATED if is_new_user else status.HTTP_200_OK,
        )


# ─── Newsletter (guest capture) ─────────────────────────────────────────────────


@schema.newsletter_subscribe
class NewsletterSubscribeView(APIView):
    """
    POST /api/auth/newsletter/subscribe/
    Body: { email }

    Captures newsletter interest from a visitor who may have no account.

    If the email already belongs to an account, that account's
    ``Profile.newsletter`` is switched on instead of creating a second,
    disconnected NewsletterSubscriber row. Otherwise a standalone subscriber
    row is created (or re-activated). Reconciliation with a later registration
    happens in RegisterView.

    Always answers with the same generic 200 whichever branch ran, so this
    endpoint cannot be used to learn whether an email is registered (same
    principle as PasswordResetRequestView and OTPRequestView).
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthSensitiveRateThrottle]

    def post(self, request):
        serializer = NewsletterSubscribeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].lower().strip()

        existing_user = User.objects.filter(email__iexact=email).first()
        if existing_user:
            profile = existing_user.profile
            profile.newsletter = True
            profile.save(update_fields=["newsletter"])
            return Response({"detail": _("Subscribed.")}, status=status.HTTP_200_OK)

        # get_or_create copes with two simultaneous first-time requests for the
        # same email (the unique constraint loses one, which then re-reads), so
        # a double-click cannot surface an IntegrityError as a 500.
        subscriber, created = NewsletterSubscriber.objects.get_or_create(
            email=email, defaults={"user": None}
        )
        if not created and subscriber.unsubscribed_at:
            subscriber.unsubscribed_at = None
            subscriber.save(update_fields=["unsubscribed_at"])
        return Response({"detail": _("Subscribed.")}, status=status.HTTP_200_OK)


@schema.newsletter_unsubscribe
class NewsletterUnsubscribeView(APIView):
    """
    POST /api/auth/newsletter/unsubscribe/
    Body: { email }

    Mirror of the subscribe view: ``Profile.newsletter = False`` for an email
    that belongs to an account, ``unsubscribed_at`` for a standalone
    subscriber. Same generic response whether or not anything matched.
    """

    permission_classes = [AllowAny]
    throttle_classes = [AuthSensitiveRateThrottle]

    def post(self, request):
        serializer = NewsletterSubscribeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].lower().strip()

        existing_user = User.objects.filter(email__iexact=email).first()
        if existing_user:
            profile = existing_user.profile
            profile.newsletter = False
            profile.save(update_fields=["newsletter"])

        # Also stamp any guest row for this email (including one linked to the
        # account at registration): the Profile is the live switch for an
        # account, but if the account is later deleted the row survives
        # (on_delete=SET_NULL) and must not turn back into an active
        # subscription.
        mark_unsubscribed(email)
        return Response({"detail": _("Unsubscribed.")}, status=status.HTTP_200_OK)
