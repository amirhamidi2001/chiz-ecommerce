# Deploying without downtime

    scripts/rolling-deploy.sh staging        # or: prod

## Strategy
Rolling restart of 2 backend replicas behind an nginx `proxy` service. Blue-green with two
full stacks was not chosen: it needs about double the resources and more moving parts than a
single-host shop of this size justifies. There is therefore no instant switch-back.

## What the script does
1. Takes a lock, builds the images, runs `migrate` + `collectstatic` once.
2. Lists the old replicas in the proxy by container name, so nothing else gets traffic.
3. Starts one new replica and waits for `/api/health/ready/` (database and Redis).
4. After the first one passes, updates the Celery worker and beat.
5. Puts the new replica in the proxy, takes one old replica out, waits `DRAIN_SECONDS`
   (30), then stops it. Daphne cuts open requests when stopped, so the wait matters.
6. Repeats, checks that only new replicas exist, then routes by service name again.
7. Replaces the frontend the same way, switching straight from old to new.

If a new replica never becomes healthy it is removed and the script exits non-zero.
**Already applied migrations are not reverted**, and if the failure is on the second
replica, one old and one new keep serving until you deploy a fix or revert.

## OLD AND NEW CODE RUN AT THE SAME TIME
This lasts from the migration until the last old replica stops (about a minute or more).
The script does not check any of the following. Whoever merges must.

* **Migrations must work with the previous code.** Use expand/contract: add (nullable or
  with a database default) in one release; remove, rename or tighten only in a later one,
  once no running code depends on the old shape. A Django `default=` alone is not a
  database default: old code inserting rows will fail on a new NOT NULL column.
* **Celery tasks:** new workers must accept messages queued by old code.
* **Redis cache:** both versions share it. Change the key when a cached shape changes.
* **API:** open browser tabs keep running the old frontend against the new backend.

If a release breaks one of these, use `scripts/rolling-deploy.sh prod --downtime`
(stops backend and Celery, migrates, starts). Automated deploys always roll, so deploy
such a release by hand, and do not merge it to an auto-deploying branch before planning that.

## Limits
* Not covered: PostgreSQL/Redis upgrades, host reboots, and changes to the `proxy` service
  definition (it is recreated, with a short interruption).
* WebSockets are disconnected during a deploy and rely on the client reconnecting.
* The first deploy onto this layout has a one-off interruption: the old containers own the
  published ports.
* Memory: allow for a third backend process while a replica is being replaced.

## Server settings to check
The proxy adds one hop. If `ADMIN_IP_ALLOWLIST` is set, set `TRUST_X_FORWARDED_FOR=True`
and `TRUSTED_PROXY_COUNT` to the number of proxies (TLS proxy + this one = 2), or the
allowlist will see the proxy's address.

## Acceptance test (on staging)
In one terminal, then deploy from another and press Ctrl-C when it has finished:

    scripts/poll-during-deploy.sh https://api.staging.chiz.com/api/health/ready/ https://staging.chiz.com/

Expect `failed: 0`. Afterwards `docker ps` should show only newly created backend containers.
