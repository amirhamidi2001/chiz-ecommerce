# Load tests (k6)

Repeatable load tests for the two highest-traffic backend areas:

| Script | Exercises | Default profile |
|---|---|---|
| `product-listing.js` | `GET /api/products/` with browse, category, brand, filters, price ranges, sorting, paging and full-text search (Epics 3/12), including the 60 s Redis list cache (Epic 21) | 20 VUs, then 100 VUs |
| `checkout-flow.js` | register → add to cart → shipping quote → create order → **initiate payment** (Epics 1/5/6/7/9), one brand-new user per iteration | 10 VUs |

Measured results and findings live in **[RESULTS.md](RESULTS.md)**.

> **These scripts establish a baseline. They are not a CI gate.** A real load test is slow, resource
> hungry and only meaningful on hardware that resembles production; a shared CI runner is neither.
> Run them deliberately and by hand: before a big traffic event, after a significant architecture
> change (caching, Celery, connection pooling, query changes), or when comparing against the baseline
> in `RESULTS.md`. Do not add them to the pipeline's pass/fail checks.

## ⚠️ Safety: where you may run these

**Never against production, and never against any environment holding real customer data.**

* `checkout-flow.js` creates a user, a cart and an order on every iteration (about 15 per minute per
  virtual user). Thousands of junk accounts and orders per run are the expected outcome.
* `product-listing.js` is read-only, but at 100 virtual users it is a self-inflicted traffic spike.
* Use a **dedicated** environment (a throwaway database and Redis) with representative seed data.

The backend side enforces this: `core/settings/loadtest.py` refuses to load unless
`LOADTEST_ALLOW=true` is set, refuses database names containing `prod`/`live`, and
`manage.py seed_loadtest` refuses to run under any other settings module.

## 1. Install k6

k6 is a standalone binary (Go), not an npm or pip package. These results were produced with **v2.4.0**.

```bash
# macOS
brew install k6
# Debian/Ubuntu: follow https://grafana.com/docs/k6/latest/set-up/install-k6/ (apt repository), or
# any Linux: download the tarball from https://github.com/grafana/k6/releases, extract, put `k6` on PATH
curl -sL https://github.com/grafana/k6/releases/download/v2.4.0/k6-v2.4.0-linux-amd64.tar.gz | tar xz
sudo mv k6-v2.4.0-linux-amd64/k6 /usr/local/bin/
# Windows
choco install k6
# No install at all (container); mount this directory and reach a host-side server:
docker run --rm -i -v "$PWD:/work" -w /work grafana/k6 run product-listing.js \
  -e BASE_URL=http://host.docker.internal:8000/api
```

Check with `k6 version`. Nothing else is needed; the scripts have no npm dependencies and import only
the small helpers in `lib/`.

## 2. Prepare the load-test environment

From `backend/`, with PostgreSQL and Redis running and a **dedicated database** configured in `.env`
(`DATABASE_NAME=chiz_load`, not your dev database):

```bash
export LOADTEST_ALLOW=true DJANGO_SETTINGS_MODULE=core.settings.loadtest
python manage.py migrate
python manage.py seed_loadtest --products 5000      # idempotent; see below

# Serve it the way production does (docker-compose.prod.yml): ONE daphne process.
daphne -b 127.0.0.1 -p 8000 core.asgi:application
```

`core.settings.loadtest` is production-shaped (`DEBUG=False`, real Postgres, real Redis cache, real
throttle classes) with exactly these deliberate differences:

1. **Throttle ceilings are lifted.** The API rate-limits per client IP (anonymous 100/min,
   register/login 10/min) and a load generator is one IP. With the real limits the listing test
   becomes ~94 % HTTP 429 and the checkout test stalls after 10 registrations a minute: you would be
   measuring the rate limiter. The throttle classes still run on every request; only the numbers change.
   (`RESULTS.md` records what the real limits do.)
2. **The payment gateways are an instant local stub** (`loadtests/stub_gateway.py`). See §5.
3. **Email is discarded** (welcome emails are still *queued* to Celery as in production).
4. No SSL redirect/HSTS (plain HTTP to localhost).

`seed_loadtest` grows the catalogue to `--products` (default 5,000, 1–3 variants each, varied prices,
skin types, categories and flags), rebuilds the full-text search vectors, gives every variant a huge
stock (so checkout is not measuring "out of stock"), activates a carrier with a Tehran rate, and runs
`ANALYZE`. **Query performance on 29 demo products means nothing**, so do not skip this.

Celery: no worker is started. Requests still enqueue tasks (welcome email, search-query log) to Redis,
exactly as in production, but nothing consumes them, so the queue grows during a run. Flush Redis
(`redis-cli flushall`) between runs. Start a worker only if you want to measure with background work
competing for the same machine.

## 3. Run

```bash
cd backend/loadtests
k6 run product-listing.js -e BASE_URL=http://localhost:8000/api
k6 run checkout-flow.js   -e BASE_URL=http://localhost:8000/api
```

Run them **from a different machine than the server** if you can: k6 itself uses CPU, and on one box it
competes with the app it is measuring.

Each run prints a per-stage table and writes the same numbers as JSON to `results/`
(`SUMMARY_FILE=path.json` to choose where). Useful variables:

