# ADR 0009 — Payment gateways behind one interface; orders are PENDING until verified

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 6 (Tasks 6.1.1.x, 6.2.1.x, 6.3.1.x, 6.4.1.2, 6.5.1.1) |
| **Scope** | `payments/`, `order/serializers.py`, `order/services/{stock,cancellation,coupon}.py` |

---

## 1. Context

Iranian gateways (ZarinPal, Zibal, IDPay) differ in callback parameters and response codes, and any one
of them can be down. Payment happens on the gateway's page, so the customer may never come back.

## 2. Decision

* **One interface.** `PaymentGateway` (ABC) defines `request_payment`, `verify_payment` and
  `extract_callback_params`, with dataclass results. `get_payment_gateway(name)` resolves a class from
  `settings.PAYMENT_GATEWAY_CLASSES`. Views never import a concrete gateway.
* It is a **dict of names**, not one dotted path as for SMS, because several gateways are live at once:
  the admin picks the active one and a fallback order in `PaymentGatewayConfig` without a redeploy.
* **Orders are created `PENDING`,** not `PROCESSING`. Only a verified payment moves them to `PROCESSING`.
* **Stock is reserved at order creation.** A failed or cancelled payment cancels the order and releases
  stock and any coupon use.
* **The cart survives until confirmed success,** so a failed payment can be retried.
* **One finalizer.** `process_verification_result()` locks the transaction row and applies a result once.
  The callback view and the Celery reconciliation task both use it. The gateway call happens before the
  lock is taken.

## 3. Alternatives considered

* **Call one gateway SDK from the views:** less code, no fallback, and gateway quirks spread into views.
* **Create the order only after payment:** nothing reserves stock while the customer is paying, so a paid
  order could turn out to be unfulfillable.
* **Create as `PROCESSING`:** an unpaid order would look ready to ship.

## 4. Consequences and tradeoffs

* Unpaid orders hold stock. The reconciliation task is what bounds how long.
* Anything listing "real" orders must treat `PENDING` as unpaid.

### Known gaps (found by reading the code on 2026-12-24, not reproduced by a test)

1. **An unreachable gateway is treated as a failed payment.** A verify call that gets no response
   (`raw_response is None`) still finalizes the transaction as `FAILED`, in both the callback and
   reconciliation. A customer who paid during a gateway outage gets a cancelled order, released stock and
   no retry. It should probably stay `PENDING`.
2. **Success does not check the order status.** `finalize_transaction_success()` sets `PROCESSING` even if
   the order was cancelled meanwhile (by the customer, or by another failed transaction on the same
   order). Stock has already been released and is not re-reserved, so this can oversell.
3. **An order with no transaction is never reconciled.** If initiation fails on every gateway, or the
   customer never starts payment, the order stays `PENDING` and keeps its stock.
