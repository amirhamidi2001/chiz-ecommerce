# ADR 0018 — Search: PostgreSQL full-text search with Persian normalisation

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 12 (including Task 12.1.1.2) |
| **Scope** | `shop/search.py`, `shop/text_utils.py`, `Product.search_vector` |

---

## 1. Context

The catalogue is mainly Persian. Text typed with Arabic letter variants or different zero-width characters
must match, and PostgreSQL is already there.

## 2. Decision

* A weighted `search_vector` column with a GIN index, using the **`simple`** configuration (no
  language-specific stemming).
* Stored text and queries pass through the same `normalize_persian_text()`.
* Relevance is the default order while searching; an explicit `ordering` wins.

## 3. Alternatives considered

* **Elasticsearch or similar:** better analysis, plus another service to run and keep in sync.
* **`icontains` only:** no ranking, and slower as the catalogue grows.

## 4. Consequences and tradeoffs

* No stemming or typo tolerance. Zero-result search logs are the evidence for revisiting.
* Normalisation is lossy (ZWNJ is removed from stored text); slugs must read the raw name (ADR 0002).
* The vector is maintained by `save()` and signals. Bulk `update()` bypasses it, so run
  `manage.py rebuild_search_vectors` afterwards.
