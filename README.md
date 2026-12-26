# chiz — Persian cosmetics and skincare e-commerce platform

A Persian (RTL) cosmetics and skincare e-commerce platform for the Iranian market, built on Django
REST Framework and React/Vite, with Iranian payment gateway (ZarinPal, Zibal, IDPay) and shipping
carrier integrations, SMS, email and in-app notifications, and an admin dashboard.

> **Localisation status:** the page layout is right-to-left, prices are shown in Toman, dates in the
> Jalali calendar, and backend messages, emails and SMS are translated to Persian. **Much of the
> storefront's interface text is still hardcoded in English.**

## Features at a glance

**Shopping**

- Catalogue with variants (shade, size), each with its own price, stock and SKU
- Persian-aware full-text search, suggestions and faceted filters
- Guest cart, merged into the account at login. **Checkout requires an account**
- Wishlist with price-drop alerts, back-in-stock alerts, photo reviews with moderation
- Related, frequently-bought-together, recently viewed and home-page recommendations
- Blog, contact form, live support chat, referrals and newsletter

**Accounts**

- Sign in with a phone number and SMS code, or email and password, with login lockout
- Saved addresses, order history and tracking, PDF invoices, reorder, refund requests
- **Payment History** (Account → Payment History): a read-only list of the customer's gateway
  transactions. No card data is collected or stored

**Payments, shipping and promotions**

- Redirect payments through ZarinPal, Zibal or IDPay, with admin-selected gateway, fallback order
  and reconciliation of stuck payments
- Shipping quotes from table rates. SnapBox and AloPeyk have API integrations; Iran Post and Tipax
  shipments are booked manually. **All carriers start inactive**
- Coupons (usage limits, category and product restrictions) and flash sales

**Notifications**

- SMS (Kavenegar) and email for order, payment, shipment, stock and price events, with user
  preferences and a delivery log
- An in-app notification bell and feed exist, but **no event currently writes to them**
  ([ADR folder](backend/docs/adr/README.md), notification architecture)

**Administration**

- Dashboard for orders, products, categories, brands, coupons, users, reviews, messages, chat and
  blog, with sales analytics and a conversion funnel
- **API only, no dashboard screen:** bulk price updates, product import and export
  ([guide](backend/docs/bulk-product-import.md)), inventory alerts, best-selling variants and coupon
  usage reports

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, Django, Django REST Framework, SimpleJWT, drf-spectacular |
| Realtime | Django Channels on Daphne (chat, notifications) |
| Database | PostgreSQL 15, including full-text search |
| Background jobs | Celery worker and beat, `django-celery-beat`, Redis broker |
| Caching and sessions | Redis (`django-redis`), separate from its Channels and Celery use |
| Security | django-axes (lockout), django-csp (CSP, report-only), admin IP allowlist |
| Documents and images | WeasyPrint (invoices), django-imagekit |
| Frontend | React 19, Vite, React Router, Tailwind CSS |
| Frontend data and forms | TanStack Query, react-hook-form, zod (adopted in part of the app) |
| Monitoring | Sentry (backend and browser) |
| Analytics | Self-hosted Plausible |
| Testing | pytest, Vitest, Playwright, k6 |
| Delivery | Docker Compose, nginx, GitHub Actions |

## Project structure

```
backend/
  core/           Settings, URLs, health checks, security middleware, Celery app, Jalali helpers
  accounts/       Users, phone OTP and password login, lockout, password reset, newsletter
  shop/           Products, variants, categories, brands, search, reviews, stock alerts
  cart/           Guest and user carts, coupon application
  order/          Checkout, server-side pricing, stock locking, status changes, invoices
  payments/       Gateway integrations, payment verification and reconciliation, refund requests
  shipping/       Carrier providers, table rates, shipments and tracking polls
  promotions/     Coupons, redemption limits, flash sales
  notifications/  SMS and email dispatch, templates, preferences, delivery log, in-app feed
  dashboard/      Customer account APIs and admin APIs (reports, bulk operations)
  blog/           Articles, comments, product tags
  chat/           Support chat over WebSocket
  contact/        Contact-form messages
frontend/         React storefront and admin dashboard
deploy/           nginx reverse proxy and Plausible configuration
scripts/          Rolling deploy, database backup and restore
docs/             Deployment, backups, analytics, runbooks, security
```

