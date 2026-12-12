# Load-test baseline

First measured performance baseline for this project. Everything before this was reasoned about, never
measured. How to run the tests is in [README.md](README.md); the raw per-run JSON behind every table is in
[`baseline/`](baseline/).

> **Read this first: what these numbers are and are not.** They were measured on **one virtual CPU and
> 4 GB of RAM, shared by the load generator (k6), the Django server, PostgreSQL and Redis.** They are
> *not* production capacity and must not be quoted as such. A multi-core server will do better in
> absolute terms. What transfers are the **shapes** (where the knees are, what is CPU-bound, what a cache
> miss costs relative to a hit, which configuration choices fail) and the **ratios** between scenarios.
> Re-run on production-like hardware, ideally with k6 on a separate machine, before using any absolute
> number for capacity planning. Two runs of the same listing scenario agreed within ~10%; checkout runs
> vary about ±20% (register averaged 1.9–2.5 s across otherwise-identical runs). Treat differences smaller
> than that as noise.

## Summary

| | Finding | Confidence |
|---|---|---|
| 1 | One `daphne` process saturates a core at ~63–65 req/s of realistic product-listing traffic; p95 at 100 VUs is 1.15–1.28 s against the 500 ms target. | High (2 runs) |
| 2 | Serving the **same app** with gunicorn (WSGI, 1 process, 8 threads) on the same traffic gives 91 req/s and p95 358 ms (passes the target); on cache-hit traffic p95 66 ms vs 586 ms. Per-request CPU is ~2.6× lower. **Checkout does not benefit** (bound by password hashing). | High for light reads; not tested beyond 1 process |
| 3 | The 60 s list cache carries most of the capacity: cold cache is 24 req/s (p95 3.7 s). A cache flush under peak traffic is a latency cliff. | High |
| 4 | Checkout is CPU-bound by password hashing: PBKDF2 at 1,000,000 iterations = **289 ms per hash** (295 ms per login check). A single process tops out near 3 registrations or logins per second. | High |
| 5 | The brief's 4-URL listing mix is 98–100 % cache hits and overstates capacity by ~30 %; it also hides all database behaviour. | High |
| 6 | Every search request enqueues a Celery task, even on a cache hit (+56 % in-process cost); without a worker the queue grows unboundedly. | Medium |
| 7 | `CONN_MAX_AGE>0` under ASGI **breaks** at 100 concurrent requests (HTTP 500 "too many clients already") and gives no speed-up. Keep 0 or use a pooler. | High |
| 8 | A slow payment gateway (500 ms) only slows the initiate step; it does not stall other requests. | Medium-high |

## Method

* **Hardware/software:** 1 vCPU, 4 GB; PostgreSQL 16 with default configuration (`max_connections=100`);
  Redis; k6 v2.4.0 on the same host (it used 1–15 % of the core).
* **Application:** `core.settings.loadtest` (production-shaped: `DEBUG=False`, real DB and Redis cache,
  real throttle classes with ceilings lifted, instant stub payment gateway, no real email). Served as
  production does per `docker-compose.prod.yml`: **one `daphne` process**
  (`daphne core.asgi:application`). The gunicorn runs use `gunicorn core.wsgi:application --workers 1
  --threads 8` on the same box, same settings, same data. No Celery worker was running (tasks queue to
  Redis, as in production, but nothing consumes them).
* **Data:** `seed_loadtest --products 5000`: 5,000 products, 10,032 variants, 21 categories, 13 brands,
  full-text search vectors rebuilt, `ANALYZE` run. 1,208 products match the search term "سرم".
* **Traffic:** the brief's stage profiles. Listing: 30 s→20 VUs, 1 m at 20, 30 s→100, 1 m at 100, 30 s→0
  (each VU sleeps 1 s between requests, so N VUs offer roughly N req/s if the server keeps up). Checkout:
  30 s→10, 2 m at 10, 30 s→0, one brand-new user per iteration.
