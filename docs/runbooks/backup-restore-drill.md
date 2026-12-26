# Database restore: runbook and drill

> Arrived here during an incident? [incident-response.md](incident-response.md) covers severity,
> who approves a restore, and follow-up.

> **DATA LOSS: UP TO 24 HOURS.** Backups run once a day, at 03:00 Tehran time. Restoring
> discards every order, payment, account and stock change made after the backup you choose.
> If recent backups have been failing, or the damage is older than the newest backup, the
> loss is larger.
>
> **Drill status:** performed once in a local sandbox (results below). **Not yet performed
> on staging or with real data.**

Restore **beside** the live database, check it, then swap names. Never restore straight over
the live database: you would destroy the evidence and have nothing to fall back to.

## A. Real incident (production)

Run on the server, in the repository directory:

    dc() { docker compose --env-file .env.prod -f docker-compose.prod.yml "$@"; }

**1. Stop writes and deploys.** Disable the deploy workflow in GitHub (a merge would restart
the app), then:

    dc stop backend celery_worker celery_beat backup

New server (host lost)? Clone the repository, restore `.env.prod`, then
`dc build && dc up -d --wait db redis`.

**2. Choose the backup.** Pick the newest one made **before the damage**, which is not always
the newest one. Names are `chiz_YYYYMMDD_HHMMSS.sql.gz` in **UTC**: the 03:00 Tehran run is
named about 23:30 on the **previous** day. A size far below its neighbours is a warning.

Local copies:

    dc run --rm --no-deps backup ls -lh /backups

Off-host copies. The server's key should be upload-only, so this needs the **read key**,
which must be kept somewhere other than this server:

    read -r KEY; read -rs SECRET
    s3() { dc run --rm --no-deps -e AWS_ACCESS_KEY_ID="$KEY" -e AWS_SECRET_ACCESS_KEY="$SECRET" backup \
      sh -c 'aws ${S3_ENDPOINT_URL:+--endpoint-url "$S3_ENDPOINT_URL"} s3 '"$1"; }
    s3 'ls "s3://$S3_BACKUP_BUCKET/db-backups/"'
    s3 'cp "s3://$S3_BACKUP_BUCKET/db-backups/FILE" /backups/'

**3. Restore beside the live database.** There must be disk space for a second copy.

    dc run --rm --no-deps -e RESTORE_DB_NAME=chiz_restored backup /restore-db.sh /backups/FILE

Type `yes`. Stop if it does not print `Restore complete`.

**4. Verify** with the checklist in section C, on `chiz_restored`. Do not continue if it fails.

**5. Swap.** The old database is kept under a new name:

    dc exec db sh -c 'psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 \
      -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO chiz_damaged" \
      -c "ALTER DATABASE chiz_restored RENAME TO \"$POSTGRES_DB\""'

If the live database no longer exists, run only the second `-c`.

**6. Invalidate state from the lost period.**
* Change `SECRET_KEY` in `.env.prod`. User IDs issued after the backup will be **reused**, so
  an old login token could open a new person's account. This signs everyone out.
* Empty Redis (cache and queued tasks refer to IDs that may be reused):
  `dc exec redis redis-cli FLUSHALL`

**7. Start the site, without background jobs.**

    dc run --rm --no-deps migrate
    dc up -d backend frontend proxy

Open the site, sign in, view a product and an order in the admin.

**8. Reconcile the lost period** (from the backup time to the incident):
* Payments: export successful payments from each gateway's panel. Those customers paid for
  orders that no longer exist. Recreate the order or refund.
* Shipments booked with carriers, and stock quantities.

**9. Only then start background jobs** (they act on restored orders and payments):

    dc up -d celery_worker celery_beat backup

Re-enable deploys. Keep `chiz_damaged` until the incident is closed.

## B. Drill (staging only; repeat quarterly)

    dc() { docker compose --env-file .env.staging -f docker-compose.staging.yml "$@"; }

1. Use representative data. Write down one order number, one variant SKU and one user.
2. Stop anything that writes: `dc stop celery_beat`, and do not use the site.
3. Make a backup: `dc exec backup celery -A core call core.tasks.backup_database`, then
   `dc logs --tail 20 backup`. Note the file name.
4. Restore into the default `chiz_restore_test`:
   `dc exec backup /restore-db.sh /backups/FILE`
5. Run the checklist (section C) on the live staging database and on `chiz_restore_test`.
   The results must match.
6. Once per drill, also download the S3 copy (step A2) and restore that file.
7. Record the result below, drop the test database, `dc start celery_beat`:
   `dc exec db sh -c 'dropdb -U "$POSTGRES_USER" chiz_restore_test'`

