"""
Single source of truth for the CURRENT checkout request contract, shared by
every end-to-end checkout integration suite in this package
(test_checkout_integration.py [ZarinPal], ..._idpay.py, ..._zibal.py and
test_checkout_integration_full_contract.py).

WHY THIS MODULE EXISTS
Each gateway suite used to carry its own copy of the checkout payload. Epic 7
(Task 7.1.1.4) then made `shipping_carrier_id`/`shipping_rate_id` required,
and every copy had to be patched separately — exactly the kind of drift that
lets a fixture go stale silently. The payload now lives here once, shaped like
what the real client (frontend/src/pages/Checkout.jsx) actually sends:

  * contact:  email, billing_same, notes
  * address:  EITHER `address_id` (a saved Address — Epic 5 Task 5.2.1.3) OR the
              full manual field set (+ `save_address`); never a mix by default
  * shipping: shipping_carrier_id + shipping_rate_id (Epic 7, required)
  * coupon:   NOT in the payload — a coupon is attached to the cart beforehand
              via POST /api/cart/apply-coupon/ (Epic 9 Task 9.1.1.6)
  * payment:  `payment_method` / `card_last_four` are gone from the real
              payload (Task 6.4.1.1); the gateway collects payment details

MONEY (Epic 14, ADR 0001): every amount is an integer number of Rial. Expected
values in tests are written as literal integers, derived by hand from the
constants below, so a bug in the pricing code cannot hide behind an assertion
that recomputes the same formula.
"""

from order.tests.factories import SHIPPING_COST, make_shipping_rate

ORDERS_URL = "/api/orders/"
INITIATE_URL = "/api/payments/initiate/"
CART_URL = "/api/cart/"
APPLY_COUPON_URL = "/api/cart/apply-coupon/"

# ── Reference pricing used by the standard fixture cart ──────────────────────
# 2 x a 500,000-Rial variant, shipped by the default factory rate, 10% tax.
UNIT_PRICE = 500_000
QUANTITY = 2
SUBTOTAL = 1_000_000  # 2 x 500,000
SHIPPING = SHIPPING_COST  # 99,900 (factory default rate)
TAX = 100_000  # 10% of SUBTOTAL; tax is on items only, not shipping
TOTAL = 1_199_900  # SUBTOTAL + SHIPPING + TAX

# What a manual-fields checkout looks like for a customer in Tehran.
MANUAL_ADDRESS = {
    "first_name": "Sara",
    "last_name": "Ahmadi",
    "phone": "09123456789",
    "address": "Valiasr St, No. 42",
    "apartment": "Unit 3",
    "city": "Tehran",
    "state": "tehran",
    "zip": "1234567890",
    "country": "IR",
}

CONTACT_EMAIL = "sara@example.com"


def checkout_payload(*, rate=None, address_id=None, **overrides):
    """
    Build a complete, current-contract checkout payload.

    rate        a ShippingRate to select; defaults to the factory's standard
                "tehran" rate (get-or-create, so repeated calls reuse rows).
    address_id  when given, the payload uses the saved-address shape and omits
                every manual address field (as the real client does).
    overrides   merged last, so a test can add/replace/override any key —
                including re-adding manual fields next to an address_id to
                test precedence.
    """
    if rate is None:
        rate = make_shipping_rate(province="tehran")

    payload = {
        "email": CONTACT_EMAIL,
        "billing_same": True,
        "notes": "",
        "shipping_carrier_id": rate.carrier_id,
        "shipping_rate_id": rate.id,
    }
    if address_id is not None:
        payload["address_id"] = address_id
    else:
        payload.update(MANUAL_ADDRESS)
        payload["save_address"] = False

    payload.update(overrides)
    return payload
