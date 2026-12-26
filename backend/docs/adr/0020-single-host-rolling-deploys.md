# ADR 0020 — Single-host Docker Compose with rolling deploys

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 25 (Task 25.1.1.4; deploy jobs in 25.1.1.3) |
| **Scope** | compose files, `deploy/proxy/`, `scripts/rolling-deploy.sh`, `docs/deployment.md` |

---

## 1. Context

A shop of this size runs on one host, but deploys should not drop requests.

## 2. Decision

Docker Compose, **rolling restart of 2 backend replicas** behind an nginx proxy, with migrations run once
by the script before replicas are replaced.

**Migrations must work with the previous release** (expand/contract): old and new code run together.
`docs/deployment.md` also covers Celery messages, cached shapes and open browser tabs.

## 3. Alternatives considered

* **Blue-green:** instant switch-back, about double the resources.
* **Kubernetes:** more operational surface than one host justifies.

## 4. Consequences and tradeoffs

* No instant rollback, and applied migrations are not reverted.
* The host is a single point of failure.
* WebSockets drop during deploys and rely on client reconnection.
* Nothing automatically checks migration compatibility; the author and reviewer must.