* **Per-stage numbers** come from tagging each request with the stage it was sent in (`lib/stages.js`).
  Latencies are in milliseconds. "CPU busy / app proc" is the share of the one core in use over the stage
  (whole machine / the `daphne` process). See the caveat under *Measurement notes*.
* **Cache hit ratio** was sampled with `redis-cli monitor` for 10 s in the steady stages, counting reads
  versus fills of the list-cache key.

## Product listing (daphne, as in production)

### Realistic mix (diverse paging, categories, brands, sorting, search terms, filters, price ranges)

Run 1:

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max | CPU busy / app proc |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 20 | 285 | 9.5 | 0.00 | 28 | 24 | 72 | 104 | 117 | 26% / 16% |
| steady_20 | 20 | 1,162 | 19.4 | 0.00 | 28 | 17 | 89 | 193 | 357 | 33% / 22% |
| spike_up | 100 | 1,321 | 44.0 | 0.00 | 338 | 285 | 981 | 1204 | 1363 | 77% / 53% |
| steady_100 | 100 | 3,774 | 62.9 | 0.00 | 586 | 540 | 1282 | 1405 | 1591 | 90% / 65% |
| ramp_down | 0 | 1,302 | 43.4 | 0.00 | 227 | 144 | 807 | 904 | 947 | 65% / 47% |
| **whole test** | | 7,878 | 37.3 | 0.00 | 380 | 277 | 1154 | 1353 | 1591 | |

Run 2 (repeat, to show run-to-run variance):

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max | CPU busy / app proc |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 20 | 280 | 9.3 | 0.00 | 41 | 33 | 107 | 145 | 150 | 29% / 17% |
| steady_20 | 20 | 1,165 | 19.4 | 0.00 | 28 | 16 | 101 | 171 | 219 | 34% / 22% |
| spike_up | 100 | 1,599 | 53.3 | 0.00 | 108 | 60 | 381 | 495 | 573 | 64% / 44% |
| steady_100 | 100 | 3,901 | 65.0 | 0.00 | 530 | 483 | 1150 | 1538 | 1672 | 90% / 64% |
| ramp_down | 0 | 1,175 | 39.2 | 0.00 | 378 | 339 | 808 | 983 | 1224 | 74% / 52% |
| **whole test** | | 8,154 | 38.6 | 0.00 | 335 | 215 | 1012 | 1468 | 1672 | |

Cache hit ratio in this mix: ~67 % in the 20-VU stage and ~84 % in the 100-VU stage (so a realistic share
of requests reach PostgreSQL). PostgreSQL committed ~10,100 transactions per run.

* The system is healthy at 20 VUs (about 19.4 req/s, p95 89–101 ms) and **saturates between 20 and 100**:
  at 100 VUs only ~63–65 req/s are served while ~100/s are offered, latency climbs ~6×, and the process is
  pinned (daphne ≈ 65 % of the core, machine ≈ 90 %).
* The p95 `<500 ms` target is **not met** (whole-test p95 1,154 / 1,012 ms). The error-rate target is met
  (0 %).
* All four query types degrade together (by-kind p95 within ~15 % of each other): the bottleneck is the
  shared request path, not one slow query type.

### The brief's 4-URL mix (kept for comparison)

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max | CPU busy / app proc |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 20 | 285 | 9.5 | 0.00 | 10 | 6 | 21 | 68 | 109 | 14% / 10% |
| steady_20 | 20 | 1,186 | 19.8 | 0.00 | 11 | 7 | 30 | 53 | 94 | 20% / 16% |
| spike_up | 100 | 1,704 | 56.8 | 0.00 | 21 | 12 | 67 | 96 | 133 | 47% / 38% |
| steady_100 | 100 | 4,949 | 82.5 | 0.00 | 209 | 154 | 586 | 948 | 1098 | 81% / 63% |
| ramp_down | 0 | 1,462 | 48.7 | 0.00 | 110 | 55 | 384 | 561 | 610 | 57% / 46% |
| **whole test** | | 9,620 | 45.5 | 0.00 | 130 | 48 | 510 | 729 | 1098 | |

