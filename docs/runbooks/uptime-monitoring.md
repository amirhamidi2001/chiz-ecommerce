# External uptime monitoring

Sentry (docs/runbooks/sentry.md) reports errors from inside a running app. It says nothing when the
app is down, the container will not restart, DNS is wrong or the certificate has expired. An
**outside-the-infrastructure** monitor covers those. It must not run on the same host or network
as the app it watches.

## Which endpoint to watch (no new endpoint was added)

| Endpoint | Checks | Cost | Use |
| --- | --- | --- | --- |
| `GET /api/health/ready/` | database + Redis, in this process | milliseconds, no Celery | **frequent external check** (and the deploy probe) |
| `GET /api/health/` | database + a real Celery round trip (waits up to 5 s) | queues one task per call | **infrequent** external check |

A separate `/api/health/live/` was considered and not built: `/ready/` already is that endpoint
(it was written for rolling deploys), and it is the better frequent probe because it also notices
Redis being down, which breaks sessions, throttling and the cache. It is a plain Django view on
purpose. A DRF `APIView` would be subject to the 100/min anonymous throttle, so a monitor could be
answered with 429 during a traffic spike and report an outage that does not exist.
`core/tests/test_monitoring_contract.py` pins this and the response bodies the keyword checks use.

Why `/api/health/` is not hit every minute: one Celery task per call, forever, and a web thread
blocked up to 5 s whenever the worker is down. At every 15 minutes that is 96 tasks a day.

## Monitors to create

Use these exact strings. Replace the hosts with the real ones (staging: `api.staging.chiz.com`
and `staging.chiz.com`). Create the staging set first, then production.

| # | Name | URL | Interval | Pass when | Alert after |
| --- | --- | --- | --- | --- | --- |
| 1 | API up | `https://<api-host>/api/health/ready/` | shortest the plan allows (3-5 min) | HTTP 200 and body contains `"ready": true` | 2 failed checks, or 2 regions |
| 2 | Storefront up | `https://<frontend-host>/` | same | HTTP 200 and body contains `id="root"` | 2 failed checks |
| 3 | Pipeline (Celery) | `https://<api-host>/api/health/` | 15 min | HTTP 200 and body contains `"status":"healthy"` | 2 failed checks |
| 4 | Certificates | both hostnames | daily | expiry more than 21 days away | warn at 21, 7 and 3 days |
| 5 | Domain expiry | the registered domain | daily | expiry more than 30 days away | warn at 30 and 7 days |

Set the request timeout to 10 s (monitor 3: 15 s, it can legitimately wait 5 s). Do not follow
redirects silently on 1 and 3: a redirect means the proxy or `SECURE_SSL_REDIRECT` changed.

Monitor 3 matters: if the Celery worker dies, the site still answers (1 and 2 stay green) but OTP
codes, emails and order processing stop. Only 3 notices.

## Alert routing (an unwatched alert is no monitoring)

Decide who is woken, by what, and write it here:

| Severity | Monitors | Channel | Who |
| --- | --- | --- | --- |
| Page | 1, 2 | a channel that reaches a phone outside working hours (SMS/phone call, or a chat app whose notifications are not muted) | |
| Notify | 3, 4, 5 | email or team chat | |

Free plans often include email only, and sometimes Slack; SMS and phone alerts are usually paid.
Send the alert from the monitoring service to at least TWO people or channels. Test the route
with the service's "send test alert" button and confirm a human saw it.

## Maintenance

`scripts/rolling-deploy.sh` keeps the site up, so monitors stay green. `--downtime` deploys,
PostgreSQL/Redis upgrades and host reboots do not: pause monitors 1-3 first (or use the service's
maintenance window) and resume afterwards.

## Acceptance drills (staging)

Run these once after setup and after changing the service or the alert routing. Fill in the table.

1. **Normal:** all five monitors report up for 30 minutes.
2. **Backend outage:** stop every `backend` container (staging compose, your usual flags). Expect
   monitor 1 to alert within interval x confirmations; monitor 2 stays up (the frontend container is
   separate). Start it again; expect a recovery notice.
3. **Worker outage:** stop `celery_worker`. Monitor 1 stays up (`/ready/` ignores Celery);
   monitor 3 alerts within 2 x 15 min. Start it again; expect recovery.
4. **Frontend outage:** stop `frontend`; monitor 2 alerts, monitor 1 stays up.

| Drill | Stopped at | Alert received at | Channel / person | Recovery notice at |
| --- | --- | --- | --- | --- |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |

## Choosing a service

Free plans change often; verify on the pricing page before relying on any figure below (these
were read from third-party comparisons in December 2026).

* **Better Stack (free):** about 10 monitors and heartbeats, 3-minute checks, email and Slack
  alerts, SSL and domain expiry, multi-location confirmation. SMS and phone alerts are paid.
  Enough for the five monitors above.
* **UptimeRobot (free):** 50 monitors, 5-minute checks, keyword and SSL checks, free integrations
  limited (email). Its free plan was restricted to non-commercial use from late 2024; reports say
  that was lifted in mid-2026, so read the current terms. Fastest interval on paid plans is 60 s.
* **Self-hosted (Uptime Kuma, Gatus):** free and flexible, but only valid on a different provider
  and network from the app, and then it needs its own monitoring.

Check before signing up that the service's probes can reach the servers (where they are hosted,
firewall and country restrictions) and that the account can be created and paid for from where the
team is. A monitor that cannot reach the site alerts constantly and gets ignored.

## Not covered yet

A heartbeat ("dead man's switch") for the nightly database backup and for Celery beat would catch
jobs that silently stop running; neither is wired up.
