"""
core/sentry_scrubbing.py
────────────────────────
Last-line removal of personal data and secrets from everything sent to Sentry.

``send_default_pii=False`` is not enough on its own: it does not touch log
message arguments (several existing ``logger.error`` calls include a phone
number), exception messages (PostgreSQL's "Key (email)=(...) already exists"),
or URLs (the Kavenegar API key is part of the request path).

LIMIT: this matches patterns. It cannot recognise a customer's name or street
address inside free text, so never put those in a log or exception message.
"""

import re

FILTERED = "[Filtered]"

_PATTERNS = (
    # PostgreSQL error detail quotes row data, e.g. "Failing row contains (...)"
    # with every column of an order: name, address, phone.
    (re.compile(r"(DETAIL:\s+)(?!\[Filtered\])[\s\S]+"), r"\1" + FILTERED),
    # Iranian mobile numbers: 09xxxxxxxxx, +989xxxxxxxxx, 00989..., 989...
    # (\d also matches Persian and Arabic-Indic digits).
    (
        re.compile(
            r"(?<![A-Za-z0-9])(?:\+[9۹٩][8۸٨]|[0۰٠]{2}[9۹٩][8۸٨]|[9۹٩][8۸٨]|[0۰٠])[9۹٩]\d{9}(?!\d)"
        ),
        FILTERED,
    ),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), FILTERED),
    # Kavenegar: https://api.kavenegar.com/v1/<API KEY>/sms/send.json
    (re.compile(r"(api\.kavenegar\.com(?::\d+)?/v1/)[^/\s'\"]+"), r"\1" + FILTERED),
    # Any query string on a URL or path (tokens, payment authority, search terms).
    (re.compile(r"((?:https?://|wss?://|/)[^\s?'\"]*)\?[^\s'\"]+"), r"\1?" + FILTERED),
)


def scrub_text(text):
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _scrub(value):
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(item) for item in value]
    return value


def scrub_event(event, hint=None):
    """``before_send`` and ``before_send_transaction`` hook."""
    request = event.get("request")
    if request:
        for key in ("data", "cookies", "query_string"):
            request.pop(key, None)
    event.pop("user", None)
    for key, value in list(event.items()):
        # "timestamp" etc. are not strings once serialised, but must stay intact.
        if key not in ("event_id", "timestamp", "start_timestamp"):
            event[key] = _scrub(value)
    return event


def scrub_breadcrumb(crumb, hint=None):
    """``before_breadcrumb`` hook (outgoing HTTP, cache and SQL trails)."""
    data = crumb.get("data")
    if isinstance(data, dict):
        data.pop("http.query", None)
        data.pop("http.fragment", None)
    for key in ("message", "data"):
        if key in crumb:
            crumb[key] = _scrub(crumb[key])
    return crumb