98–100 % cache hits, and PostgreSQL did only **375 transactions in the whole run** (vs ~10,100 for the
realistic mix). It reports 82.5 req/s at 100 VUs where realistic traffic manages 63–65: it overstates
capacity by about 30 % and says nothing about search or filter queries. `search` is visibly slower than
the other fully-cached kinds (p95 544 vs 488 ms; avg 156 vs ~120 ms).

### Cold cache (every request forced to miss; the worst case)

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max | CPU busy / app proc |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 20 | 272 | 9.1 | 0.00 | 64 | 46 | 162 | 245 | 269 | 39% / 22% |
| steady_20 | 20 | 968 | 16.1 | 0.00 | 242 | 183 | 617 | 1188 | 1387 | 74% / 42% |
| spike_up | 100 | 728 | 24.3 | 0.00 | 1463 | 1471 | 2930 | 3497 | 4435 | 95% / 54% |
| steady_100 | 100 | 1,449 | 24.1 | 0.00 | 3190 | 3213 | 3712 | 3942 | 5109 | 100% / 58% |
| ramp_down | 0 | 639 | 21.3 | 0.00 | 1399 | 1071 | 3213 | 3342 | 3399 | 97% / 55% |
| **whole test** | | 4,090 | 19.3 | 0.00 | 1671 | 1524 | 3532 | 3776 | 5109 | |

Throughput collapses to ~24 req/s with the machine at 100 % CPU, avg 3.2 s, p95 3.7 s. This is what a
cache flush, a deploy, or a key-space change looks like at peak.

| Mix (100-VU stage, daphne) | req/s | avg ms | p95 ms | p99 ms |
|---|--:|--:|--:|--:|
| brief (≈100 % hits) | 82.5 | 209 | 586 | 948 |
| realistic (~84 % hits), run 1 / run 2 | 62.9 / 65.0 | 586 / 530 | 1,282 / 1,150 | 1,405 / 1,538 |
| cold (0 % hits) | 24.1 | 3,190 | 3,712 | 3,942 |

## Same traffic, different server: gunicorn vs daphne

Identical application, settings, data, hardware and traffic; only the server process differs.

Realistic mix on gunicorn:

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 20 | 282 | 9.4 | 0.00 | 25 | 20 | 67 | 103 | 155 |
| steady_20 | 20 | 1,178 | 19.6 | 0.00 | 15 | 5 | 55 | 86 | 153 |
| spike_up | 100 | 1,686 | 56.2 | 0.00 | 33 | 14 | 133 | 208 | 360 |
| steady_100 | 100 | 5,448 | 90.8 | 0.00 | 99 | 48 | 358 | 496 | 741 |
| ramp_down | 0 | 1,547 | 51.6 | 0.00 | 38 | 13 | 159 | 265 | 409 |
| **whole test** | | 10,175 | 48.0 | 0.00 | 67 | 25 | 290 | 431 | 741 |

(Same cache behaviour as the daphne runs: ~68 % / ~83 % hits. At 100 VUs the machine was ~84 % busy, ~46 %
of it the gunicorn process.)

Brief (cache-hit) mix on gunicorn:

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 20 | 288 | 9.6 | 0.00 | 4 | 3 | 7 | 30 | 44 |
| steady_20 | 20 | 1,191 | 19.9 | 0.00 | 5 | 4 | 8 | 15 | 52 |
| spike_up | 100 | 1,726 | 57.5 | 0.00 | 5 | 4 | 10 | 15 | 28 |
| steady_100 | 100 | 5,890 | 98.2 | 0.00 | 16 | 7 | 66 | 131 | 229 |
| ramp_down | 0 | 1,616 | 53.9 | 0.00 | 8 | 5 | 19 | 43 | 237 |
| **whole test** | | 10,745 | 50.8 | 0.00 | 11 | 5 | 45 | 117 | 237 |

