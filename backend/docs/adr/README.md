# Architecture Decision Records

Short, permanent records of decisions that are expensive to reverse or that many files
depend on. One file per decision: `NNNN-short-title.md` (zero-padded, never renumbered).

**Statuses:** `Proposed` (written, awaiting review) -> `Accepted` (implement it verbatim)
-> optionally `Superseded by NNNN`. An accepted ADR is not edited to change the decision;
write a new ADR that supersedes it. Typo/clarification fixes are fine.

**Sections used:** Context, Decision, Invariants, Alternatives considered, Consequences,
Open questions, and — for decisions that drive a migration — an explicit checklist of
everything affected, so the implementing task does not rediscover scope mid-flight.

| # | Title | Status | Summary |
|---|-------|--------|---------|
| [0001](0001-currency-storage.md) | Currency storage: whole-Toman amounts held as integer Rial | Accepted | Money is integer Rial; shown as Toman |
| [0002](0002-slug-strategy.md) | Slug strategy: Latin-script slugs for Persian-named catalog and blog content | Proposed | ASCII Latin slugs transliterated from Persian names |
| [0003](0003-hreflang-deferred.md) | hreflang: self-reference only; multi-language support deferred | Accepted | `fa-ir` and `x-default` self-references only |
| [0004](0004-robots-txt-build-time.md) | robots.txt: generated at build time, blocked unless explicitly opted in | Accepted | `robots.txt` built at build time, blocked unless opted in |
| [0005](0005-content-security-policy.md) | Content-Security-Policy: Django pages via django-csp, storefront via nginx | Accepted (report-only) | CSP for Django and nginx, report-only |
| [0006](0006-account-lockout.md) | Account lockout (django-axes), scoped to password login | Accepted | 5 failed password logins lock the account for 1 hour |
| [0007](0007-admin-ip-allowlist.md) | Admin access restriction by network origin (IP allowlist), off by default | Accepted | Optional IP allowlist for admin, off by default |
| [0008](0008-guest-cart-and-session-strategy.md) | Guest carts and sessions | Accepted | Guest carts keyed by session, merged on login; checkout still needs an account |
| [0009](0009-payment-gateway-abstraction.md) | Payment gateway abstraction | Accepted | Swappable gateways; `PENDING` orders reserve stock until payment is verified (has known gaps) |
| [0010](0010-notification-channel-architecture.md) | Notification architecture | Accepted | Event notifications go through a `notify()` that never raises |
| [0011](0011-coupon-restriction-and-guest-exclusion.md) | Coupon rules | Accepted | Coupons need login; validation takes the whole cart |
| [0012](0012-redis-multi-tenancy-allocation.md) | Redis allocation | Accepted | Which Redis DB index each subsystem uses, and what that does not isolate |
| [0013](0013-analytics-tool-selection.md) | Analytics tool | Accepted | Self-hosted Plausible, because Google services are unreliable for this audience |
| [0014](0014-celery-should-have-been-built-earlier.md) | Infrastructure sequencing | Accepted (retrospective) | Retrospective: build queue and security foundations early |
| [0015](0015-frontend-refactor-deferred-to-epic-29.md) | Frontend refactor timing | Accepted (retrospective) | Retrospective: the cost of adopting frontend tooling last |
| [0016](0016-product-variant-purchasable-unit.md) | ProductVariant | Accepted | Price and stock live on `ProductVariant` |
| [0017](0017-order-integrity.md) | Order integrity | Accepted | Server-side totals, row locks, one status state machine |
| [0018](0018-search-postgres-full-text.md) | Search | Accepted | Postgres full-text search with Persian normalisation |
| [0019](0019-jalali-display-gregorian-storage.md) | Jalali calendar | Accepted | Jalali for display only; store Gregorian UTC |
| [0020](0020-single-host-rolling-deploys.md) | Deployment | Accepted | Rolling deploys on one host; migrations must be backward-compatible |

0008 to 0020 were written on 2026-12-24, after the decisions they record. Their dates are the date of writing.
