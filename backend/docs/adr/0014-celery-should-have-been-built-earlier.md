# ADR 0014 — Retrospective: pull cheap-early, expensive-late work forward

| | |
|---|---|
| **Status** | **Accepted** as a retrospective (2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 22 (Celery) and Epic 23 (security hardening); affected earlier work in Epics 4, 6, 11, 12 and 16 |
| **Scope** | Sequencing of the **next** project's backlog. No code in this project changes |

---

## 1. Context

The master backlog's own guidance flagged Celery infrastructure, and several Epic 23 security items, as
cheap to do early and expensive to retrofit, and worth pulling ahead of their numbered position. They were
built at their numbered position. (The backlog is not in this repository; this records the guidance as
relayed for this ADR, and the repository does not show the actual order of execution.)

Work numbered before Epic 22 that wanted a background worker includes stock alerts (Epic 4), payment
reconciliation (6.5.1.1), price-drop alerts (Epic 11), search logging (Epic 12, written as "via Celery
when available") and notification delivery (Epic 16).

## 2. Decision (guidance for the next project)

Order epics by **cost of delay**, not by feature grouping. In the first few epics, set up:

* a task queue, worker and scheduler, with one test convention for async side effects;
* content-based upload validation before the first upload endpoint;
* login lockout and rate limiting before the first public auth endpoint;
* a CSP in report-only mode while there are few third-party origins.

## 3. Alternatives considered

* **Build infrastructure when a feature first needs it:** avoids unused machinery, but here many features
  needed it before it was scheduled.
* **Follow epic numbers strictly:** predictable, and it ignores the backlog's own warning.

## 4. Consequences and tradeoffs

* Early infrastructure is carried before it pays off, and may be guessed slightly wrong.
* Late infrastructure costs placeholders, revisits of merged features, and audits of everything written
  without the control. ADR 0005 (CSP) and ADR 0006 (lockout) show retrofits having to discover what the
  existing system actually did.
