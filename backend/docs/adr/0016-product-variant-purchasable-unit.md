# ADR 0016 — The purchasable unit is ProductVariant, not Product

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 3 (Phases 3.1 and 3.2) |
| **Scope** | `shop/`, `cart/`, `order/`, `dashboard/` |

---

## 1. Context

Cosmetics are sold as shades, sizes and formulations, each with its own price, stock and SKU. A single
price and stock on `Product` cannot express that.

## 2. Decision

* `ProductVariant` carries price, stock, SKU, barcode and active state. `Product` is the catalogue page.
* Cart items, stock locking, order items and cancellation restoration all reference the variant.
* `OrderItem` snapshots name, SKU, attributes and unit price, so history does not change with the catalogue.
* The move was done as multi-step migrations, not a single switch.

## 3. Alternatives considered

* **One `Product` row per shade or size:** duplicates content, reviews and URLs.
* **Attributes as JSON on `Product`:** no row to lock for stock, and no database constraints.

## 4. Consequences and tradeoffs

* Anything that goes from a `Product` to a purchase must choose a variant (wishlist "move to cart" asks
  when several are purchasable).
* `Product.price` and `Product.stock` still exist as legacy fields, and I found no code keeping them in sync.
* **Known gap:** the storefront list's `min_price`/`max_price` filters and price ordering still use
  `Product.price`, so they can disagree with the variant prices customers pay. The admin export and bulk
  price update already use variant prices.
