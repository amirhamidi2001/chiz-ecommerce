# ADR 0019 — Jalali calendar is display-only; storage stays Gregorian UTC

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 14 (Tasks 14.2.1.1 to 14.2.1.4; `TIME_ZONE` in 14.1.1.2) |
| **Scope** | `core/jalali.py`, `frontend/src/utils/jalali*.js`, `JalaliDatePicker.jsx` |

---

## 1. Context

Customers and staff read Solar Hijri dates. Scheduling, filtering and integrations work in Gregorian time.

## 2. Decision

* Models use ordinary `DateTimeField`s in UTC. No Jalali field types.
* Convert at display, **to `Asia/Tehran` first**, then to Jalali.
* The SPA's picker shows Jalali but emits Gregorian values. Django admin shows Jalali as read-only columns.
* Backend and frontend test against the same known date pairs.

## 3. Alternatives considered

* **Jalali model fields:** complicates queries, APIs and migrations.
* **`jalaliday` plugin:** dropped in 14.2.1.4; it was a day off for 1 January to 29 February of
  Gregorian leap years.

## 4. Consequences and tradeoffs

* Two implementations of the calendar conversion must agree.
* Converting before applying the Tehran offset gives the wrong day near midnight.
* Django admin editing remains Gregorian.
