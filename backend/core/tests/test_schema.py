"""The OpenAPI schema must generate cleanly and match what the API really returns.

A clean generator run only proves that drf-spectacular understood the annotations.
Hand-written response shapes can still drift from the views, so the second test class
calls endpoints and validates each body against the documented schema, rejecting
fields the schema does not mention.
"""

import copy
import io
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from drf_spectacular.generators import SchemaGenerator
from jsonschema import Draft4Validator
from rest_framework.test import APIClient

from accounts.models import UserType
from order.tests.factories import make_user, make_variant
from payments.gateways.base import PaymentRequestResult
from shipping.models import ShippingCarrier, ShippingRate
from shop.models import Product


class SchemaGenerationTests(TestCase):
    def test_generates_without_errors_or_warnings(self):
        call_command(
            "spectacular", "--validate", "--fail-on-warn", stdout=io.StringIO()
        )


def _to_json_schema(node):
    """OpenAPI 3.0 to JSON Schema: translate ``nullable`` and close objects."""
    if isinstance(node, list):
        return [_to_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {k: _to_json_schema(v) for k, v in node.items() if k != "nullable"}
    if "properties" in out:
        out.setdefault("additionalProperties", False)
    return {"anyOf": [out, {"type": "null"}]} if node.get("nullable") else out


class ResponseConformanceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.schema = SchemaGenerator().get_schema(request=None, public=True)
        cls.components = _to_json_schema(copy.deepcopy(cls.schema["components"]))

    def setUp(self):
        self.client = APIClient()
        self.user = make_user()
        self.variant = make_variant(stock=10)

    def check(self, response, path, method="get", status=200):
        self.assertEqual(response.status_code, status, getattr(response, "data", None))
        operation = self.schema["paths"][path][method]
        content = operation["responses"][str(status)]["content"]["application/json"]
        root = {**_to_json_schema(content["schema"]), "components": self.components}
        errors = [
            f"{'/'.join(map(str, e.path))}: {e.message[:200]}"
            for e in Draft4Validator(root).iter_errors(response.json())
        ]
        self.assertEqual(errors, [], f"{method.upper()} {path}")
        return response.json()

    def test_catalogue(self):
        slug = self.variant.product.slug
        health = self.client.get("/api/health/")  # 503 without a Celery worker
        self.check(health, "/api/health/", status=health.status_code)
        self.check(self.client.get("/api/categories/"), "/api/categories/")
        self.check(self.client.get("/api/products/"), "/api/products/")
        self.check(self.client.get(f"/api/products/{slug}/"), "/api/products/{slug}/")
        self.check(
            self.client.get("/api/products/suggest/?q=shirt"), "/api/products/suggest/"
        )
        self.check(
            self.client.get("/api/products/facet-counts/"),
            "/api/products/facet-counts/",
        )

    def test_guest_cart(self):
        added = self.client.post(
            "/api/cart/", {"variant_id": self.variant.id}, format="json"
        )
        item = self.check(added, "/api/cart/", "post", 201)["items"][0]["id"]
        self.check(self.client.get("/api/cart/"), "/api/cart/")
        updated = self.client.patch(
            f"/api/cart/item/{item}/", {"quantity": 2}, format="json"
        )
        self.check(updated, "/api/cart/item/{item_id}/", "patch")
        self.check(self.client.delete("/api/cart/clear/"), "/api/cart/clear/", "delete")

    def test_checkout_and_payment(self):
        self.client.force_authenticate(self.user)
        carrier, _ = ShippingCarrier.objects.get_or_create(
            code="post", defaults={"display_name": "Post"}
        )
        rate = ShippingRate.objects.create(
            carrier=carrier, province="tehran", price=50_000, max_weight_g=1_000_000
        )
        self.client.post("/api/cart/", {"variant_id": self.variant.id}, format="json")
        quote = self.client.post(
            "/api/shipping/quote/",
            {"province": "tehran", "city": "Tehran"},
            format="json",
        )
        self.check(quote, "/api/shipping/quote/", "post")
        order = self.client.post(
            "/api/orders/",
            {
                "email": "buyer@example.com",
                "first_name": "A",
                "last_name": "B",
                "phone": "09120000000",
                "address": "Street 1",
                "city": "Tehran",
                "state": "tehran",
                "zip": "1234567890",
                "country": "IR",
                "shipping_carrier_id": carrier.id,
                "shipping_rate_id": rate.id,
            },
            format="json",
        )
        pk = self.check(order, "/api/orders/", "post", 201)["id"]
        self.check(self.client.get("/api/orders/"), "/api/orders/")
        self.check(self.client.get(f"/api/orders/{pk}/"), "/api/orders/{id}/")
        with patch("payments.views.get_payment_gateway") as gateway:
            gateway.return_value.request_payment.return_value = PaymentRequestResult(
                success=True, authority="A1", redirect_url="https://gateway.example/pay"
            )
            started = self.client.post(
                "/api/payments/initiate/", {"order_id": pk}, format="json"
            )
        self.check(started, "/api/payments/initiate/", "post")
        self.check(
            self.client.post(f"/api/orders/{pk}/reorder/"),
            "/api/orders/{id}/reorder/",
            "post",
        )
        for path in (
            "orders/",
            f"orders/{pk}/",
            "customer/payment-history/",
            "summary/",
            "profile/",
        ):
            documented = f"/api/dashboard/{path}".replace(f"/{pk}/", "/{id}/")
            self.check(self.client.get(f"/api/dashboard/{path}"), documented)
        self.check(self.client.get("/api/auth/user/"), "/api/auth/user/")

    def test_null_relations(self):
        """A product with no brand or category, and a variant with no colour."""
        product = self.variant.product
        Product.objects.filter(pk=product.pk).update(brand=None, category=None)
        self.check(self.client.get("/api/products/"), "/api/products/")
        self.check(
            self.client.get(f"/api/products/{product.slug}/"), "/api/products/{slug}/"
        )
        self.user.type = UserType.ADMIN
        self.user.save()
        self.client.force_authenticate(self.user)
        url = "/api/dashboard/admin/products/"
        self.check(self.client.get(url), url)

    def test_admin_reports(self):
        self.user.type = UserType.ADMIN
        self.user.is_staff = True
        self.user.save()
        self.client.force_authenticate(self.user)
        make_variant(product=self.variant.product, stock=0)
        make_variant(
            product=self.variant.product, stock=1, expiration_date="2020-01-01"
        )
        for path in (
            "overview/",
            "conversion-funnel/",
            "revenue-stats/",
            "top-products/",
            "top-variants/",
            "user-stats/",
            "product-stats/",
            "inventory/low-stock/",
            "inventory/out-of-stock/",
            "inventory/near-expiry/",
            "inventory/expired/",
            "promotions/coupon-usage/",
            "orders/",
            "users/",
            "products/",
        ):
            with self.subTest(path=path):
                url = f"/api/dashboard/admin/{path}"
                self.check(self.client.get(url), url)
