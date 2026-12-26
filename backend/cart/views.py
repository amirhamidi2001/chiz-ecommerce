from django.utils.translation import gettext as _
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from promotions.services import validate_coupon
from shop.models import ProductVariant

from . import schema
from .models import Cart, CartItem
from .serializers import CartApplyCouponSerializer, CartItemSerializer, CartSerializer
from .services import record_cart_add


def get_or_create_cart(request):
    """
    Resolve the cart for this request: the authenticated user's cart if
    logged in, otherwise a session-based anonymous cart.
    """
    if request.user.is_authenticated:
        cart, _created = Cart.objects.get_or_create(user=request.user)
        return cart

    if not request.session.session_key:
        request.session.create()
    session_key = request.session.session_key
    cart, _created = Cart.objects.get_or_create(session_key=session_key)
    return cart


@schema.cart
class CartView(APIView):
    """
    GET  /api/cart/        → return the requesting user's (or anonymous
                              session's) cart
    POST /api/cart/        → add a variant to the cart (or increment qty)
    DELETE /api/cart/clear/ → empty the entire cart
    """

    permission_classes = [AllowAny]

    # ── GET: retrieve full cart ───────────────────────────────────────────────
    def get(self, request):
        cart = get_or_create_cart(request)
        serializer = CartSerializer(cart, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    # ── POST: add item (or bump quantity) ────────────────────────────────────
    def post(self, request):
        variant_id = request.data.get("variant_id")
        quantity = int(request.data.get("quantity", 1))

        if not variant_id:
            return Response(
                {"variant_id": _("This field is required.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate via serializer
        serializer = CartItemSerializer(
            data={"variant_id": variant_id, "quantity": quantity},
            context={"request": request},
        )
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        cart = get_or_create_cart(request)

        try:
            variant = ProductVariant.objects.get(pk=variant_id)
        except ProductVariant.DoesNotExist:
            return Response(
                {"variant_id": _("Product variant not found.")},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Upsert: increment if already in cart, otherwise create
        cart_item, created = CartItem.objects.get_or_create(
            cart=cart,
            variant=variant,
            defaults={"quantity": quantity},
        )
        if not created:
            cart_item.quantity += quantity
            cart_item.save()
        else:
            # A NEW line is genuinely new product interest, so a fresh
            # abandonment may be messaged again; a mere quantity bump on an
            # existing line is the same cart and must not re-arm the
            # notification (cart.tasks.send_abandoned_cart_recovery_...).
            Cart.objects.filter(pk=cart.pk).update(abandonment_notified_at=None)
        record_cart_add(cart)

        cart.refresh_from_db()
        response_serializer = CartSerializer(cart, context={"request": request})
        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


@schema.cart_item
class CartItemView(APIView):
    """
    PUT/PATCH /api/cart/item/<item_id>/  → update quantity of a specific item
    DELETE    /api/cart/item/<item_id>/  → remove a specific item from the cart
    """

    permission_classes = [AllowAny]

    def _get_item(self, request, item_id):
        """
        Helper: fetch a CartItem that belongs to the requesting cart.
        Resolves the requesting cart first via get_or_create_cart(request)
        rather than filtering CartItem by cart__user=request.user directly
        — the latter only works for authenticated users and would either
        match nothing or (worse) ambiguously match cart__user=None rows
        across DIFFERENT anonymous sessions for an AnonymousUser. Scoping
        to one resolved cart's own pk is correct for both auth states and
        is a single clear lookup rather than a cross-table filter.
        """
        cart = get_or_create_cart(request)
        try:
            return CartItem.objects.select_related("cart").get(pk=item_id, cart=cart)
        except CartItem.DoesNotExist:
            return None

    # ── PUT / PATCH: update quantity ─────────────────────────────────────────
    def put(self, request, item_id):
        return self._update(request, item_id)

    def patch(self, request, item_id):
        return self._update(request, item_id)

    def _update(self, request, item_id):
        item = self._get_item(request, item_id)
        if not item:
            return Response(
                {"detail": _("Cart item not found.")},
                status=status.HTTP_404_NOT_FOUND,
            )

        quantity = request.data.get("quantity")
        if quantity is None:
            return Response(
                {"quantity": _("This field is required.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            quantity = int(quantity)
        except (TypeError, ValueError):
            return Response(
                {"quantity": _("Must be a valid integer.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if quantity < 1:
            return Response(
                {"quantity": _("Quantity must be at least 1.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        item.quantity = quantity
        item.save()

        cart_serializer = CartSerializer(item.cart, context={"request": request})
        return Response(cart_serializer.data, status=status.HTTP_200_OK)

    # ── DELETE: remove single item ───────────────────────────────────────────
    def delete(self, request, item_id):
        item = self._get_item(request, item_id)
        if not item:
            return Response(
                {"detail": _("Cart item not found.")},
                status=status.HTTP_404_NOT_FOUND,
            )

        cart = item.cart
        item.delete()

        cart_serializer = CartSerializer(cart, context={"request": request})
        return Response(cart_serializer.data, status=status.HTTP_200_OK)


@schema.cart_clear
class CartClearView(APIView):
    """
    DELETE /api/cart/clear/ → delete all items from the requesting cart
    """

    permission_classes = [AllowAny]

    def delete(self, request):
        cart = get_or_create_cart(request)
        cart.clear()
        cart_serializer = CartSerializer(cart, context={"request": request})
        return Response(cart_serializer.data, status=status.HTTP_200_OK)


@schema.apply_coupon
class CartApplyCouponView(APIView):
    """
    POST   /api/cart/apply-coupon/ {"code": "..."} → attach a coupon to the
                                     requesting cart, if it validates now
    DELETE /api/cart/apply-coupon/               → detach any coupon

    AllowAny only so a guest gets the proper "please log in" 400 from
    validate_coupon() rather than a bare 401: coupons are authenticated-only
    (decision on CouponRedemption, Task 9.1.1.3), so a guest cart can never
    hold one.

    Applying is a convenience pre-check, not a reservation: nothing is
    recorded against the coupon's usage limits here, and checkout
    re-validates authoritatively (Task 9.1.1.5).
    """

    permission_classes = [AllowAny]

    def post(self, request):
        serializer = CartApplyCouponSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cart = get_or_create_cart(request)
        result = validate_coupon(serializer.validated_data["code"], request.user, cart)
        if not result.valid:
            # List form, matching the {"coupon": ["..."]} shape checkout
            # returns for the same failures.
            return Response(
                {"coupon": [result.error]}, status=status.HTTP_400_BAD_REQUEST
            )
        cart.coupon = result.coupon
        cart.save(update_fields=["coupon", "updated_at"])
        return Response(
            {
                "code": result.coupon.code,
                "discount_amount": result.discount_amount,
            },
            status=status.HTTP_200_OK,
        )

    def delete(self, request):
        cart = get_or_create_cart(request)
        cart.coupon = None
        cart.save(update_fields=["coupon", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)
