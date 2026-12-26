# Payment gateway outage

Use this when a payment alert fires or customers say they cannot pay. Related:
[payment-alerting.md](payment-alerting.md) (what each alert means), [sentry.md](sentry.md),
[logging.md](logging.md). For severity, escalation and follow-up see
[incident-response.md](incident-response.md).

> **Money warning.** If the shop cannot reach a gateway while **verifying** a payment, the order is
> cancelled and its stock released **even if the customer was charged**. This runbook limits that
> (step 2) and repairs it (step 7). Do not tell a customer they were not charged until you have
> checked the gateway's panel.

## 0. Before you start

You need: SSH to the server, a Django admin superuser, the gateway merchant panels, and Sentry.

```bash
cd <repository directory on the server>
dc="docker compose --env-file .env.prod -f docker-compose.prod.yml"
# staging: dc="docker compose --env-file .env.staging -f docker-compose.staging.yml"
```

Django admin is at `https://<API host>/admin/` (or your `ADMIN_URL`). If `ADMIN_IP_ALLOWLIST` is
set, you must be on an allowed address. Shell commands print times in UTC.
Django admin follows your browser's language, so menu names may appear in Persian; the paths given
below work in either.

**Never set `ZARINPAL_SANDBOX` or `IDPAY_SANDBOX` to `True`, or `ZIBAL_MERCHANT_ID=zibal`, in
production to test something.** Customers would complete test payments, pay nothing, and receive goods.

## 1. Identify the alert and the gateway

| Sentry event | Level | Means |
|---|---|---|
| `alert:payment_gateway_outage` | error | 5 verification failures for one gateway in 10 minutes. The `gateway` tag names it |
| `payment_alert:all_gateways_failed` | error | **Nobody can start a payment.** Context `attempted` lists what was tried |
| `payment_alert:fallback_used` | info | The primary failed, the fallback worked. Customers can pay |
| `payment_alert:verification_failed` | warning | One failure. Normal in small numbers |

If an outage alert fired, the threshold was already crossed: treat it as real.

**An outage alert may never fire.** It counts verification failures only. A gateway that rejects the
*start* of every payment (down, or bad credentials) shows up only as `fallback_used` (no page) or
`all_gateways_failed`.

In the `verification_failed` events for that gateway, read `gateway_error`. `gateway_unreachable:
true` means no usable answer. It does **not** prove a network problem: for ZarinPal and Zibal a
rejected credential (HTTP 4xx) looks the same.

## 2. Stop reconciliation cancelling paid orders (do this first)

Every 15 minutes a task re-verifies payments pending for over 30 minutes. If it cannot reach the
gateway, it cancels those orders.

Django admin → **Periodic tasks** (`/admin/django_celery_beat/periodictask/`) → **Reconcile stuck
payment transactions** → untick **Enabled** → Save.

This pauses it for all gateways. **Write down that you did it; step 8 turns it back on.** It does not
stop cancellations from customers returning from the gateway.

## 3. Find out what is in use now

```bash
$dc exec backend python manage.py shell -c "
from payments.models import PaymentGatewayConfig, PaymentTransaction
c = PaymentGatewayConfig.get_solo()
print('active:', c.active_gateway, '| fallback:', c.fallback_order)
for t in PaymentTransaction.objects.order_by('-created_at')[:10]:
    print(t.created_at.strftime('%H:%M'), t.gateway, t.status, t.order.order_number)
"
$dc logs --since 15m backend | grep -E "Payment initiated via|fallback succeeded|failed to initiate|All configured"
```

The `gateway` column of the newest rows is what customers are being sent to.

## 4. Vendor problem or ours? Probe each gateway

This starts a 10,000 Rial payment that nobody pays. It charges nothing and creates no order.
Set `API` to your public API address, and run it for `zarinpal`, `zibal` and (only if you use it)
`idpay`.

```bash
API=https://<API host>
GW=zarinpal
$dc exec backend python manage.py shell -c "
from payments.gateways import get_payment_gateway
r = get_payment_gateway('$GW').request_payment(
    amount=10000, callback_url='$API/api/payments/callback/$GW/', description='probe')
print('success:', r.success, '| error:', r.error_message)
print('authority:', r.authority, '| url:', r.redirect_url)
"
```

