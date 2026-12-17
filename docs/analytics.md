# Analytics: self-hosted Plausible Community Edition

## Decision

| Option | Verdict |
|---|---|
| GA4 | Rejected. The audience is in Iran, where access to Google services is not dependable, so traffic risks being significantly undercounted. This is a risk judgement, not a measurement. It also sets cookies and sends visitor data to a third party. |
| Matomo | Rejected. Heavier to run, and its self-hosted funnel reports are a paid plugin. |
| **Plausible CE** | **Chosen.** Runs on our own server, no cookies, small to operate. |

Limit to know about: Community Edition has **no funnel reports and no revenue
goals** (cloud only). Custom events and goal conversion counts work. If funnel
reports become a requirement, revisit this.

## How it works

- The tracker is the official `@plausible-analytics/tracker` package, bundled
  with the app. No separate script to block or fail to load, and `index.html`
  is unchanged.
- Events go to `/stats/api/event` on the site's own origin. A path is less
  likely to be blocked than an `analytics.` subdomain; blockers can still do it,
  so treat the numbers as a lower bound.
- All calls go through `frontend/src/utils/analytics.js`.
- Not sent: `/admin` traffic, query parameters other than campaign tags,
  password-reset tokens, order ids in page URLs.
- `localhost` is never tracked, and automated browsers (Playwright) are ignored.

## Funnel events

| Event | When | Properties |
|---|---|---|
| `view_item` | Product data loaded on the product page | `product_id`, `product_name`, `category`, `price` |
| `add_to_cart` | The server accepted an add through `CartContext` | `variant_id`, `quantity`, `price` |
| `begin_checkout` | Checkout page shown with a non-empty cart | `items`, `total` |
| `purchase` | Confirmation page of a paid order, once per browser, within 24 h of ordering | `order_number`, `total`, `items` |

`price` and `total` are **integer Rial**. Add each event name as a goal in the site settings.

Known gaps:

- `purchase` is counted in the browser. A customer who pays but never reaches the
  confirmation page is missed. The order database is the record of revenue.
- Wishlist "move to cart" uses another endpoint and sends no `add_to_cart`.
- Plausible CE cannot sum property values or show funnels.

## First-time setup (staging, then production)

1. Server needs about 2 GB of spare RAM and a CPU with SSE 4.2 or NEON (ClickHouse).
2. In `.env.staging` set `PLAUSIBLE_SECRET_KEY_BASE` (`openssl rand -base64 48`)
   and `STAGING_PLAUSIBLE_DOMAIN`. In `.env.prod` the second one is
   `VITE_PLAUSIBLE_DOMAIN`. Use a different key per environment.
3. Deploy. The frontend must be rebuilt for the domain to take effect.
4. Open an SSH tunnel: `ssh -L 8101:127.0.0.1:8101 user@server` (production: 8001).
5. Visit `http://localhost:8101`, create the first account (do this right away),
   then add a site with exactly the domain from step 2.

The images come from Docker Hub and `ghcr.io`. Check the server can pull them:
`docker compose --env-file .env.staging -f docker-compose.staging.yml pull plausible plausible_db plausible_events_db`

## Staging verification

- [ ] Landing page and several in-app navigations each show as one pageview.
- [ ] Visits from two different networks count as two visitors. If everything is
      one visitor, the TLS proxy in front is not sending `X-Forwarded-For`.
- [ ] Opening a reset-password link shows `/reset-password/:uid/:token`.
- [ ] `/admin` pages do not appear.
- [ ] With `plausible` stopped, browsing and checkout behave normally.

## Operations

- Analytics data is **not** covered by `scripts/backup-db.sh`.
- To receive custom events as conversions, add each event name as a goal in the
  site settings.
- Upgrade by following the release notes of `plausible/community-edition`.

## In-platform funnel (Admin → Analytics)

`GET /api/dashboard/admin/conversion-funnel/` counts from our own database, so
blockers do not affect it: carts with an add → orders created → orders paid.

- Cart activity comes from `cart.CartAddEvent`, not `CartItem` (items are deleted
  once payment succeeds). It starts at deploy; earlier periods show "—".
- Period totals, not a cohort. Retried payments create extra orders.
- Product views are not included. A view → purchase funnel would need the
  Plausible Stats API: a possible later addition.
