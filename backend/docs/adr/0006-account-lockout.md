# ADR 0006 — Account lockout (django-axes), scoped to password login

| | |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-06 |
| **Scope** | `requirements.txt`, `core/settings/base.py` (`AXES_*`), `accounts/lockout.py`, `LoginView`, `accounts/tests/test_views.py` |
| **Related** | Epic 2 Task 2.4.1.4 (`AuthSensitiveRateThrottle`), Task 2.1.2.3 (`OTP_MAX_VERIFICATION_ATTEMPTS`) |

## Decision

`django-axes==9.1.0`: **5 failures per account, 1-hour cool-off, counter cleared on success**, enforced on the
email/password `LoginView` and (automatically) the Django admin login. It sits behind the existing per-IP
throttle (10/min): the throttle slows a client; lockout protects the *account*.

**Lockout key = the attempted account (`AXES_LOCKOUT_PARAMETERS = ["username"]`), not the IP.** IP keying is bypassed
by rotating addresses and is a denial of service in itself (one shared NAT/corporate IP locks out everyone behind
it). Account keying catches a distributed attacker on one account. **Cost:** anyone who knows an email can lock that
account for the cool-off; the per-IP throttle only bounds how fast one source can do it. Non-existent emails lock
identically, so lockout does not reveal which emails are registered (tested). axes' own check `axes.W006`
objects to a username-only key; it is silenced in `SILENCED_SYSTEM_CHECKS` because this is deliberate.

## What "axes just works on SimpleJWT" got wrong (found by testing, not assumed)

1. **Enforcement works, reporting doesn't.** SimpleJWT calls `authenticate(request, ...)`, so the backend vetoes
   locked accounts (even with the right password). But `AxesMiddleware` builds its response from a flag on the Django
   `HttpRequest`; DRF passes the backend its own `Request`, so the flag never arrives. Result without a fix: a locked
   user is told `401 "no active account found"`. `LoginView` now asks `AxesProxyHandler.is_allowed()` (the same check the
   backend uses) and answers **429** `{"detail", "code": "account_locked", "retry_after"}` + `Retry-After`, in the shape
   `Login.jsx` already renders. (axes' default lockout status is 429, not 403, since 6.0.)
2. **`AXES_RESET_ON_SUCCESS` never fires on the JWT path.** axes resets on Django's `user_logged_in` signal; SimpleJWT
   never sends it. `LoginView` calls `reset_failures()` itself. Without this, failures accumulate across successful logins.
3. **Admin failures were silently unrecorded.** The admin form posts `username`; JWT login posts `email`. With
   `USERNAME_FIELD = "email"` axes saw `Username is None` and stored nothing. `AXES_USERNAME_CALLABLE` reads either, so
   API and admin share one counter per email (tested).

`AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False` (axes default is True): the lock lasts one hour from the failure
that triggered it. With the default, every attempt made *while locked* restarts the clock, so a user who keeps retrying
extends their own lockout and a poller can hold an account locked indefinitely.

## OTP verification is deliberately not wired into axes (option b)

`OTPVerifyView` never calls `authenticate()`, so there is nothing for axes to hook; forcing it in would mean
hand-rolling the same bookkeeping on a flow that already has purpose-built limits:
a code dies after `OTP_MAX_VERIFICATION_ATTEMPTS` (5) wrong guesses, checked *before* the code is compared, and
`PhoneOTPRequestThrottle` allows 3 new codes per phone per 10 minutes.

**Residual, stated plainly:** the 5-guess budget is per *code*, and a new code is a new budget. The request throttle
bounds that to at most 3 codes x 5 guesses = **15 guesses per phone per 10 minutes** (about 2,000/day) against a
10^6 code space, roughly a 0.2% chance per day of guessing a given number's code if the attacker keeps asking. There is
no cumulative per-phone lockout. If that is not acceptable, the fix is a per-phone verify counter or a longer request
window, not axes. The two surfaces are independent by design: locking a password login does not block that user's OTP
login (tested), which also limits the lockout-as-DoS exposure.

## Operational notes

* axes tables (`AccessAttempt`, `AccessLog`, ...) come from axes' own migrations, applied by the normal `migrate`;
  the project needs none. `makemigrations --check` is clean.
* Client IP in axes records is `REMOTE_ADDR` (`django-ipware` is not installed; it would trust a spoofable
  `X-Forwarded-For` by default). Behind a reverse proxy that is the proxy's address, which is cosmetic here because
  lockout does not use the IP. Revisit if IP-based reporting matters.
* The remaining-time figure reads `AccessAttempt` (default database handler). Switching `AXES_HANDLER` means updating
  `accounts/lockout.py:seconds_until_unlock`.
* Unlocking a user early: `python manage.py axes_reset_username <email>` or the admin. A successful password *reset*
  does not clear a lock; users wait out the cool-off or an admin resets them (possible follow-up).
* Any new code that calls `authenticate()` must pass `request`, or axes raises `AxesBackendRequestParameterRequired`.
  Today nothing in the project calls it directly.