| Result | Likely cause |
|---|---|
| `success: True` | Starting payments works. If verifications still fail, suspect the vendor |
| Timeout, connection error, 5xx | Vendor outage or our network. Check the vendor, then try `$dc exec backend python -c "import requests;print(requests.get('https://www.google.com',timeout=5).status_code)"` or another outside site |
| 401, 403, 422, or a message about the merchant | **Our** credentials or account. See below |

Where to check the vendor:

* **ZarinPal:** <https://status.zarinpal.com> and your merchant panel at <https://www.zarinpal.com>.
* **Zibal:** no status page is known. Use your merchant panel at <https://zibal.ir> and Zibal support.
* **IDPay:** no status page is known. It has been publicly reported to have lost its licence and to
  no longer respond. **Do not use it as a fallback unless you have confirmed your account works.**

To check our configuration without printing secrets:

```bash
$dc exec backend python manage.py shell -c "
from django.conf import settings as s
for n in ['ZARINPAL_MERCHANT_ID','ZIBAL_MERCHANT_ID','IDPAY_API_KEY']:
    print(n, 'set' if getattr(s, n) else 'EMPTY')
print('sandbox zarinpal/idpay:', s.ZARINPAL_SANDBOX, s.IDPAY_SANDBOX, '| zibal test:', s.ZIBAL_MERCHANT_ID == 'zibal')
"
```

If a credential is wrong, fix `.env.prod` and recreate the containers that read it:
`$dc up -d --no-deps backend celery_worker`. Switch gateways first (step 5) so customers can pay
while you do it.

## 5. Switch gateway

**Only switch to a gateway whose probe in step 4 succeeded.** No deploy or restart is needed.