| 100-VU stage | daphne | gunicorn | |
|---|--:|--:|---|
| realistic: req/s / avg / p95 | 62.9–65.0 / 530–586 / 1,150–1,282 | **90.8 / 99 / 358** | gunicorn passes the 500 ms p95 target |
| brief: req/s / avg / p95 | 82.5 / 209 / 586 | **98.2 / 16 / 66** | gunicorn is not saturated (98 of ~100 offered) |
| app-process CPU per request | ~7.6 ms (brief), ~9.8 ms (realistic) | ~2.9 ms (brief), ~5.1 ms (realistic) | ≈ 2.6× (brief), ≈ 1.9× (realistic) |

For scale, the cached listing view itself costs **1.3 ms** in-process (profiled with no server at all), so
most of the daphne figure is server-layer overhead, not application work.

**Checkout does not benefit** (below): 385 vs 415 checkouts and p95 2,565 vs 2,579 ms. That workload is
dominated by password hashing, which costs the same on either server.

Not tested, and relevant before acting on this: the app serves WebSockets (the chat and notification
consumers are routed in `core/asgi.py`), which need ASGI. So this is evidence to investigate, for example
plain HTTP on a WSGI/threaded server with only WebSocket traffic on daphne, not a recommendation to swap
the server. Gunicorn here was one process; behaviour with several
workers was not measured.

## Checkout (register → cart → shipping quote → order → initiate payment)

All 10-VU runs completed every checkout (0 aborted, 0 % failures). The brief's target (p95 < 1,000 ms) is
**not met**.

Variants spread across the catalogue (default):

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max | CPU busy / app proc |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 10 | 347 | 11.6 | 0.00 | 238 | 84 | 1216 | 1582 | 1657 | 84% / 71% |
| steady_10 | 10 | 1,405 | 11.7 | 0.00 | 650 | 262 | 2864 | 3267 | 3781 | 96% / 81% |
| ramp_down | 0 | 323 | 10.8 | 0.00 | 366 | 128 | 1885 | 2719 | 2787 | 76% / 64% |
| **whole test** | | 2,106 | 11.6 | 0.00 | 529 | 220 | 2579 | 3150 | 3781 | |

| step | Requests | Fail % | avg | p50 | p95 | p99 |
|---|--:|--:|--:|--:|--:|--:|
| register | 415 | 0.00 | 1885 | 1992 | 3155 | 3505 |
| cart_add | 415 | 0.00 | 225 | 230 | 497 | 645 |
| shipping_quote | 415 | 0.00 | 173 | 164 | 381 | 523 |
| order_create | 415 | 0.00 | 265 | 251 | 552 | 605 |
| payment_initiate | 415 | 0.00 | 136 | 121 | 314 | 386 |

415 checkouts completed (~2.3 per second overall). (Even a short 3-VU smoke run misses the 1,000 ms target: `register` alone takes ~0.7 s with almost no contention, so the target is unreachable for this flow unless registration cost changes or the target is split per step.) The machine is ~96 % busy with the daphne process at
~81 %.

* **`register` dominates**: avg 1,885 ms, p95 3,155 ms, while every other step averages 136–265 ms. Those
  other steps are mostly *waiting*: in an isolated 3-VU smoke run, cart/quote/order averaged 50–90 ms; at
  10 VUs they are 2–4× slower because they queue behind password hashing on the same core.
* Password hashing is `PBKDF2PasswordHasher`, **1,000,000 iterations: 289 ms per `make_password`, 295 ms
  per `check_password`** (in-process, median of 5). That is the floor of a registration **and of every
  password login**. One core can do at most ~3.4 of either per second, before any other work.

One hot variant (all shoppers buy the same item):

| Stage | VUs | Requests | req/s | Fail % | avg | p50 | p95 | p99 | max |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| ramp_up | 10 | 255 | 8.5 | 0.00 | 394 | 125 | 2072 | 2687 | 2704 |
| steady_10 | 10 | 1,220 | 10.2 | 0.00 | 778 | 302 | 3231 | 3322 | 3513 |
| ramp_down | 0 | 270 | 9.0 | 0.00 | 482 | 210 | 2465 | 3251 | 3277 |
| **whole test** | | 1,776 | 9.8 | 0.00 | 665 | 265 | 3203 | 3300 | 3513 |

