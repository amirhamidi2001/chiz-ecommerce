"""
core/ip_allowlist.py
────────────────────
Pure-stdlib helpers behind the admin IP allowlist (settings.ADMIN_IP_ALLOWLIST and
core.middleware.AdminIPAllowlistMiddleware). Kept free of Django imports so the settings
module can use the parsers at import time.

Entries are real IP addresses or CIDR ranges, matched with the `ipaddress` module, never
as strings: "::1" and "0:0:0:0:0:0:0:1" are the same address, "::ffff:203.0.113.5" is the
IPv4 address 203.0.113.5, and an office or VPN egress is usually a range, not one address.
"""

import ipaddress
from functools import lru_cache


def parse_ip_allowlist(value: str) -> list:
    """
    Parse a comma-separated env value into a list of validated entries (as written).

    Fails loudly at settings-import time: a typo that was silently dropped would shrink the
    allowlist and lock legitimate admins out, with the cause invisible until they report it.
    Host bits are rejected ("192.168.1.5/16" is almost certainly meant to be a single host or
    "192.168.0.0/16") rather than silently widened.
    """
    entries = []
    for raw in (value or "").split(","):
        entry = raw.strip()
        if not entry:
            continue
        try:
            ipaddress.ip_network(entry, strict=True)
        except ValueError as exc:
            raise ValueError(
                f"ADMIN_IP_ALLOWLIST entry {entry!r} is not a valid IP address or CIDR "
                f"range ({exc}). Use e.g. '203.0.113.5' or '198.51.100.0/24'."
            ) from None
        entries.append(entry)
    return entries


def parse_path_prefixes(value: str) -> list:
    """'api/dashboard, /x/' -> ['api/dashboard/', 'x/'] (no leading slash, one trailing slash)."""
    prefixes = []
    for raw in (value or "").split(","):
        prefix = raw.strip().strip("/")
        if prefix:
            prefixes.append(prefix + "/")
    return prefixes


@lru_cache(maxsize=32)
def compile_networks(entries: tuple) -> tuple:
    return tuple(ipaddress.ip_network(entry, strict=True) for entry in entries)


def parse_client_ip(raw):
    """An ipaddress object, or None if `raw` is missing or not a valid address (fail closed)."""
    if not raw:
        return None
    try:
        ip = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped  # "::ffff:203.0.113.5" must match an IPv4 allowlist entry
    return ip


def ip_in_allowlist(ip, entries) -> bool:
    return any(ip in network for network in compile_networks(tuple(entries)))
