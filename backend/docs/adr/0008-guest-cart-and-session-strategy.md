# ADR 0008 — Guest carts: session-keyed, exactly one owner, merged on login

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 5 (Task 5.1.1.x; address and checkout follow-ups in 5.2.1.x). Sessions moved to `cached_db` in Epic 21 |
| **Scope** | `cart/`, login/registration/OTP views in `accounts/views.py`, `frontend/src/services/api.js` |

---

## 1. Context

Requiring an account before the first "add to cart" puts a sign-up wall at the point of lowest
commitment. The API authenticates with JWT, which says nothing about a visitor who has not logged in.

## 2. Decision

* A `Cart` is owned by **either** a `user` **or** a Django `session_key`, never both and never neither.
  The database enforces it (`cart_has_exactly_one_owner`). Both columns are unique.
* `cart.views.get_or_create_cart()` is the one resolver. It creates a session on demand, and item
  endpoints look items up inside the resolved cart, so one visitor cannot address another's items.
* The SPA sends `withCredentials: true` so the session cookie travels with API calls.
* **Merge on authentication:** password login, OTP login and registration all call
  `merge_session_cart_into_user_cart()`. Quantities of the same variant are summed, the guest cart is
  deleted, and funnel history (`CartAddEvent`) moves to the user's cart.
* **The guest scope ends at the cart.** Order creation and payment require authentication
  (`IsAuthenticated`), and `/checkout` is a protected route. This is guest *carts*, not guest checkout.

## 3. Alternatives considered

* **Require login to use a cart:** simpler schema, rejected for the friction above.
* **Cart in `localStorage`:** no server row, but prices, stock and coupons would be reconciled in the
  browser and a second merge protocol would be needed. (Recently-viewed, Epic 13, does use
  `localStorage`; nothing financial depends on it.)

## 4. Consequences and tradeoffs

* The cart depends on a cookie alongside JWT. Production sets `SESSION_COOKIE_SAMESITE = "Strict"`,
  which works because SPA and API share an origin. Moving the API to another *site* would break guest carts.
* Guest cart lifetime follows the session (`SESSION_COOKIE_AGE`, 2 weeks). I found no job that deletes
  orphaned guest carts or expired sessions, so rows accumulate.
* The merge sums quantities without checking stock. Checkout re-validates stock under lock, so this
  cannot oversell, but the cart can show a quantity that checkout will reject.
* Every new authentication entry point must call the merge function, or guest items appear to vanish.
* Some code (payment success, notifications) handles `order.user is None`. That is not reachable through
  the order API today. Adding guest checkout needs a new decision, not just a permission change:
  payment initiation is scoped to `request.user`, and success does not clear a session cart.
