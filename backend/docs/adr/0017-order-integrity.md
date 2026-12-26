# ADR 0017 — Order totals and stock are decided on the server, under row locks

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 1 (Tasks 1.1.1.x: atomic creation, `PricingService`, concurrency tests); extended by Epics 3, 8 and 9 |
| **Scope** | `order/`, `promotions/`, `payments/` |

---

## 1. Context

Early code let the client influence the discount, and concurrent checkouts could oversell.

## 2. Decision

* The client never supplies prices, discounts or totals. `PricingService` computes them.
* Order creation is one `transaction.atomic()` block that locks variant rows with
  `select_for_update(of=("self",))`, then the coupon row. **Lock order is variants, then coupon.**
* Status changes follow `order/services/state_machine.py`; cancellation goes through `cancel_order()`,
  which is idempotent and restores stock once. Stock changes are logged as `StockMovement`.
* Concurrency is tested with `TransactionTestCase` and real threads on PostgreSQL.

## 3. Alternatives considered

* **Optimistic checks without locks:** two buyers can both pass the stock check.
* **Trust client totals and check later:** a price-manipulation hole.

## 4. Consequences and tradeoffs

* Checkouts for the same variant serialize.
* The concurrency tests need PostgreSQL; SQLite would not prove anything.
* New paths that change stock or status must use these services. Payment finalization writes status
  directly and has the gap listed in ADR 0009.