## Getting started

Use Docker, or run the services yourself. Both start from the same environment file.

```bash
git clone <repository-url> chiz && cd chiz
cp .env.dev.example .env.dev
```

### Option A: Docker Compose

```bash
docker compose -f docker-compose.dev.yml up --build
```

This starts PostgreSQL, Redis, the backend (migrations run automatically), the Celery worker and
beat, and the Vite dev server. In a second terminal, load demo data:

```bash
docker compose -f docker-compose.dev.yml exec backend python manage.py seed_e2e
docker compose -f docker-compose.dev.yml exec backend python manage.py seed_blog
docker compose -f docker-compose.dev.yml exec backend python manage.py createsuperuser
```

Storefront: <http://localhost:3000>. API: <http://localhost:8000/api/>.

### Option B: without Docker

You need Python 3.11, Node.js 22 (or 20.19+), PostgreSQL 15+, Redis 7, GNU gettext and Pango.
On Debian or Ubuntu the libraries are:

```bash
sudo apt-get install gettext libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core
```

PostgreSQL needs a `postgres` user with password `postgres` (or change `.env.dev`). Start PostgreSQL
and Redis, then, from the repository root:

```bash
python3.11 -m venv .venv          # at the root, so Docker builds do not copy it
source .venv/bin/activate
pip install -r backend/requirements.txt
```

Every backend terminal needs the virtualenv and these variables. Django does **not** read
`.env.dev` by itself:

```bash
source .venv/bin/activate
set -a; source .env.dev; set +a
export DATABASE_HOST=localhost REDIS_HOST=localhost FRONTEND_URL=http://localhost:5173
cd backend
```

Terminal 1, set up once and run the API:

```bash
python manage.py migrate
python manage.py compilemessages      # Persian messages
python manage.py seed_e2e             # demo catalogue, a customer, one shipping carrier
python manage.py seed_blog
python manage.py createsuperuser
python manage.py runserver
```

Terminals 2 and 3, background jobs:

```bash
celery -A core worker --loglevel=info
```

```bash
celery -A core beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler
```

Terminal 4, the storefront, from the repository root:

```bash
cd frontend
npm ci
npm run dev
```

Storefront: <http://localhost:5173>. API: <http://localhost:8000/api/>.

### Logging in with a phone number (OTP)

**In development no SMS is sent. The code is printed in the backend's output.**

1. Open `/login` and choose phone sign-in.
2. Enter a number such as `09120000001`. A new number creates a new account.
3. Find the line starting `[DEV SMS]`; the six digits at the end are the code. The message is
   usually in Persian.
   - Docker: `docker compose -f docker-compose.dev.yml logs backend | grep "DEV SMS"`
   - Without Docker: look at the `runserver` terminal.
4. Enter the code within 2 minutes. A new one can be requested after 60 seconds.

The code is printed by the **backend**, not the Celery worker.

### Demo accounts

| Who | Email | Password |
|---|---|---|
| Customer (from `seed_e2e`) | `e2e-customer@example.com` | `E2e-Test-Passw0rd!` |
| Admin (from `createsuperuser`) | yours | yours |

Log in as the superuser and open `/admin` for the dashboard. Django's own admin is at
<http://localhost:8000/admin/>.

### Good to know

- **Emails** are printed to the output of whichever process sends them, usually the Celery worker.
- **Payments** use gateway sandboxes by default and need internet access to them.
- **Shipping:** `seed_e2e` enables Iran Post with a Tehran rate only. Checkout to another province
  has no options until you add rates.
- **Product images** are not seeded; upload them in the dashboard.
- **Search** the demo catalogue in Persian (for example `سرم`); it has few Latin product names.
- **"Continue with Google"** on the sign-in page is a placeholder and does nothing useful.
- **API docs:** <http://localhost:8000/api/schema/swagger/>.

### Checking that Celery works

With the worker and beat running, queue the debug task (prefix with
`docker compose -f docker-compose.dev.yml exec backend` under Docker):

