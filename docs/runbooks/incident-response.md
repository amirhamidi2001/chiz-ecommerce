# Incident response

For any alert: a Sentry issue, an uptime monitor, or a person saying something is broken.

| If the incident is | Go to |
|---|---|
| Payments failing, or a `payment_alert` / `payment_gateway_outage` event | [payment-gateway-outage.md](payment-gateway-outage.md) |
| Data lost or corrupted | [backup-restore-drill.md](backup-restore-drill.md), after reading section 6 here |
| Anything else | Carry on below |

```bash
cd <repository directory on the server>
dc="docker compose --env-file .env.prod -f docker-compose.prod.yml"
# staging: dc="docker compose --env-file .env.staging -f docker-compose.staging.yml"
```

## 1. Decide severity first

Judge by what customers and data are exposed to, not by how alarming the traceback looks. If
unsure between two levels, take the higher one.

| Severity | What | Respond |
|---|---|---|
| **Critical** | Customers cannot check out or pay. Customers cannot log in (password or SMS code). Site or API down. Data lost, corrupted or exposed | Now, day or night |
| **High** | A background job failing repeatedly or not running. Many failed notifications. No recent database backup. A major page (catalogue, search, cart) partly broken | Same working day |
| **Medium** | A non-critical feature broken for some users, no money or data at risk | Within a week |
| **Low** | One isolated, non-repeating error, such as a single thumbnail that failed | Fix when convenient |

Raise the level if it keeps repeating or the number of affected users keeps growing.

## 2. First five minutes

```bash
curl -s https://<API host>/api/health/ready/   # database and Redis
curl -s https://<API host>/api/health/         # database and a real Celery round trip
curl -sI https://<shop host>/ | head -1        # storefront
$dc ps                                         # anything restarting or unhealthy?
```

There is no `/api/health/live/`; `/ready/` is that check. Did something change? Look at the last
deploy and configuration edit first:

```bash
git log --oneline -5
```

## 3. Find the evidence

**Sentry event.** Read the message, `environment`, first and last seen, event count and users
affected. Note the tags, especially `request_id`.

**Server logs** (JSON, one object per line). The `request_id` finds everything logged during that
request:

```bash
$dc logs --since 24h backend | grep '<request_id>'
$dc logs --since 1h celery_worker | grep -E '"ERROR"|raised unexpected'
```

Celery tasks log `request_id` as `-`: search by task name and time. Browser errors have no
`request_id`. A customer can supply the `X-Request-ID` response header. See
[logging.md](logging.md) and [sentry.md](sentry.md).

**Data questions.** Django admin at `https://<API host>/admin/` (menu names may show in Persian):

| Question | Where |
|---|---|
| Why did stock change? | Stock movements `/admin/shop/stockmovement/` |
| Was a message sent? | Notification logs `/admin/notifications/notificationlog/` (has a *recent failures* filter) |
| What happened to a payment? | Payment transactions `/admin/payments/paymenttransaction/` |
| Did someone override a payment? | Payment admin overrides `/admin/payments/paymentadminoverride/` |

**Background jobs.** Is the worker alive, is work piling up, is the scheduler sending?

```bash
$dc exec celery_worker celery -A core inspect ping
$dc exec redis redis-cli -n 1 llen celery      # a number that keeps growing means a stuck worker
$dc exec backend python manage.py shell -c "
from django_celery_beat.models import PeriodicTask as P
for t in P.objects.order_by('name'): print(t.name, '| enabled', t.enabled, '| last sent', t.last_run_at)
"
```

| Job | Expected (Tehran time) |
|---|---|
| Reconcile stuck payment transactions | every 15 minutes |
| Poll shipment tracking | every 45 minutes |
| Deactivate expired product variants | daily 02:00 |
| Back up the database | daily 03:00 |
| Send abandoned cart recovery notifications | daily 10:00 |

"Last sent" means beat queued it, not that it succeeded. **If "Back up the database" is not in the
list, no backups are being scheduled: treat as High** (see section 7).

**Notifications in the last 24 hours:**

```bash
$dc exec backend python manage.py shell -c "
from datetime import timedelta
from django.db.models import Count
from django.utils import timezone
from notifications.models import NotificationLog as N
qs = N.objects.filter(sent_at__gte=timezone.now() - timedelta(hours=24))
for r in qs.values('channel','status').annotate(n=Count('id')).order_by('channel','status'): print(r['channel'], r['status'], r['n'])
for r in qs.filter(status='failed').values('event','error_message').annotate(n=Count('id')).order_by('-n')[:5]: print(r['n'], r['event'], r['error_message'][:100])
"
```

Starting point for "many": over 10 failures in an hour, or a whole channel failing. Tune it.
`queued` rows that never turn into `sent` mean the worker is not processing email.

