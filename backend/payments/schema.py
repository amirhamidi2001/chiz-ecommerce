from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import serializers

from core.schema import VALIDATION_ERROR, error, query

from .serializers import PaymentInitiateSerializer


class PaymentRedirectSerializer(serializers.Serializer):
    redirect_url = serializers.URLField()


initiate = extend_schema_view(
    post=extend_schema(
        summary="Start paying for a pending order",
        description=(
            "Tries the active gateway, then the configured fallbacks. Send the customer's "
            "browser to `redirect_url`."
        ),
        request=PaymentInitiateSerializer,
        responses={
            200: PaymentRedirectSerializer,
            400: error("Order is not payable, or the request is invalid."),
            404: VALIDATION_ERROR,
            502: error("Every configured gateway failed."),
        },
    )
)

callback = extend_schema_view(
    get=extend_schema(
        summary="Gateway callback (browser redirect)",
        description=(
            "Called by the payment gateway through the customer's browser, not by API clients. "
            "Verifies the payment with the gateway and always answers with a redirect to the "
            "storefront: the order confirmation page, or `/checkout/failed?reason=` "
            "`cancelled`, `verification_failed`, `already_failed` or `unknown_transaction`. "
            "Which query parameters arrive depends on the gateway; none is proof of payment."
        ),
        auth=[],
        parameters=[
            query("Authority", "ZarinPal transaction reference."),
            query("Status", "ZarinPal: `NOK` means not completed."),
            query("trackId", "Zibal transaction reference."),
            query("success", "Zibal outcome flag."),
            query("id", "IDPay transaction id."),
            query("order_id", "IDPay order reference."),
            query("status", "IDPay status code (Zibal also sends a status)."),
        ],
        responses={302: OpenApiResponse(description="Redirect to the storefront.")},
    )
)