1. Django admin → **Payment gateway configs** (`/admin/payments/paymentgatewayconfig/`).
2. Open the one row. If the list is empty, click **Add**.
3. **Active gateway:** choose the working one.
4. **Fallback order:** JSON with **double quotes**, for example `["zarinpal"]`, or `[]` for none.
   (The field's help text shows single quotes, which are rejected.) Do not list a broken gateway if
   you can avoid it: each attempt can keep a customer waiting 15 seconds.
5. **Save.** It applies to the next payment.

A fallback that is already configured handles failures to **start** a payment automatically. It does
nothing for verification failures, and a payment already sent to the old gateway is still verified
with the old gateway. So switch even if a fallback exists.

**Confirm:** place a test order as far as the gateway's page, then run step 3. The newest row must
show the new gateway.

**If no gateway works:** you cannot fix this from the admin. Publish the notice (step 6), contact the
vendors, and keep step 2 in place.

## 6. Customers

| Where they were | What they see | What happens |
|---|---|---|
| Starting payment | An error on the checkout page | Order stays `pending` **and keeps its stock**. Pressing the button again retries the same order; reloading the page and checking out again makes a second one |
| On the gateway's page | The gateway's error | Pending until reconciliation runs |
| Returning after paying | "Payment failed" page with **Try Again** | Order cancelled, stock released. **They may have been charged** |

For a short outage no outreach is needed for the first row. Everyone in the third row needs step 7.

**There is no site-wide notice feature.** Do not improvise one during an incident. If the outage lasts
over 30 minutes, announce it on the shop's social channels and give support these replies. Building
a banner is a follow-up.

> فارسی: در حال حاضر در پرداخت آنلاین اختلال وجود دارد. اگر مبلغی از حساب شما کسر شده و سفارش
> ثبت نشده است، لطفاً دوباره پرداخت نکنید و با پشتیبانی تماس بگیرید. موضوع را بررسی می‌کنیم.

> English: Online payment is currently disrupted. If money left your account and your order was not
> confirmed, please do not pay again; contact support and we will check.

## 7. Repair affected orders

List the unpaid-looking payments for the broken gateway (set the hours to cover the outage):

```bash
$dc exec backend python manage.py shell -c "
from datetime import timedelta
from django.utils import timezone
from payments.models import PaymentTransaction as T
since = timezone.now() - timedelta(hours=6)
for t in T.objects.filter(gateway='zarinpal', status__in=['failed','pending'], created_at__gte=since).select_related('order').order_by('created_at'):
    print(t.pk, t.order.order_number, 'order=' + t.order.status, t.status, t.amount, t.authority)
"
```

Look up each `authority` in the gateway's merchant panel.

* **Not paid:** nothing to do. Leave `pending` ones for reconciliation (step 8).
* **Paid, but the money was or will be returned by the gateway:** tell the customer.
* **Paid and kept:** first check that the customer has not paid again on another order (if so, refund
  this one in the panel), and that you still have the stock (if not, refund).
  Otherwise: Django admin → **Payment transactions** → tick it → action **Manually mark selected as
  SUCCESS** → Go → give a reason → confirm. Your account needs `type` admin or superuser.

Marking success sets the order to `processing`, empties the customer's cart and sends the
confirmation. It **does not take the stock again** or record the coupon use again. Re-reserve the
stock yourself. This prints one command per item, with the variant ID and quantity filled in:

```bash
ORDER=<order number>
$dc exec backend python manage.py shell -c "
from order.models import Order
for i in Order.objects.get(order_number='$ORDER').items.all():
    print('reduce', i.variant_id, i.quantity, '(stock now', i.variant.stock, ')')
"
```

Get an admin token, then run the second command once for each line:

```bash
API=https://<API host>
read -p 'Admin email: ' E; read -s -p 'Password: ' P; echo
TOKEN=$(curl -s $API/api/auth/login/ -H 'Content-Type: application/json' \
  -d "{\"email\":\"$E\",\"password\":\"$P\"}" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access"])')
```

```bash
VARIANT=<variant id>; QTY=<quantity>
curl -s $API/api/dashboard/admin/variants/$VARIANT/adjust-stock/ -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"quantity_delta\":-$QTY,\"reason\":\"manual\",\"note\":\"Re-reserve for order $ORDER\"}"
```

It answers with the new stock.

Refunds are made in the gateway's merchant panel. Nothing in this platform moves money back.

## 8. Recover and switch back

The alert going quiet only means fewer than 5 failures in a window. Verify before switching back.

1. Probe the recovered primary (step 4).
2. Test a whole payment without moving customers onto it: open the probe's `url`, pay the 10,000
   Rial with a real card, then verify it with the probe's authority. The browser will land on a
   "payment failed" page, which is expected because there is no order.

   ```bash
   $dc exec backend python manage.py shell -c "
   from payments.gateways import get_payment_gateway
   r = get_payment_gateway('zarinpal').verify_payment('<authority>', 10000)
   print(r.success, r.ref_id, r.error_message)
   "
   ```

   It must print `True`. Refund the 10,000 Rial in the panel.
3. Set the active gateway back (step 5). Keep the other one in the fallback order.
4. **Turn reconciliation back on** (step 2, tick **Enabled**).
5. After 20 minutes, run step 3: real payments on the primary should show `success`, and
   `$dc logs --since 20m celery_worker | grep -i reconcil` should show a run. Run step 7's list once
   more, because reconciliation may just have cancelled orders.

## 9. Afterwards

* **Orders holding stock with no payment** are never cleaned up automatically:

  ```bash
  $dc exec backend python manage.py shell -c "
  from datetime import timedelta
  from django.utils import timezone
  from order.models import Order
  for o in Order.objects.filter(status='pending', payment_transactions__isnull=True, created_at__gte=timezone.now() - timedelta(hours=6)):
      print(o.order_number, o.created_at, o.total)
  "
  ```

  Cancel abandoned ones in the **shop dashboard** (`https://<shop>/admin/orders`), which restores
  stock. **Do not change the status in Django admin: it does not restore stock.**
* **Stock audit:** Django admin → **Stock movements**, reason *Order Cancellation*, note
  `Payment failed for order …`. If there were many, spot-check those variants' counts.
* Confirm no payment for the window is still `pending` (step 7's list).
* Confirm reconciliation is **Enabled** and the gateway configuration is what you intend.
* Record times, gateway, orders affected, refunds, and anything in this runbook that was wrong.

## Drill record

2026-12-25, local development stack with a stand-in gateway (ZarinPal made to answer 401, Zibal
healthy), run by the author. Steps 2 to 5, 7, 8 and 9 were followed; the dashboard cancel in step 9
was done through its API. **Not yet drilled:** staging or production, real gateways and merchant
panels, the Compose commands, and a reader new to the payment system.