## 4. Known-benign patterns

Check here before investigating. Each stops being benign under the condition shown.

| You see | Why it is normal | Not normal when |
|---|---|---|
| One payment verification failure | Cards get declined | The threshold alert fires |
| Cancelled payment | Customer changed their mind | Many at once on one gateway (Zibal reports any non-success this way) |
| Search with zero results | Ordinary data about what people want | Common catalogue terms return nothing |
| Notification `skipped` with "No recipient address" | The customer has no address for that channel | Customers who do have one are affected |
| No log row at all for an opted-out customer | Preferences drop the channel before anything is logged | The customer had opted in |
| Notification `retrying` then `sent` | SMS retry worked | It ends `failed` |
| Login answered 429 | Lockout after 5 wrong passwords, or rate limit | Many accounts at once: possible attack |
| `DisallowedHost` error | Bots probing with a wrong Host header | It names your real domain: `ALLOWED_HOSTS` is wrong |
| CSP violation reports | Policy is report-only; extensions trigger them | A blocked address your site needs, before enforcing |

A locked-out genuine customer can be released:
`$dc exec backend python manage.py axes_reset_username <email>`.

**`skipped` is not always benign:** "No active template" or "Channel not available" means messages
are not going out. Treat it as High.

**Silence is not health.** These failures raise no Sentry event:

* A stopped Celery worker or beat. Only the external Celery monitor catches a stopped worker;
  check "last sent" for beat.
* Carrier tracking errors: the shipment poll skips them. Look for shipments that never progress.
* Backups that never run or are too old.
* The in-app notification bell: no event writes to it today.

## 5. Contain, then fix

| Problem | First move |
|---|---|
| Started with a deploy | `git revert` the change and run `scripts/rolling-deploy.sh prod`. There is no instant rollback, and migrations are not reverted; read [deployment.md](../deployment.md) |
| Container unhealthy or stuck | `$dc logs --tail 100 <service>`, then `$dc restart <service>` |
| Worker stopped | `$dc up -d celery_worker celery_beat` |
| SMS failing (customers cannot log in by phone) | Check the Kavenegar panel, credit and `KAVENEGAR_API_KEY`. Tell customers to use email login. The app answers 200 even when the SMS fails |
| Email failing | Check the SMTP provider and `EMAIL_HOST_*` |
| Payments | [payment-gateway-outage.md](payment-gateway-outage.md) |
| Disk full | `df -h`, `docker system df`. Do not delete volumes: they hold the database and backups |

After editing `.env.prod`, recreate the containers that read it:
`$dc up -d --no-deps backend celery_worker celery_beat`.

Keep a timestamped note of what you see and do. If you may have exposed data or a secret, rotate
the secret and escalate at once.

## 6. Before restoring a backup

A restore **discards every order, payment and account created since the backup**. Use it only when
data is lost or corrupted and cannot be repaired row by row. It is the incident owner's decision,
not the first responder's. Stop writes early (step 1 of the
[restore runbook](backup-restore-drill.md)) if corruption is still spreading.

## 7. Escalation (fill this in)

| Role | Name | Phone | Other |
|---|---|---|---|
| Primary on call | | | |
| Secondary | | | |
| Incident owner (can approve restore, downtime, customer messages) | | | |
| Server and DNS access | | | |
| Gateways / Kavenegar / hosting support | | | |

* **Critical:** call the primary. No answer in 15 minutes: call the secondary. Tell the incident owner.
* **High:** team chat during working hours; assign a name the same day.
* **Medium and Low:** create an issue. Nobody is paged.
* Escalate any time you lack access, have spent 30 minutes without progress, or face an
  irreversible step.
* Hours of cover: `<fill in>`. Who covers weekends and holidays: `<fill in>`.

**Alerts only reach people if configured.** In Sentry, create rules that notify on new issues and on
regressions in production, plus the rules in [payment-alerting.md](payment-alerting.md). Set up the
monitors in [uptime-monitoring.md](uptime-monitoring.md).

**Known gap for backups:** nothing alerts on a failed or missing backup. Check weekly:
`$dc exec backup ls -lh /backups` should show one from the last 24 hours.

## 8. Resolve and follow up

1. Confirm the fix: health checks pass, the failing action works, no new events.
2. Comment on the Sentry issue, then resolve it:

   ```
   Severity:          Impact (who, how long):
   Cause:
   Fix / mitigation:
   Data repaired:
   Follow-up issue:
   ```

3. **Create a follow-up task** if it revealed a real gap: it could recur, was found late, needed a
   manual repair, or a runbook was wrong or missing. Link it in the comment. A one-off blip needs
   only the comment.
4. For Critical incidents, write a short blameless review within a week.
