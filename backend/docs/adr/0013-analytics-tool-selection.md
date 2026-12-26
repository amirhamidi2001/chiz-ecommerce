# ADR 0013 — Analytics: self-hosted Plausible, not Google Analytics

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 27 (Tasks 27.1.1.1 and 27.1.1.2) |
| **Scope** | `frontend/src/utils/analytics.js`, Plausible services in the compose files, `docs/analytics.md` |

---

## 1. Context

The audience is in Iran, where **access to Google services is not dependable**. Analytics that visitors'
browsers often cannot reach undercounts traffic, and does so unevenly, so the numbers mislead rather than
just shrink. This is a risk judgement, not a measurement.

## 2. Decision

Use **Plausible Community Edition, self-hosted**, with events sent to the site's own origin
(`/stats/api/event`) and all calls going through `utils/analytics.js`.

**Do not "simplify" this to GA4.** A hosted Google tag looks like less to operate, but for this audience it
would be a regression. Revisit only with evidence that Google endpoints are reliably reachable for these
customers.

## 3. Alternatives considered

| Option | Verdict |
|---|---|
| GA4 | Rejected: reachability as above; also cookies and third-party data transfer |
| Matomo | Rejected: heavier to run, and self-hosted funnel reports are a paid plugin |

## 4. Consequences and tradeoffs

* The team operates Plausible with its own PostgreSQL and ClickHouse (about 2 GB of spare RAM).
* Community Edition has no funnel reports or revenue goals. If those become requirements, revisit the
  tool, keeping the reachability constraint.
* `purchase` is counted in the browser; the order database is the record of revenue.
* Money is sent as integer Rial (ADR 0001).
