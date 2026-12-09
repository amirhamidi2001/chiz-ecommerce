# ADR 0005 — Content-Security-Policy: Django pages via django-csp, storefront via nginx

| | |
|---|---|
| **Status** | **Accepted (report-only)** — D1–D3 implemented; nothing is enforced yet. Enforcing is a later, separate switch (§6) |
| **Date** | 2026-12-05 |
| **Scope** | `backend/requirements.txt`, `core/settings/{base,production}.py`, `core/tests/test_csp.py`; `frontend/nginx.conf` |
| **Related** | ADR 0004 (same deployment facts: static SPA behind bare nginx, API on a separate origin) |

---

## 1. Context

No CSP header was sent anywhere. The task was to add `django-csp` with directives matching this
project's real resource footprint. Auditing that footprint showed the request rested on one
assumption that does not hold:

> **`django-csp` only sets headers on responses Django produces.** The React storefront's
> `index.html` is served by the separate nginx container (`frontend/nginx.conf`); Django never sees
> that request. Everything that makes the footprint interesting — the CDN stylesheet, the
> WebSocket, the images, the Maps iframe — lives in *that* document. So a Django-side policy
> cannot protect the storefront, however carefully its directives are written.

What Django does serve to browsers: the admin (HTML), the JSON API, `sitemap.xml`, the
`/share/product/` crawler preview, and the drf-spectacular docs pages.

## 2. Decision

**D1 — Django policy (implemented).** `CONTENT_SECURITY_POLICY` in `base.py`: strict, `'self'`-only
(`default/script/style/font/connect-src 'self'`, `img-src 'self' data:`, `object-src 'none'`,
`base-uri 'self'`, `form-action 'self'`, `frame-ancestors 'none'`). No CDN, no `'unsafe-inline'`.
Verified against Django 5.2's admin templates (no inline `<script>`, no inline handlers) and the
project's one custom admin template (none). **`/api/schema/` (Swagger/ReDoc) is excluded**:
drf-spectacular emits inline `<script>`/`<style>`, loads bundles from `cdn.jsdelivr.net` and fonts
from Google Fonts; a self-only policy blanks both. They carry no CSP, as before.

**D2 — Report-only rollout (implemented).** `production.py` reads env `CSP_REPORT_ONLY`
(default `True`) and, when true, moves the policy to `CONTENT_SECURITY_POLICY_REPORT_ONLY` and sets
`CONTENT_SECURITY_POLICY = None`. Optional env `CSP_REPORT_URI` adds `report-uri`.
**Do not define a Django setting named `CSP_REPORT_ONLY`:** that is the pre-4.0 name; `django-csp`
4.x raises Error-level check `csp.E001` for it, which makes `manage.py migrate` exit 1 (reproduced),
and `docker-compose.prod.yml` runs `migrate` on boot. `csp` is in `INSTALLED_APPS` because that is
what registers the check.

**D3 — Storefront policy (implemented, report-only).** `frontend/nginx.conf` sends
`Content-Security-Policy-Report-Only` at server level with `always`. Production serves the SPA, API,
media and sockets from one origin (`https://chiz.com`, TLS terminated by an external proxy), so
`'self'` covers images and REST calls and only the WebSocket needs an explicit origin:

```
default-src 'self'; script-src 'self';
style-src 'self' https://cdnjs.cloudflare.com; font-src 'self' https://cdnjs.cloudflare.com;
img-src 'self' data: blob:; connect-src 'self' wss://chiz.com;
frame-src https://www.google.com;
object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

(In the file it is one line: a newline inside an nginx header value corrupts it.) The header must be
emitted from **one** place only: if the upstream TLS proxy also sends it, browsers apply both
policies and report twice. `chiz.com` is hardcoded, so staging hosts will log harmless violations.

## 3. Origin audit (what the storefront actually loads)

| Resource | Where found | Needs |
|---|---|---|
| Bootstrap Icons CSS | `index.html` → `cdnjs.cloudflare.com/.../bootstrap-icons/1.11.3/...` (**not** jsDelivr) | `style-src` cdnjs |
| Bootstrap Icons **font files** | `@font-face` in that CSS resolves to the same CDN | `font-src` cdnjs — *a `font-src 'self'` policy silently turns every icon into an empty box* |
| Vazirmatn | `/fonts/*.woff2`, same origin | none |
| Product/blog/brand images | serializers use `build_absolute_uri` → **API origin**, not the SPA's | `img-src 'self'` suffices in production (same origin); it would NOT on a split-origin deployment such as local dev (`:5173` vs `:8000`) |
| Admin image previews | `URL.createObjectURL` in `AdminProducts/Categories/Brands/Blog.jsx` | `img-src blob:` |
| REST calls | `VITE_API_BASE_URL` | `connect-src 'self'` (same origin in production) |
| Chat + notification sockets | `useChatWebSocket.js`, `NotificationContext.jsx` → `VITE_WS_URL` (API host) | `connect-src wss://chiz.com` (explicit: older browsers do not match ws(s) against `'self'`) |
| Contact page map | `Contact.jsx` `<iframe src="https://www.google.com/maps/embed...">` | `frame-src` google.com (falls back to `default-src` otherwise → blocked) |
| About page video | plain `<a href>` to YouTube, not an embed | none |
| Payment gateways | ZarinPal `StartPay`, Zibal `/start/`, IDPay `link`: all returned as `redirect_url`; `Checkout.jsx` does `window.location.href = ...` | **none** — top-level navigation is not restricted by these directives; no widget/iframe/XHR to any gateway. (`form-action` only governs form submits.) |
| JSON-LD | `<script type="application/ld+json">` | none (data block, not executed) |
| `eval`, `new Function`, workers, `<video>` | grepped `frontend/src` | none found |

## 4. Invariants

* No `'unsafe-inline'`, `'unsafe-eval'`, wildcard or bare scheme (`https:`) in the Django policy
  (`test_policy_never_allows_inline_eval_or_wildcards`).
* `frame-ancestors 'none'` and `X_FRAME_OPTIONS = "DENY"` state the same rule; both stay.
* `SECURE_SSL_REDIRECT` / HSTS are untouched; `upgrade-insecure-requests` stays off (it is the only
  CSP directive that could overlap with the redirect).
* A string for `EXCLUDE_URL_PREFIXES` would exclude every path (`csp.E002`); it is a list, tested.

## 5. Open questions / consequences

1. ~~Unknown production origins~~ Resolved: API, media and sockets are all `chiz.com`. The repo still
   pins none of this (no `VITE_API_BASE_URL` build arg in the Dockerfile/compose); it lives in the
   deploy environment. If `VITE_API_BASE_URL` ever moves to another host, `img-src`/`connect-src`
   must follow.
2. **Violation reports are invisible to ops unless `CSP_REPORT_URI` is set.** No collector is
   configured yet (`CSP_REPORT_URI` is unset by decision). Without one, "report-only" is observable only in a developer's own browser console.
3. Self-hosted Plausible (planned analytics) will need its origin in `script-src` and `connect-src`.
4. The Contact-page embed is a template leftover (New York coordinates). Replacing it with a link or
   static image would remove the only reason for `frame-src`.
5. Django 6.0 ships built-in CSP support; revisit `django-csp` when the project leaves 5.2.
6. Admin may log harmless style violations under `style-src 'self'` (e.g. widget-injected inline
   styles). Decide from reports; if needed prefer scoped relaxation over `'unsafe-inline'` globally.

## 6. Verification status

**Automated (done):** the nginx header was checked against a real nginx (config test, header on `/` and SPA fallback routes). `core/tests/test_csp.py` — header present with the exact directives on the admin
and a JSON endpoint; report-only switch; production values pass the security checks.

**Manual (NOT yet done; required before enforcing either policy).** With the storefront served
behind the D3 header and DevTools open, no CSP messages on: homepage; PDP (images,
Vazirmatn, icons); checkout through to the gateway redirect and the return; chat and notification
sockets connecting; Contact (map); an admin-SPA image upload preview; Django admin login, a list
view and an edit form with an image field. Then watch the report collector for a full traffic cycle
before setting `CSP_REPORT_ONLY=False` / switching nginx to the enforcing header.