| Variable | Script | Meaning |
|---|---|---|
| `BASE_URL` | both | API root, default `http://localhost:8000/api` |
| `QUERY_MIX` | listing | `realistic` (default), `brief` (4 fixed URLs), `cold` (cache-bypass), see below |
| `SEARCH_TERMS` | listing | comma-separated search terms (default: Persian demo-catalogue terms) |
| `TEST_VARIANT_ID` / `TEST_VARIANT_IDS` | checkout | force one hot variant / a fixed list; otherwise variants are *discovered* in `setup()` |
| `VARIANT_MODE` | checkout | `spread` (default) or `hot` (everyone buys the same single variant) |
| `PROVINCE` | checkout | shipping province, must have an active rate (default `tehran`) |
| `THINK_TIME_S` | checkout | pause at the end of each iteration (default 1) |
| `STUB_GATEWAY_DELAY_MS` | *server* env | add fixed latency to the stub gateway, to model a slow real one |
| `LOADTEST_KEEP_THROTTLES` | *server* env | keep the real rate limits (to observe the limiter; not for capacity numbers) |
| `DB_CONN_MAX_AGE` | *server* env | experiment: persistent DB connections (default 0, as in production) |

### Why the query mix matters (`QUERY_MIX`)

The product-list cache key is a hash of **all** query parameters, with a 60 s TTL. A test that rotates
through only four URLs therefore becomes a ~100 % cache-hit test after the first few seconds: it
measures Redis, not the search, filter and pagination queries it is meant to exercise.

* `realistic`: diverse traffic (paging weighted toward early pages, category/brand/sort combinations,
  full-text search terms, skin-type/vegan/sale/price filters) built from pools discovered in `setup()`.
  Only pages that exist are requested. A realistic share of requests miss the cache.
* `brief`: the original four URLs, kept for comparison.
* `cold`: `realistic` plus a unique throwaway parameter on every request, so **every request
  misses** and reaches PostgreSQL: the worst case, and the capacity you have if the cache is cold or
  invalidated.

Report all three when you quote a number.

## 4. Reading the results

* **Per-stage table**: requests/sec, failure %, avg/p50/p90/p95/p99/max latency for *each* traffic
  stage. The whole-test row hides the story; the steady stages at 20 and 100 VUs are the numbers to
  compare. Ramp stages include warm-up and shed load; treat them as transitions.
* **`By kind` / `By step`**: latency per query type (listing) or per checkout step (checkout).
  This is where "what is slow" shows up.
* **Thresholds** (`p(95)<500 ms` listing, `p(95)<1000 ms` checkout, `<1 %` failures) are the brief's
  starting targets, not agreed SLOs. Adjust them once real targets exist. k6 counts any 4xx/5xx as a
  failure, so a wall of `429` or `404` shows up as a high fail %: check the server log before
  blaming the app.
* **Latency vs. throughput**: with `sleep(1)` per iteration, N virtual users offer roughly N requests/sec
  when the server keeps up. If requests/sec stops growing as VUs rise while latency climbs, the server
  is saturated; look at CPU.
* Quote results with the hardware: a laptop and a production VM give different absolute numbers. Compare
  like with like.

### Server-side checks worth recording alongside a run

```bash
# CPU per process during the run (top/htop, or a sampler); is it the app, Postgres, or k6?
top -b -d 5 | grep -E "daphne|postgres|k6|redis"

# Cache behaviour of the list endpoint: count reads vs. fills of its key for ~10 s of steady load.
# GET without a following SET is a hit; a SET is a miss that just filled the cache.
timeout 10 redis-cli monitor | grep product_list_v1 | awk '{print $4}' | sort | uniq -c

# Work queued but not done (no worker running in the load-test setup):
redis-cli -n 1 llen celery
```

## 5. Payments: why the gateway is stubbed

The checkout script goes up to `POST /api/payments/initiate/` and stops. `PaymentInitiateView` picks its
gateway through `settings.PAYMENT_GATEWAY_CLASSES`, so the load-test settings point every gateway name
at `loadtests.stub_gateway.InstantStubGateway`: initiate runs **all of its own code** (order lookup,
gateway-config read, `PaymentTransaction` insert) but makes no outbound HTTP call. A real round trip at
load-test volume would measure the gateway's latency and rate limits, could cost money or get the
merchant account blocked, and duplicates what the backend integration tests already cover with
controllable mocked gateways.

`ZARINPAL_SANDBOX` defaults to `True`, but sandbox mode is still an outbound call that needs a merchant
ID and reachable sandbox host, and its rate limits are not ours to load test. If you have a safe sandbox
and want a thorough round-trip, point `PAYMENT_GATEWAY_CLASSES` back at the real classes and keep the
virtual-user count low.

What the stub does **not** model is the real gateway's round-trip time. `STUB_GATEWAY_DELAY_MS=500`
(server environment) adds a fixed delay so you can see how slow gateway calls affect the rest of the
server; see `RESULTS.md`.

## Files

```
product-listing.js   listing/filter/search scenario (stages: 30s→20, 1m, 30s→100, 1m, 30s→0)
checkout-flow.js     register → cart → quote → order → initiate (30s→10, 2m, 30s→0)
lib/stages.js        traffic-profile helpers: stage tagging + per-stage breakdown thresholds
lib/report.js        per-stage table + JSON report (handleSummary)
stub_gateway.py      instant offline payment gateway used by core.settings.loadtest
baseline/            the JSON summaries behind RESULTS.md
results/             your own runs (git-ignored)
```
