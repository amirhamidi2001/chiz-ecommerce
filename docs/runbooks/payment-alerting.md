# Payment failure alerting

Code: `backend/payments/alerting.py`. It sends events to Sentry (docs/runbooks/sentry.md).
**Sentry only records them: nothing reaches a phone until you create the alert rules below.**

## What is sent

| Event | Level | When | Tags |
| --- | --- | --- | --- |
| Verification failed | warning | a payment failed verification and the failure committed | `payment_alert=verification_failed`, `gateway` |
| Possible outage | **error** | the 5th such failure for one gateway within a 10-minute window, once per window | `alert=payment_gateway_outage`, `gateway` |
| All gateways failed | error | `POST /api/payments/initiate/`: every gateway in the chain failed (the existing `logger.error`, now tagged and given context) | `payment_alert=all_gateways_failed` |
| Fallback used | info | initiate: the primary failed but a fallback worked, so the customer paid | `payment_alert=fallback_used`, `gateway` (the one that failed) |
| Backup failed | error | `core.tasks.backup_database` raised (script missing, timeout, non-zero exit) | `task=backup_database` |

Context carries only: gateway, transaction id, amount (Rial), order number, reason, whether the
gateway was unreachable, and the gateway's own error text (200 characters). Never customer names,
addresses, phones or emails; `test_alerting.py` checks this for every alert.

## What is NOT counted (on purpose)

* **Customer cancelled** at the gateway: normal.
* **Reconciliation** failures where the gateway answered "not paid": that is every abandoned
  checkout, dozens a day. Only reconciliation where the gateway could **not be reached** is reported.
* **Duplicate callbacks** for the same transaction: only the first failure is applied and counted.
* The admin's manual "mark failed".

The counter is a fixed 10-minute window starting at the first failure (`payment_failures:<gateway>`
in Redis, `add` + atomic `incr`). One decline every 9 minutes never reaches 5. An outage longer than
10 minutes alerts again at the 5th failure of each new window, which doubles as a reminder.
Counting happens after the failure has committed, and an error in Redis or Sentry is logged and
swallowed: alerting can never break a payment flow.

## Alert rules to create in Sentry (without these nobody is paged)

| Rule | Condition | Action |
| --- | --- | --- |
| Gateway outage | an event with tag `alert` equals `payment_gateway_outage` | notify immediately, on the channel that reaches a phone |
| Customers cannot pay | tag `payment_alert` equals `all_gateways_failed`, seen 3+ times in 10 minutes | notify immediately |
| Backup failed | tag `task` equals `backup_database` | notify (email or chat) |
| Primary gateway degraded | tag `payment_alert` equals `fallback_used` | daily digest only |
| Individual failures | tag `payment_alert` equals `verification_failed` | no notification; review in Issues |

Alert-rule limits differ by Sentry plan: check yours allows these.

## When "possible outage" fires

**Follow [payment-gateway-outage.md](payment-gateway-outage.md).** The steps below are only a summary.

1. Open the event, then the Issues list filtered by `payment_alert:verification_failed` and the
   same `gateway`. Look at `gateway_unreachable` and `gateway_error`.
2. Check the gateway's status page and merchant panel.
3. If the gateway is down, change the active gateway in the admin's payment gateway configuration
   (the fallback order applies immediately, no deploy).
4. **Reconcile orders that were cancelled while the gateway was unreachable.** When the verify
   call itself fails (`gateway_unreachable: true`), the transaction is still marked FAILED and the
   order cancelled with its stock released, even if the customer had paid. For each such order
   number, look the payment up in the gateway's panel; if it was paid, use the admin's manual
   "mark as SUCCESS" action. (Note its documented limit: it does not re-reserve stock.)

## Known gaps

* Step 4 above is a manual repair for behaviour that should arguably not happen: a verify call
  that never got an answer is treated as "payment failed". Changing that touches money handling
  and was not done here.
* Gateway failures at **initiation** are not rate-counted by this code; the `all_gateways_failed`
  rule above covers the "everything is down" case. A primary that is failing but rescued by a
  fallback shows only as the info event.
* A stopped backup worker, or a backup that is simply too old, raises nothing; there is still no
  heartbeat for it.