| step | Requests | Fail % | avg | p50 | p95 | p99 |
|---|--:|--:|--:|--:|--:|--:|
| register | 349 | 0.00 | 2478 | 2931 | 3301 | 3365 |
| cart_add | 349 | 0.00 | 282 | 295 | 523 | 614 |
| shipping_quote | 349 | 0.00 | 196 | 220 | 316 | 366 |
| order_create | 349 | 0.00 | 292 | 321 | 475 | 565 |
| payment_initiate | 349 | 0.00 | 131 | 127 | 259 | 318 |

349 vs 415 checkouts: within the ±20 % run-to-run noise (`register` itself, which doesn't depend on the
variant, moved 1,885 → 2,478 ms between these two runs). **No contention effect was detectable.** That is
expected with one process: stock-row locking (`select_for_update`) only matters when requests actually
overlap in the database, so this question needs a multi-worker run on multi-core hardware.

With a 500 ms payment-gateway delay (`STUB_GATEWAY_DELAY_MS=500`, models a slow real gateway):

| step | Requests | Fail % | avg | p50 | p95 | p99 |
|---|--:|--:|--:|--:|--:|--:|
| register | 334 | 0.00 | 2289 | 2604 | 3308 | 3383 |
| cart_add | 334 | 0.00 | 245 | 243 | 474 | 712 |
| shipping_quote | 334 | 0.00 | 175 | 172 | 317 | 415 |
| order_create | 334 | 0.00 | 262 | 276 | 444 | 521 |
| payment_initiate | 334 | 0.00 | 625 | 614 | 728 | 853 |

`payment_initiate` rose to avg 625 ms (+~490 ms, exactly the injected delay) while `cart_add`, `quote` and
`order_create` stayed at 245 / 175 / 262 ms (baseline 225 / 173 / 265). 334 checkouts completed (−20 %,
inside the noise band). I had suspected a blocking gateway call would stall *every* request on the single
server thread; the data refutes that: Django's ASGI handler gives each request its own thread, so waiting
on the gateway overlaps with other work. The cost is borne by the initiating request only (and it holds a
thread and DB connection for the duration).

Checkout on gunicorn (same traffic): 385 checkouts, steady-stage p95 2,641 ms: no meaningful change.

## Other experiments

