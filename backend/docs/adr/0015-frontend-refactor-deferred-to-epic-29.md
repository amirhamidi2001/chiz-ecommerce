# ADR 0015 — Retrospective: code splitting, TanStack Query and form libraries arrived last

| | |
|---|---|
| **Status** | **Accepted** as a retrospective (2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 29 (Tasks 29.1.1.x splitting, 29.1.2.x TanStack Query, 29.1.3.x react-hook-form and zod) |
| **Scope** | `frontend/` |

---

## 1. Context

Epics 1 to 28 built the frontend with static route imports, hand-written `useEffect` fetching and manual
form state. The backlog placed all three fixes in Epic 29. **I found no written rationale in the repository
for not making them foundational,** so none is claimed here.

The cost was real. Epic 29 had to migrate existing code instead of setting conventions on a clean slate:
every route import, the cart context and its manual refetches, order history, and the checkout and login
forms with their validation rules re-expressed as schemas. By Epic 15 the production bundle was a single
883 kB (220 kB gzip) file.

## 2. Decision

Do the adoption in Epic 29, incrementally, highest-value code first:

* `React.lazy` routes and explicit chunk groups (`admin`, `vendor`, `forms`);
* TanStack Query with a central key factory (`queries/queryKeys.js`);
* react-hook-form and zod for `Checkout.jsx` and `Login.jsx`.

**New code uses these.** For the next project, choose all three in the first frontend epic.

## 3. Alternatives considered

* **Adopt from Epic 1:** no migration and consistent patterns, at the price of choosing before the app's
  needs were visible.
* **Never adopt:** no migration, permanent bundle and state-handling costs.

## 4. Consequences and tradeoffs

**The migration is partial,** so two patterns coexist:

* TanStack Query is used by the cart and auth contexts, order history, wishlist, product and category
  pages. Admin pages, settings, contact and several auth pages still fetch or submit by hand.
* Only Checkout and Login use react-hook-form.
* Migrate the rest when a file is next changed substantially.
* `scripts/check-bundle.mjs` guards the admin/storefront split. Its CI step is delivered in
  `.github/ci-additions.yml` as non-blocking.
