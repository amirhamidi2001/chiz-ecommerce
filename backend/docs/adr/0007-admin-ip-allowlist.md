# ADR 0007 — Admin access restriction by network origin (IP allowlist)

| | |
|---|---|
| **Status** | Accepted: application layer implemented, **off by default**; proxy layer and prerequisites below are ops actions |
| **Date** | 2026-12-08 |
| **Scope** | `core/middleware.py`, `core/ip_allowlist.py`, `core/settings/{base,production}.py`, `core/urls.py`, `core/tests/test_middleware.py` |
| **Related** | ADR 0006 (account lockout), ADR 0005 (CSP) |

## Decision

A second control for the Django admin that does not depend on credentials: only listed networks can reach it at all.

* **Application layer (done):** `AdminIPAllowlistMiddleware`, active only when `ADMIN_IP_ALLOWLIST` is non-empty.
* **Proxy layer (ops, recommended as the primary):** refuse at the reverse proxy before Django is involved (§3).
* **Off by default.** Empty = the middleware does nothing, so an unset or mistyped variable can never lock every admin
  out of a deployment they cannot reach. Production logs a warning at boot while it is empty.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `ADMIN_IP_ALLOWLIST` | empty (off) | Comma-separated IPs / CIDR ranges, e.g. `203.0.113.5,198.51.100.0/24,2001:db8::/32`. A typo or host bits (`192.168.1.5/16`) **stop startup** instead of being dropped (a dropped entry silently shrinks the list and locks people out). |
| `ADMIN_URL` | `admin/` | Where the admin is mounted. Now defined in settings (it was in `core/urls.py`), so the route and the protected prefix cannot drift. |
| `ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES` | empty | More prefixes behind the same list, e.g. `api/dashboard/` (§5). |
| `TRUST_X_FORWARDED_FOR` | `false` | Read the client address from `X-Forwarded-For`. Only with the prerequisites in §2. |
| `TRUSTED_PROXY_COUNT` | `1` | Trusted proxies that append to `X-Forwarded-For` (client→nginx→Daphne = 1; client→CDN→nginx→Daphne = 2). |

## Where this differs from the original proposal, and why

1. **`settings.ADMIN_URL` did not exist** (`ADMIN_URL` lived in `core/urls.py`), so the proposed middleware would have raised `AttributeError` on every request.
2. **Left-most `X-Forwarded-For` is spoofable.** Proxies *append*, so the left entry is whatever the client sent: with nginx's usual `$proxy_add_x_forwarded_for`, a client sending `X-Forwarded-For: <allowed ip>` is believed. Reproduced live (below). The trustworthy entry is the Nth from the **right** (`TRUSTED_PROXY_COUNT`).
3. **Real address matching**, not string comparison: CIDR ranges, IPv6 in any spelling, IPv4-mapped IPv6. An address that cannot be parsed is **denied** (fail closed).
4. **Dual sync/async middleware.** A sync-only one makes Django hop to a thread for every request under Daphne, even with the feature off.
5. **Path match** normalises the trailing slash (`/admin` is covered, `/administrator/` is not mistaken for it) and uses `path_info`.
6. **No directives added to `frontend/nginx.conf`.** It is the only nginx in the repo and serves just the SPA (a single `location /`); admin traffic never passes through it, so commented-out `allow/deny` there could never take effect. The enforcing proxy is the external one (§3).

## 1. Verified behaviour (real Daphne, real nginx as the proxy, distinct loopback source addresses)

| Scenario | Result |
|---|---|
| Allowlist = A; request from A / from B | **200 / 403 "Access denied."** |
| Same request from B, storefront `/api/blog/tags/`, `/sitemap.xml`, `/api/schema/` | **200** (non-admin paths unaffected) |
| Allowlist empty, request from anyone | 200 (no-op default) |
| Trust off (default), B forges `X-Forwarded-For: A` | **403** (header ignored) |
| Trust on, behind nginx, B forges `X-Forwarded-For: A`: nginx *append* and *overwrite* modes | **403 / 403** |
| **Original left-most logic**, same nginx (append), B forges `X-Forwarded-For: A` | **200: allowlist bypassed** |
| Trust on, but Daphne reached directly (no proxy), B forges `X-Forwarded-For: A` | **200: bypassed** (§2) |

Automated: `core/tests/test_middleware.py` (51 tests; 11 deliberate regressions each fail it, including the left-most logic).

## 2. Prerequisite for `TRUST_X_FORWARDED_FOR=true`: the proxy must be the ONLY way in