**Persistent DB connections (`CONN_MAX_AGE=60`, cold listing mix).** The brief's "connection pooling"
question. No speed-up (24.0 vs 24.1 req/s, identical latency), **and 11 % of requests failed in the
100-VU stage** (4.4 % overall). Reproduced and captured the cause: 123 requests returned HTTP 500 with
`FATAL: sorry, too many clients already` (PostgreSQL `max_connections=100`; 66 connections open at the
sample point). Under ASGI each request runs in its own thread and persistent connections accumulate
rather than being reused. The production default (`0`, a connection per request) is the safe one. If
connection setup ever becomes the bottleneck, use a pooler (PgBouncer, or the driver's built-in pool),
not `CONN_MAX_AGE`. (Unmeasured risk: with `0`, more than ~100 *simultaneously in-flight* requests could hit
the same `max_connections` ceiling; the 100-VU runs sat right at that edge without failing.)

**The real rate limits.** With the production throttle rates (`LOADTEST_KEEP_THROTTLES=true`, 20 VUs,
45 s): **87 % of requests failed** (HTTP 429), the first ~100 succeeded and everything else was rejected
within the minute. This is why the load-test settings lift the ceilings: with the limits on, the brief's
script measures the rate limiter, not the application.

**Micro-benchmarks** (in-process, nothing else running): cached listing 1.26 ms; cached *search* listing
1.97 ms (+56 %: the Celery enqueue); uncached listing 24.4 ms (19× a hit).

## Findings for follow-up

None of these was fixed; fixing them is outside this task. Ordered by value.

1. **Investigate the server layer (daphne/ASGI) for the HTTP API.** ~2.6× CPU per cached request and a
   3–9× p95 difference on identical traffic. Needs: multi-worker and multi-core measurements, checking
   how the WebSocket requirement (chat, notifications) can be kept, and a repeat on real hardware. Evidence only so far.
2. **Capacity is one core per process.** Whatever server is used, run enough processes for the target
   traffic; today's production topology is a single `daphne` process (`docker-compose.prod.yml`).
3. **Protect the list cache.** It is worth ~3× capacity; a flush or restart at peak causes a cliff
   (p95 3.7 s). Consider warming popular keys after deploy, a longer TTL, or serving stale while
   refreshing.
4. **Plan login/registration capacity around 290 ms of CPU each.** A login surge is bounded at ~3 per
   second per process. Do not lower the iteration count to fix this; scale processes, or review hashing
   parameters deliberately as a security decision.
5. **Search requests enqueue a Celery task each, even on cache hits**, and the queue is unbounded when no
   worker consumes it (886–2,686 tasks per 3.5-minute listing run here, depending on the mix; one welcome-email task per registration in checkout runs). Check the worker keeps up, and consider
   sampling or batching the search log.
6. **Do not enable `CONN_MAX_AGE` without a pooler** (finding above).
7. **The anonymous rate limit (100/min per IP) is shared by everyone behind one address** (offices,
   mobile carrier NAT). A single SPA page view makes several API calls, so a shared IP can exhaust it
   quickly. Not measured as a customer-facing problem here; worth checking against real traffic.
8. **Stock-lock contention is still untested.** Re-run `checkout-flow.js` with `VARIANT_MODE=hot` against
   a multi-worker deployment.

## Deviations from the brief, and why

* **Throttle ceilings lifted, gateway stubbed** (above): without these the numbers would describe the rate
  limiter and a gateway.
* **Listing script has three query mixes**; the brief's literal four URLs are `QUERY_MIX=brief`.
* **Checkout goes one step past the brief's sketch** (shipping quote, order creation, then initiate
  payment), because initiating a payment needs an order.
* **Thresholds are the brief's** (`p95<500 ms` listing, `<1000 ms` checkout, `<1 %` errors). They are
  placeholders, not agreed targets.

## Measurement notes and limits

* **CPU attribution.** With `CONN_MAX_AGE=0` every request forks a short-lived PostgreSQL backend that
  exits before my 5 s CPU sampler sees it, so "Postgres CPU" is under-reported (it read ~1 %). Use whole-
  machine busy % minus the long-lived processes: the remainder (about 14 % at 100 VUs realistic, about
  38 % cold) is PostgreSQL backends plus kernel time. Statements here that rely on CPU use the
  whole-machine and `daphne`/gunicorn process figures only.
* **k6 shares the core** (1–15 %), so server numbers are slightly pessimistic.
* **Single runs:** only the realistic listing mix was repeated. Everything else is one run.
* **The sandbox was reset once mid-session** (clock jump, services down); the affected runs were redone
  from a clean state. Checkout runs were made on a fresh process each time.
* No Celery worker, no real SMTP/SMS, and a stubbed gateway (no real gateway latency except in the
  explicit 500 ms experiment).

## Reproducing

```bash
# server (see README.md for full setup), one process like production
LOADTEST_ALLOW=true DJANGO_SETTINGS_MODULE=core.settings.loadtest daphne -b 127.0.0.1 -p 8000 core.asgi:application
# the comparison server
LOADTEST_ALLOW=true DJANGO_SETTINGS_MODULE=core.settings.loadtest \
  gunicorn core.wsgi:application -b 127.0.0.1:8000 --workers 1 --threads 8 --worker-class gthread

redis-cli flushall                       # clean cache + Celery queue before every run
k6 run product-listing.js -e QUERY_MIX=realistic     # also: brief, cold
k6 run checkout-flow.js                              # also: -e VARIANT_MODE=hot
STUB_GATEWAY_DELAY_MS=500 <start server>             # then run checkout-flow.js
DB_CONN_MAX_AGE=60 <start server>                    # connection-reuse experiment
LOADTEST_KEEP_THROTTLES=true <start server>          # observe the real rate limits
```
