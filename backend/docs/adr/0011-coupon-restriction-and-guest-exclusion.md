# ADR 0011 — Coupons: authenticated-only, validated against the whole cart

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 9 (Tasks 9.1.1.3 to 9.1.1.6) |
| **Scope** | `promotions/`, `cart/views.py`, `order/serializers.py` |

---

## 1. Context

Coupons have a global limit (`max_uses`), a per-user limit (`uses_per_user`) and optional category and
product restrictions.

## 2. Decision

* **Redemption requires a logged-in user.** `uses_per_user` cannot be enforced against a session: a new
  browser or cleared cookie resets it. A limit that is bypassable by design was not worth shipping.
* `validate_coupon()` checks authentication **first**, so a guest gets the same answer for every code and
  cannot discover which codes exist.
* **It takes the cart, not a subtotal:** `validate_coupon(code, user, cart, *, lines=None)`. Restrictions
  decide which lines are eligible, and the discount and `min_order_amount` apply to the eligible subtotal
  only. A bare number cannot answer which items it came from.
* Category matching is exact. Sub-categories must be selected explicitly.
* Applying to a cart is a pre-check, not a reservation. Checkout locks the coupon row, re-validates with
  the same priced snapshot as the order (`lines`), and records the redemption with the order.
* Cancellation or payment failure deletes the redemption, returning the use.

## 3. Alternatives considered

* **Guests allowed, only `max_uses` applied to them:** rejected; it makes the per-user limit optional.
* **Keep a subtotal argument and filter in the caller:** eligibility logic would be duplicated at each call.

## 4. Consequences and tradeoffs

* Guests must log in to use a code, a conversion cost accepted for enforceability. The cart merge
  (ADR 0008) keeps their items.
* `CouponRedemption.user` is nullable only so deleting an account keeps usage history. It does not mean guest.
* Any new limit that depends on identity inherits the authenticated-only rule.
