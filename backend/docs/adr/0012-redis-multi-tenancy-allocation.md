# ADR 0012 — One Redis instance, one logical database per subsystem

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 21 (allocation scheme; cache and sessions), Epic 22 (Celery) |
| **Scope** | `core/settings/base.py`, the three compose files |

---

## 1. Context

Channels, Celery, the Django cache and sessions all want Redis. This is a single-host deployment, and
four instances would mean four services to configure, monitor and pay memory overhead for.

## 2. Decision

| DB | Use | Setting |
|---|---|---|
| 0 | Django Channels (chat, notifications) | `REDIS_DB_CHANNELS` |
| 1 | Celery broker and results | `REDIS_DB_CELERY` |
| 2 | Django cache (lists, category tree, throttles, alert counters) | `REDIS_DB_CACHE` |
| 3 | Sessions | `REDIS_DB_SESSIONS` |

A new use of Redis takes a new index and is added to the comment block in `base.py`.
Sessions use `cached_db`: PostgreSQL remains the durable copy and Redis is a read-through layer.

## 3. Alternatives considered

* **Separate instances:** real isolation of memory, eviction and restarts; more operations than the scale
  justifies today.
* **One database with key prefixes:** prefixes avoid collisions, but `FLUSHDB` on the cache would take the
  queue and sessions with it.

## 4. Consequences and tradeoffs

* Separate indexes isolate **key names, inspection and `FLUSHDB`**. They do **not** isolate memory,
  eviction, CPU, persistence or downtime: `maxmemory` and its policy are instance-wide.
* The comment in `base.py` suggests separate DBs protect sessions from eviction. They do not. Sessions are
  safe because of the `cached_db` database fallback.
* The compose files set no `maxmemory` or eviction policy. If a cap with `allkeys-*` eviction is ever
  added, queued Celery messages become evictable. That is the point to split the broker out.
* No persistence is configured explicitly for Redis; do not treat queued tasks as durable.
