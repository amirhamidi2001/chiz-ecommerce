# ADR 0010 — One notify() entry point for event notifications

| | |
|---|---|
| **Status** | **Accepted** (recorded retroactively 2026-12-24) |
| **Date** | 2026-12-24 (date of this record, not of the original decision) |
| **Epic / task** | Epic 16 (Task 16.1.1.4; senders in Features 16.3 and 16.4) |
| **Scope** | `notifications/`, and the callers in `order/`, `payments/`, `shipping/`, `shop/`, `cart/`, `accounts/` |

---

## 1. Context

Order status, back-in-stock, price drop and similar events each need templates, channel choice, the
user's preferences and a delivery log. Sending from each feature would repeat all four.

## 2. Decision

* Event notifications go through `notify(user, event, context, channels=None)` in
  `notifications/services.py`. It picks channels from the event and `Profile` preferences, renders the
  database template, sends, and writes a `NotificationLog` row per attempt.
* **`notify()` never raises.** It catches `Exception` broadly at the setup and per-channel boundary, and
  guards the log write in its own savepoint. A failed SMS must not roll back an order.
* This breadth is **specific to this layer.** It is not a pattern for business logic.
* Callers inside a transaction send through `transaction.on_commit`.
* Email is queued to Celery (`QUEUED`, then `SENT` or `FAILED`). A clean SMS failure gets a bounded
  Celery retry; OTP codes are never retried because they expire.

### Deliberate or current exceptions to the single entry point

* OTP codes are sent by `accounts/services/otp.py` directly through `get_sms_provider()`: the caller
  needs to know whether the send worked.
* The welcome and password-reset emails queue `send_notification_email_task` directly from
  `accounts/views.py`.

## 3. Alternatives considered

* **Send from each feature:** rejected for the duplication and uneven error handling above.
* **Let exceptions propagate:** provider outages would become business-operation failures.
* **A signal-only bus:** signals still trigger some calls, but dispatch stays one explicit function.

## 4. Consequences and tradeoffs

* Failures are quiet for the caller. `NotificationLog` and the `notifications` logger are where to look.
* A new event must be added to a preference group (`ORDER_UPDATE_EVENTS`, `PROMOTION_EVENTS` or
  `TRANSACTIONAL_EMAIL_EVENTS`) and given a template, or it silently goes nowhere for users with a profile.
* **Known gap:** the default channel selection never includes `IN_APP`, and I found no production caller
  passing `channels=`. So the in-app feed and bell (Feature 16.4) receive nothing from these events.