```bash
python manage.py shell -c "from core.celery import debug_task; debug_task.delay()"
```

The worker should log `Task core.celery.debug_task[...] succeeded`, and beat
`beat: Starting...`.

### Tests

```bash
cd backend && pytest                 # needs PostgreSQL and Redis
cd frontend && npx vitest run
cd frontend && npm run lint          # currently reports many existing errors
```

Two backend tests fail at present: the Persian `.po` file is missing some labels, and
`seed_loadtest.py` bypasses slug generation.

For the browser tests see [`frontend/playwright.config.ts`](frontend/playwright.config.ts); for load
tests, [`backend/loadtests/README.md`](backend/loadtests/README.md) (never against production).

## Environment variables

Development needs only [`.env.dev.example`](.env.dev.example). Staging has a commented template,
[`.env.staging.example`](.env.staging.example). There is no production template; production reads
`.env.prod`.

### Required in production

| Variable | Purpose |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `core.settings.production` |
| `SECRET_KEY` | Django and JWT signing key |
| `DATABASE_NAME`, `DATABASE_USER`, `DATABASE_PASSWORD`, `DATABASE_HOST` | PostgreSQL (`DATABASE_PORT` defaults to 5432) |
| `REDIS_HOST` | `redis` under Compose (`REDIS_PORT` defaults to 6379) |
| `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` | API hosts and the storefront's origin |
| `FRONTEND_URL` | Storefront address, used in emails, payment redirects, RSS and the sitemap |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | SMTP (`EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` optional) |
| `KAVENEGAR_API_KEY`, `KAVENEGAR_SENDER_LINE` | Needed to send SMS, including login codes |
| `PLAUSIBLE_SECRET_KEY_BASE` | For the Plausible container |

### Optional, by area

| Area | Variables (default) |
|---|---|
| Payments | `DEFAULT_PAYMENT_GATEWAY` (`zarinpal`), `ZARINPAL_MERCHANT_ID`, `ZARINPAL_SANDBOX` (**`True`**), `ZIBAL_MERCHANT_ID`, `IDPAY_API_KEY`, `IDPAY_SANDBOX` (**`True`**), `PAYMENT_RECONCILIATION_THRESHOLD_MINUTES` (30) |
| SnapBox | `SNAPBOX_API_KEY`, `SNAPBOX_SANDBOX` (**`True`**), `SNAPBOX_CUSTOMER_WALLET_TYPE`, `SNAPBOX_DEFAULT_DELIVERY_CATEGORY`, `SNAPBOX_PICKUP_` + `ADDRESS`, `CITY`, `CONTACT_NAME`, `CONTACT_PHONE`, `LATITUDE`, `LONGITUDE` |
| AloPeyk | `ALOPEYK_API_KEY`, `ALOPEYK_API_BASE_URL`, `ALOPEYK_DEFAULT_TRANSPORT_TYPE`, `ALOPEYK_PICKUP_` + `CITY`, `CONTACT_NAME`, `CONTACT_PHONE`, `LATITUDE`, `LONGITUDE` |
| Post and Tipax | `IRAN_POST_ACCOUNT_NUMBER`, `TIPAX_ACCOUNT_USERNAME`, `TIPAX_ACCOUNT_PASSWORD` |
| OTP and sessions | `OTP_CODE_TTL_SECONDS` (120), `OTP_MAX_VERIFICATION_ATTEMPTS` (5), `OTP_RESEND_COOLDOWN_SECONDS` (60; the login page assumes 60), `SESSION_COOKIE_AGE` (2 weeks), `SMS_PROVIDER_CLASS` |
| Redis databases | `REDIS_DB_CHANNELS` (0), `REDIS_DB_CELERY` (1), `REDIS_DB_CACHE` (2), `REDIS_DB_SESSIONS` (3) |
| Security | `ADMIN_URL` (`admin/`), `ADMIN_IP_ALLOWLIST` (off), `ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES`, `TRUST_X_FORWARDED_FOR` (`False`), `TRUSTED_PROXY_COUNT` (1), `CSP_REPORT_ONLY` (`True`), `CSP_REPORT_URI`, `SECURE_SSL_REDIRECT` (`True`) |
| Sentry | `SENTRY_DSN` (off), `SENTRY_TRACES_SAMPLE_RATE` (0.1), `ENVIRONMENT` (`production`) |
| Business rules | `ABANDONED_CART_THRESHOLD_HOURS` (24), `PERSONAL_COUPON_VALID_DAYS` (30), `REVIEW_AUTO_APPROVE_VERIFIED_PURCHASES` (`True`), `REQUIRE_REGULATORY_VERIFICATION` (`False`) |
| One-off migration | `MONEY_REBASELINE_CONFIRMED` (see the currency ADR before setting) |
| Backups | `S3_BACKUP_BUCKET`, `S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`, `BACKUP_LOCAL_DIR` ([guide](docs/backups.md)) |