Put a quarterly reminder in the team calendar with a named owner. Also repeat the drill
after a PostgreSQL major upgrade or any change to the backup or restore scripts.

## C. Verification checklist

Open a shell on the database you are checking (replace the name as needed):

    dc exec db sh -c 'psql -U "$POSTGRES_USER" -d chiz_restored'

Set the records to check, then paste the queries. In an incident, use records you know from
before it (an invoice, a customer email).

    \set order 'ORD-XXXXXX'
    \set sku 'THE-SKU'

```sql
-- 1. Shape
SELECT (SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public') AS tables,
       (SELECT count(*) FROM django_migrations) AS migrations;
-- 2. Volume and newest record (compare with what you expect for the backup time)
SELECT 'users' AS what, count(*), max(created_date) AS newest FROM accounts_user
UNION ALL SELECT 'orders', count(*), max(created_at) FROM order_order
UNION ALL SELECT 'payments', count(*), max(created_at) FROM payments_paymenttransaction
UNION ALL SELECT 'order items', count(*), NULL FROM order_orderitem
UNION ALL SELECT 'products', count(*), NULL FROM shop_product
UNION ALL SELECT 'variants', count(*), NULL FROM shop_productvariant;
-- 3. A known order, its customer, lines and payment
SELECT o.order_number, o.status, o.total, o.first_name, o.last_name, o.shipping_address, u.email, u.phone_number
  FROM order_order o LEFT JOIN accounts_user u ON u.id = o.user_id WHERE o.order_number = :'order';
SELECT i.variant_sku, i.quantity, i.unit_price, i.variant_attributes_json
  FROM order_orderitem i JOIN order_order o ON o.id = i.order_id WHERE o.order_number = :'order';
SELECT p.gateway, p.status, p.amount, p.ref_id
  FROM payments_paymenttransaction p JOIN order_order o ON o.id = p.order_id WHERE o.order_number = :'order';
-- 4. A known product and variant
SELECT p.name, p.slug, v.sku, v.price, v.stock, v.is_active
  FROM shop_productvariant v JOIN shop_product p ON p.id = v.product_id WHERE v.sku = :'sku';
-- 5. ID counters: every row must say ok = t, or new inserts will collide
SELECT 'orders' AS what, (SELECT last_value FROM order_order_id_seq) >= coalesce(max(id), 0) AS ok FROM order_order
UNION ALL SELECT 'users', (SELECT last_value FROM accounts_user_id_seq) >= coalesce(max(id), 0) FROM accounts_user;
```

- [ ] Table and migration counts are plausible for the deployed code.
- [ ] The newest order and payment are shortly before the backup time.
- [ ] The known order has the right customer, address, lines, total and payment reference.
- [ ] The known variant has the right name, price and stock.
- [ ] Persian text is readable.
- [ ] Every ID counter row shows `t`.

A successful restore command is **not** verification.

## Recovery time

Measured in the sandbox (1 CPU, PostgreSQL 15.20), **script run time only**:

| Data | Database / dump size | Backup | Restore |
|---|---|---|---|
| Seeded catalogue, 1 test order (778 rows) | dump 37 KB | not timed | under 1 s |
| Plus 200,000 synthetic orders, 600,000 lines | 280 MB / 7.9 MB | 2 s | 6 s |

These exclude download, image build, choosing the file, verification and reconciliation,
which will dominate a real incident. Repetitive synthetic data compresses unusually well.
**Replace these with staging figures after the first staging drill.**

## Recovery point: a decision still open

24 hours of possible loss is the current design, not an agreed business limit. If that is
too much, the options are more frequent dumps or continuous WAL archiving (point-in-time
recovery). The owner of the shop should decide.

Uploaded media files are **not** in these backups.

## Drill log

| Date | Where | Backup file | Restore time | Result | By |
|---|---|---|---|---|---|
| 2026-12-14 | local sandbox, synthetic data | `chiz_20261214_194110.sql.gz` (via S3 emulator) | < 1 s | All 70 tables matched by row count and checksum | Claude |
| | staging | | | **pending** | |

### What the 2026-12-14 drill covered
* Backup made by the Celery task, uploaded to an S3 emulator, downloaded and restored.
* All 70 tables identical; one order, its lines, payment, customer and product spot-checked.
* On the restored database: no pending migrations, the user's password verified, the product
  API returned 200, and a new user was created without an ID collision.
* Truncated and incomplete files, and answering `no`, left the target untouched. A bad SQL
  statement made the script fail and left the test database empty.
* The database swap (step A5) was rehearsed with `psql` directly.
* **Not run:** the Docker Compose commands, a real S3 provider, the read-key download, Redis
  flush and key change.
