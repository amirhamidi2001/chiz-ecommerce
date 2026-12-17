// The only module that talks to the analytics library (self-hosted Plausible).
// Rationale and operations: docs/analytics.md
//
// RULE: analytics is observability, never a dependency. Nothing here may throw,
// and no caller should await or branch on it.
import { init } from '@plausible-analytics/tracker';

// Same origin as the page; deploy/proxy/nginx.conf forwards it to Plausible.
const ENDPOINT = '/stats/api/event';

// Query parameters Plausible uses for campaign attribution. Every other one is
// dropped: tokens, search terms, payment authority.
const KEPT_PARAMS = ['ref', 'source', 'utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term'];

// Paths that carry a secret or a per-customer id.
const PATH_RULES = [
  [/^\/reset-password\/.*/i, '/reset-password/:uid/:token'],
  [/^\/order-confirmation\/.*/i, '/order-confirmation/:id'],
];

export function sanitizeUrl(value) {
  const url = new URL(value, window.location.origin);
  const rule = PATH_RULES.find(([pattern]) => pattern.test(url.pathname));
  const kept = new URLSearchParams(
    [...url.searchParams].filter(([name]) => KEPT_PARAMS.includes(name)),
  ).toString();
  return `${url.origin}${rule ? rule[1] : url.pathname}${kept ? `?${kept}` : ''}`;
}

// Runs on every pageview and custom event. Returning null sends nothing.
export function prepareRequest(payload) {
  // Staff use of the admin SPA is not customer traffic.
  if (/^\/admin(\/|$)/i.test(new URL(payload.u).pathname)) return null;
  return {
    ...payload,
    u: sanitizeUrl(payload.u),
    r: payload.r ? sanitizeUrl(payload.r) : payload.r,
  };
}

// Off unless a site domain was baked into the build (VITE_PLAUSIBLE_DOMAIN).
export function initAnalytics(domain = import.meta.env.VITE_PLAUSIBLE_DOMAIN) {
  if (!domain || window.plausible) return;
  try {
    init({
      domain,
      endpoint: ENDPOINT,
      // useAnalyticsPageviews sends them; leaving this on would count each twice.
      autoCapturePageviews: false,
      logging: false,
      transformRequest: prepareRequest,
    });
  } catch {
    // Analytics stays off.
  }
}

function send(...args) {
  try {
    if (window.plausible) window.plausible(...args);
  } catch {
    // Never let a tracking failure reach the caller (e.g. checkout).
  }
}

export function trackPageview() {
  send('pageview');
}

// props: non-personal values only (no names, phone numbers, emails, addresses).
export function trackEvent(eventName, props = {}) {
  send(eventName, { props });
}

// ── E-commerce funnel (docs/analytics.md) ────────────────────────────────────
// MONEY: every amount sent here (`price`, `total`) is the raw integer in RIAL,
// exactly as the API returns it (ADR 0001). Never Toman, never a formatted
// string: mixing units would silently corrupt any later sum (10x).
// Plausible stores property values as text and applies no currency rules to
// them. Its `revenue` field is a paid cloud feature and is deliberately unused.

// A malformed payload must not break the page that reports it.
function track(name, buildProps) {
  try {
    trackEvent(name, buildProps());
  } catch {
    // Drop the event.
  }
}

export function trackViewItem(product) {
  track('view_item', () => ({
    product_id: product.id,
    product_name: product.name,
    category: product.category?.name,
    price: product.price,
  }));
}

// The price comes from the server's cart line, i.e. what was really added.
export function trackAddToCart(cart, variantId, quantity) {
  track('add_to_cart', () => ({
    variant_id: variantId,
    quantity,
    price: cart?.items?.find((item) => item.variant?.id === variantId)?.unit_price,
  }));
}

export function trackBeginCheckout(cart) {
  track('begin_checkout', () => ({ items: cart.items.length, total: cart.subtotal }));
}

// An allowlist, not "anything but pending": a failed payment leaves the order
// `cancelled`. Payment success is what moves it to `processing`.
const PAID_STATUSES = ['processing', 'shipped', 'delivered'];
// Stops an old order being counted when first opened on another device.
const PURCHASE_WINDOW_MS = 24 * 60 * 60 * 1000;
// Fallback for browsers where storage is blocked.
const trackedPurchases = new Set();

export function trackPurchase(order) {
  if (!order || !PAID_STATUSES.includes(order.status)) return;
  if (!(Date.now() - Date.parse(order.created_at) < PURCHASE_WINDOW_MS)) return;

  // localStorage, not sessionStorage: it also covers a new tab or a restart.
  const key = `purchase_tracked_${order.order_number}`;
  if (trackedPurchases.has(key)) return;
  try {
    if (window.localStorage.getItem(key)) return;
    window.localStorage.setItem(key, '1');
  } catch {
    // Blocked or full: the in-memory set still covers this page load.
  }
  trackedPurchases.add(key);

  track('purchase', () => ({
    order_number: order.order_number,
    total: order.total,
    items: order.items.length, // order lines, not units
  }));
}