Test and load-test only: `E2E_USER_EMAIL`, `E2E_USER_PASSWORD`, `LOADTEST_ALLOW`, `LOADTEST_KEEP_THROTTLES`,
`DB_CONN_MAX_AGE`, `STUB_GATEWAY_DELAY_MS`.

**Sandbox flags default to `True`.** Set them to `False` in production, or no real money moves.

### Frontend (fixed at build time; rebuild after changing)

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | API address (default `http://localhost:8000/api`) |
| `VITE_WS_URL` | WebSocket address (default `ws://localhost:8000`) |
| `VITE_SITE_URL` | Public storefront origin, for canonical and Open Graph URLs |
| `VITE_ALLOW_INDEXING` | `true` only on the real production site |
| `VITE_SITEMAP_URL` | Sitemap address, if not `<VITE_SITE_URL>/sitemap.xml` |
| `VITE_SENTRY_DSN`, `VITE_ENVIRONMENT` | Browser error tracking |
| `VITE_PLAUSIBLE_DOMAIN` | Site name in Plausible; empty means no tracking |

## Deployment

Read [docs/deployment.md](docs/deployment.md) first.

> **Set the API address before a production build.** `docker-compose.prod.yml` does not pass
> `VITE_API_BASE_URL` or `VITE_WS_URL`, so without them the storefront calls `localhost:8000`. Put
> both in `frontend/.env.production`. If the API is on another origin, also add it to `connect-src`
> in `frontend/nginx.conf` before enforcing the CSP.

```bash
docker compose --env-file .env.prod -f docker-compose.prod.yml up --build -d
```

## SEO

- **Sitemap:** `/sitemap.xml` covers products, categories, brands (`BrandSitemap`) and blog posts.
  URLs use the domain in `FRONTEND_URL`, not the API's.
- The sitemap is served by **Django**, and the shipped nginx config does not expose it on the
  storefront domain. Set `VITE_SITEMAP_URL` to its real address, or proxy it.
- **robots.txt** is generated at build time and **blocks all crawling by default**. It allows
  crawling only when `VITE_ALLOW_INDEXING=true` and `VITE_SITE_URL` is a public https address;
  private paths (cart, checkout, account, admin, login) stay disallowed.

## Analytics

Self-hosted Plausible rather than GA4, because Google services are not reliably reachable for this
audience. See [docs/analytics.md](docs/analytics.md).

## Further documentation

- [Architecture decision records](backend/docs/adr/README.md): why things are the way they are
- **Incidents start here:** [incident response](docs/runbooks/incident-response.md), and for payments
  [payment gateway outage](docs/runbooks/payment-gateway-outage.md)
- Other runbooks: [database restore](docs/runbooks/backup-restore-drill.md),
  [logging](docs/runbooks/logging.md), [payment alerting](docs/runbooks/payment-alerting.md),
  [Sentry](docs/runbooks/sentry.md), [uptime monitoring](docs/runbooks/uptime-monitoring.md)
- [Deployment](docs/deployment.md), [backups](docs/backups.md), [analytics](docs/analytics.md),
  [secrets audit](docs/security/secrets-audit.md)
- [Bulk product import](backend/docs/bulk-product-import.md)
- [API schema: conventions and audit status](backend/docs/openapi.md)

## License

See [LICENSE](LICENSE).