**`docker-compose.prod.yml` publishes Daphne as `ports: "8000:8000"` (all interfaces).** Anyone who can reach port 8000 skips the proxy entirely and can send any `X-Forwarded-For` they like, which defeats both this middleware (with trust on) and any proxy-layer rule. Before enabling either:

* bind it to the proxy only: `"127.0.0.1:8000:8000"` (proxy on the same host), or drop `ports:` and attach the proxy to the compose network, **or** firewall port 8000 from the internet. I did not change the compose file: if your proxy runs on another host, binding to localhost would break it.
* confirm from outside: `curl http://<server-ip>:8000/api/health/` must fail.

With trust **off**, none of this applies to the app layer (it uses the TCP peer), but then behind a proxy the peer is the proxy's address, so the allowlist would have to contain the proxy, which is not useful. Behind a proxy, use trust **on** *and* close 8000.

## 3. Proxy layer (ops must populate; nothing here ships enabled)

Use real office/VPN ranges. The `<…>` placeholders are deliberately invalid so a pasted-but-unedited block fails loudly instead of looking functional. The `ADMIN_URL` path in the proxy must match the setting. The nginx syntax below was checked against a real nginx (config test + allowed/denied/`/admin` requests).

```nginx
# Set the header from the address nginx itself saw (overwrite), so the client cannot supply it.
#   proxy_set_header X-Forwarded-For $remote_addr;      # 1 proxy => TRUSTED_PROXY_COUNT=1
#
# location ^~ /admin/ {                 # ^~ so no regex location can override it
#     allow <OFFICE_OR_VPN_CIDR>;
#     allow <SECOND_CIDR_IF_ANY>;
#     deny  all;
#     proxy_pass http://backend:8000;   # must be a real proxy_pass: `return` runs BEFORE allow/deny
#     proxy_set_header Host $host;
#     proxy_set_header X-Forwarded-For $remote_addr;
# }
```

A request to `/admin` (no slash) is answered with nginx's own 301 to `/admin/`, which is then denied. Behind a CDN, `$remote_addr` is the CDN: use the `realip` module with the CDN's ranges, and set `TRUSTED_PROXY_COUNT` accordingly. Caddy has an equivalent (`remote_ip` / `client_ip` matchers); I did not test Caddy, check its trusted-proxies semantics before relying on it.

## 4. Rollout and recovery

1. Close port 8000 (§2); set `TRUST_X_FORWARDED_FOR=true`, `TRUSTED_PROXY_COUNT`, and the proxy's `X-Forwarded-For` handling.
2. From an allowed network, confirm the admin works; from a phone off the VPN, confirm 403.
3. Set `ADMIN_IP_ALLOWLIST` including **at least two** reliable egress ranges and a fallback (a second office, a bastion). Restart.
4. Lockout recovery is an environment edit and restart on the server (no admin access needed); keep a person who can do that. A VPN/ISP address change is the usual cause.

Blocked attempts log `Blocked admin request from <ip>` at WARNING (`core.middleware`).

## 5. Known limits and follow-ups

* **The React admin panel is not covered by default.** It uses `/api/dashboard/` (staff-only, full create/update/delete). Restricting only the Django admin leaves a stolen staff credential usable from anywhere through that API. Opt in with `ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES=api/dashboard/` (and mirror it at the proxy) once you have confirmed all staff work from the allowed networks. This is the largest gap in the feature as specified.
* **2FA is the better fit for a distributed team without a VPN** (an IP list needs stable addresses). TOTP for staff accounts (`django-otp` or similar) is a legitimate alternative or addition; **not built here**. Note it protects the credential, whereas this protects reachability: they are complementary.
* An allowlist does not help if a listed network is itself compromised (shared office Wi-Fi, a VPN with weak auth).
* **Adjacent finding (not fixed):** DRF's `NUM_PROXIES` is unset, so `get_ident()` uses the entire `X-Forwarded-For` value as the throttle identity: one client sending a different header each time gets a fresh identity each time (shown: `REMOTE_ADDR` fixed, `X-Forwarded-For: 10.9.9.0/1/2` produced three identities). The per-IP throttles (including `AuthSensitiveRateThrottle`) are bypassable the same way. Setting `NUM_PROXIES` to the proxy count (the same number as `TRUSTED_PROXY_COUNT`) addresses it.
* Production sets `SECURE_SSL_REDIRECT = True` and no `SECURE_PROXY_SSL_HEADER`: confirm how HTTPS reaches Daphne, since that decides what the app sees from the proxy.
