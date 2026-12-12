"""
core/tests/test_middleware.py
─────────────────────────────
AdminIPAllowlistMiddleware (core/middleware.py) and the parsers behind it
(core/ip_allowlist.py). Design and deployment prerequisites:
backend/docs/adr/0007-admin-ip-allowlist.md.

Most tests go through the real middleware stack with the Django test client, setting the
connecting address via REMOTE_ADDR exactly as Daphne would, so what is asserted is what a
real request would meet. Addresses are RFC 5737/3849 documentation ranges.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from asgiref.sync import iscoroutinefunction
from django.http import HttpRequest, HttpResponse
from django.urls import reverse

from core.ip_allowlist import (
    ip_in_allowlist,
    parse_client_ip,
    parse_ip_allowlist,
    parse_path_prefixes,
)
from core.middleware import AdminIPAllowlistMiddleware

ALLOWED = "203.0.113.10"  # an "office" address that is on the allowlist
OUTSIDER = "198.51.100.66"  # everyone else
DENIED_BODY = b"Access denied."
BACKEND_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture
def admin_path():
    return reverse("admin:login")


def get(client, path, ip, **extra):
    return client.get(path, REMOTE_ADDR=ip, **extra)


# ─── 1. Safe default: empty allowlist = the middleware does nothing ───────────
@pytest.mark.django_db
class TestEmptyAllowlistIsANoOp:
    def test_default_setting_is_empty(self, settings):
        assert settings.ADMIN_IP_ALLOWLIST == []

    @pytest.mark.parametrize("ip", [ALLOWED, OUTSIDER, "10.0.0.1", "2001:db8::1"])
    def test_admin_is_never_blocked_from_any_address(self, client, admin_path, ip):
        response = get(client, admin_path, ip)
        assert response.status_code == 200
        assert response.content != DENIED_BODY

    def test_a_missing_remote_addr_is_not_blocked_either(self, client, admin_path):
        assert client.get(admin_path, REMOTE_ADDR="").status_code == 200


# ─── 2. Populated allowlist: allowed passes, others get 403 ──────────────────
@pytest.mark.django_db
class TestPopulatedAllowlist:
    @pytest.fixture(autouse=True)
    def _allowlist(self, settings):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]

    def test_allowed_address_reaches_the_admin(self, client, admin_path):
        response = get(client, admin_path, ALLOWED)
        assert response.status_code == 200
        assert b"login" in response.content.lower()

    def test_other_address_is_rejected_with_403(self, client, admin_path):
        response = get(client, admin_path, OUTSIDER)
        assert response.status_code == 403
        assert response.content == DENIED_BODY

    def test_every_admin_url_is_covered_not_only_the_login_page(self, client):
        for path in (
            "/admin/",
            "/admin/login/",
            "/admin/shop/product/",
            "/admin/jsi18n/",
        ):
            assert get(client, path, OUTSIDER).content == DENIED_BODY, path

    def test_post_to_the_login_form_is_blocked_too(self, client, admin_path):
        response = client.post(
            admin_path, {"username": "a@b.test", "password": "x"}, REMOTE_ADDR=OUTSIDER
        )
        assert response.status_code == 403

    def test_admin_path_without_trailing_slash_is_blocked_not_redirected(self, client):
        response = get(client, "/admin", OUTSIDER)
        assert response.status_code == 403  # not APPEND_SLASH's 301

    def test_a_similarly_named_path_is_not_mistaken_for_the_admin(self, client):
        response = get(client, "/administrator/", OUTSIDER)
        assert response.content != DENIED_BODY  # a normal 404 from the URL resolver

    def test_blocked_attempts_are_logged(self, client, admin_path, caplog):
        with caplog.at_level("WARNING", logger="core.middleware"):
            get(client, admin_path, OUTSIDER)
        assert OUTSIDER in caplog.text

    def test_it_protects_exactly_where_the_admin_is_mounted(self, settings):
        # The route and the middleware read the same setting, so they cannot drift apart.
        assert reverse("admin:index").startswith("/" + settings.ADMIN_URL)

    def test_a_custom_admin_url_moves_the_protected_prefix_with_it(
        self, client, settings
    ):
        settings.ADMIN_URL = "ops-console-7f3a/"
        assert get(client, "/ops-console-7f3a/login/", OUTSIDER).content == DENIED_BODY
        # ...and the old default is no longer treated as the admin (it is just a 404 now)
        assert get(client, "/admin/login/", OUTSIDER).content != DENIED_BODY


class TestAddressMatching:
    def test_cidr_ranges(self, settings):
        settings.ADMIN_IP_ALLOWLIST = ["198.51.100.0/24"]
        assert ip_in_allowlist(
            parse_client_ip("198.51.100.200"), settings.ADMIN_IP_ALLOWLIST
        )
        assert not ip_in_allowlist(
            parse_client_ip("198.51.101.1"), settings.ADMIN_IP_ALLOWLIST
        )

    def test_ipv6_matches_whatever_textual_form_is_used(self):
        allow = ["2001:db8::1"]
        assert ip_in_allowlist(
            parse_client_ip("2001:0db8:0000:0000:0000:0000:0000:0001"), allow
        )
        assert not ip_in_allowlist(parse_client_ip("2001:db8::2"), allow)

    def test_ipv4_mapped_ipv6_matches_an_ipv4_entry(self):
        assert ip_in_allowlist(parse_client_ip("::ffff:203.0.113.10"), [ALLOWED])

    def test_families_never_cross_match(self):
        assert not ip_in_allowlist(parse_client_ip("2001:db8::1"), ["203.0.113.0/24"])

    def test_unparsable_addresses_are_none_so_they_fail_closed(self):
        for raw in (
            None,
            "",
            "not-an-ip",
            "203.0.113.10:8080",
            "203.0.113.10, 1.2.3.4",
        ):
            assert parse_client_ip(raw) is None

    @pytest.mark.django_db
    def test_an_unparsable_client_address_is_denied_when_the_allowlist_is_active(
        self, client, admin_path, settings
    ):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]
        for raw in ("", "garbage", "203.0.113.10:8080"):
            assert client.get(admin_path, REMOTE_ADDR=raw).status_code == 403, raw


# ─── 3. Non-admin paths are never affected ───────────────────────────────────
@pytest.mark.django_db
class TestNonAdminPathsAreNeverAffected:
    @pytest.mark.parametrize(
        "path", ["/api/blog/tags/", "/api/schema/", "/sitemap.xml", "/api/blog/", "/"]
    )
    def test_reachable_from_any_address_whatever_the_allowlist(
        self, client, settings, path
    ):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]
        for ip in (ALLOWED, OUTSIDER, "2001:db8::99"):
            assert get(client, path, ip).content != DENIED_BODY, (path, ip)

    def test_storefront_api_returns_its_normal_response_to_outsiders(
        self, client, settings
    ):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]
        assert get(client, "/api/blog/tags/", OUTSIDER).status_code == 200

    def test_the_dashboard_api_is_not_covered_by_default(self, client, settings):
        # Deliberate default (see ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES): documents the gap.
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]
        assert get(client, "/api/dashboard/", OUTSIDER).content != DENIED_BODY

    def test_extra_prefixes_extend_the_same_allowlist_to_the_dashboard_api(
        self, client, settings
    ):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]
        settings.ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES = parse_path_prefixes(
            "api/dashboard"
        )
        assert get(client, "/api/dashboard/anything/", OUTSIDER).content == DENIED_BODY
        assert get(client, "/api/dashboard/anything/", ALLOWED).content != DENIED_BODY
        assert get(client, "/api/blog/tags/", OUTSIDER).status_code == 200  # still open


# ─── 4. X-Forwarded-For: ignored by default; right-most N when trusted ───────
@pytest.mark.django_db
class TestForwardedForDefaultIsIgnored:
    @pytest.fixture(autouse=True)
    def _allowlist(self, settings):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]

    def test_default_does_not_trust_the_header(self, settings):
        assert settings.TRUST_X_FORWARDED_FOR is False

    def test_a_client_supplied_header_cannot_claim_an_allowed_address(
        self, client, admin_path
    ):
        response = get(client, admin_path, OUTSIDER, HTTP_X_FORWARDED_FOR=ALLOWED)
        assert response.status_code == 403

    def test_remote_addr_decides_even_when_the_header_says_otherwise(
        self, client, admin_path
    ):
        response = get(client, admin_path, ALLOWED, HTTP_X_FORWARDED_FOR=OUTSIDER)
        assert response.status_code == 200


@pytest.mark.django_db
class TestForwardedForWhenTrusted:
    PROXY = "10.0.0.2"  # the reverse proxy: what REMOTE_ADDR is at Django

    @pytest.fixture(autouse=True)
    def _trust(self, settings):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]
        settings.TRUST_X_FORWARDED_FOR = True
        settings.TRUSTED_PROXY_COUNT = 1

    def test_the_address_the_proxy_recorded_is_used(self, client, admin_path):
        assert (
            get(
                client, admin_path, self.PROXY, HTTP_X_FORWARDED_FOR=ALLOWED
            ).status_code
            == 200
        )
        assert (
            get(
                client, admin_path, self.PROXY, HTTP_X_FORWARDED_FOR=OUTSIDER
            ).status_code
            == 403
        )

    def test_without_the_header_the_peer_itself_is_the_client(self, client, admin_path):
        assert get(client, admin_path, ALLOWED).status_code == 200
        assert get(client, admin_path, OUTSIDER).status_code == 403

    def test_a_forged_left_most_entry_cannot_impersonate_an_allowed_address(
        self, client, admin_path
    ):
        # nginx's usual `$proxy_add_x_forwarded_for` APPENDS the address it saw. The attacker
        # sends "X-Forwarded-For: <allowed ip>" and the proxy turns it into the value below.
        header = f"{ALLOWED}, {OUTSIDER}"
        assert header.split(",")[0].strip() == ALLOWED  # a left-most reader is fooled
        response = get(client, admin_path, self.PROXY, HTTP_X_FORWARDED_FOR=header)
        assert (
            response.status_code == 403
        )  # the entry the proxy appended is what counts

    def test_two_trusted_proxies_means_the_second_entry_from_the_right(
        self, client, admin_path, settings
    ):
        settings.TRUSTED_PROXY_COUNT = 2  # client -> CDN -> nginx -> Daphne
        forged_then_real = f"{OUTSIDER}, {ALLOWED}, 192.0.2.50"  # [forged, client, cdn]
        assert (
            get(
                client, admin_path, self.PROXY, HTTP_X_FORWARDED_FOR=forged_then_real
            ).status_code
            == 200
        )
        impostor = f"{ALLOWED}, {OUTSIDER}, 192.0.2.50"
        assert (
            get(
                client, admin_path, self.PROXY, HTTP_X_FORWARDED_FOR=impostor
            ).status_code
            == 403
        )

    def test_fewer_hops_than_trusted_proxies_fails_closed(
        self, client, admin_path, settings
    ):
        settings.TRUSTED_PROXY_COUNT = 2
        assert (
            get(
                client, admin_path, self.PROXY, HTTP_X_FORWARDED_FOR=ALLOWED
            ).status_code
            == 403
        )

    def test_an_unparsable_forwarded_entry_fails_closed(self, client, admin_path):
        for header in ("garbage", f"{ALLOWED}:443", " , "):
            assert (
                get(
                    client, admin_path, self.PROXY, HTTP_X_FORWARDED_FOR=header
                ).status_code
                == 403
            ), header


# ─── 5. Both execution modes (Daphne runs the async path) ────────────────────
class TestSyncAndAsyncModes:
    def _request(self, ip):
        request = HttpRequest()
        request.path_info = "/admin/login/"
        request.META["REMOTE_ADDR"] = ip
        return request

    def test_sync_chain(self, settings):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]
        middleware = AdminIPAllowlistMiddleware(lambda request: HttpResponse("ok"))
        assert not iscoroutinefunction(middleware)
        assert middleware(self._request(ALLOWED)).content == b"ok"
        assert middleware(self._request(OUTSIDER)).status_code == 403

    @pytest.mark.asyncio
    async def test_async_chain(self, settings):
        settings.ADMIN_IP_ALLOWLIST = [ALLOWED]

        async def get_response(request):
            return HttpResponse("ok")

        middleware = AdminIPAllowlistMiddleware(get_response)
        assert iscoroutinefunction(
            middleware
        )  # no thread hop is forced on the async stack
        assert (await middleware(self._request(ALLOWED))).content == b"ok"
        assert (await middleware(self._request(OUTSIDER))).status_code == 403

    def test_registered_early_but_after_cors_and_security(self, settings):
        order = settings.MIDDLEWARE
        position = order.index("core.middleware.AdminIPAllowlistMiddleware")
        assert order.index("corsheaders.middleware.CorsMiddleware") < position
        assert order.index("django.middleware.security.SecurityMiddleware") < position
        # ...and ahead of everything that does real per-request work
        for later in (
            "django.contrib.sessions.middleware.SessionMiddleware",
            "django.contrib.auth.middleware.AuthenticationMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
        ):
            assert position < order.index(later)


# ─── 6. Configuration parsing and env wiring ─────────────────────────────────
class TestConfigurationParsing:
    def test_parses_addresses_and_ranges_tolerating_whitespace_and_blanks(self):
        assert parse_ip_allowlist(
            " 203.0.113.10 ,198.51.100.0/24,, 2001:db8::/32 "
        ) == [
            "203.0.113.10",
            "198.51.100.0/24",
            "2001:db8::/32",
        ]

    def test_empty_is_an_empty_list(self):
        assert parse_ip_allowlist("") == []
        assert parse_ip_allowlist(" , ,") == []

    @pytest.mark.parametrize(
        "bad",
        [
            "not-an-ip",
            "203.0.113.10, 198.51.100.0/24x",
            "203.0.113.999",
            "192.168.1.5/16",
        ],
    )
    def test_a_bad_entry_raises_instead_of_being_silently_dropped(self, bad):
        with pytest.raises(ValueError, match="ADMIN_IP_ALLOWLIST"):
            parse_ip_allowlist(bad)

    def test_path_prefixes_are_normalised(self):
        assert parse_path_prefixes(" api/dashboard , /x/ ,") == ["api/dashboard/", "x/"]

    def _settings_from_env(self, **env):
        code = (
            "import json, django; django.setup(); from django.conf import settings as s;"
            "from django.urls import reverse;"
            "print(json.dumps([s.ADMIN_IP_ALLOWLIST, s.TRUST_X_FORWARDED_FOR, s.TRUSTED_PROXY_COUNT,"
            " s.ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES, s.ADMIN_URL, reverse('admin:index')]))"
        )
        full_env = {**os.environ, "DJANGO_SETTINGS_MODULE": "core.settings.development"}
        for key in (
            "ADMIN_IP_ALLOWLIST",
            "TRUST_X_FORWARDED_FOR",
            "TRUSTED_PROXY_COUNT",
            "ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES",
            "ADMIN_URL",
        ):
            full_env.pop(key, None)
        full_env.update(env)
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=BACKEND_DIR,
            env=full_env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_environment_variables_reach_the_settings(self):
        result = self._settings_from_env(
            ADMIN_IP_ALLOWLIST="203.0.113.10, 198.51.100.0/24",
            TRUST_X_FORWARDED_FOR="true",
            TRUSTED_PROXY_COUNT="2",
            ADMIN_IP_ALLOWLIST_EXTRA_PREFIXES="api/dashboard",
            ADMIN_URL="ops-7f3a/",
        )
        assert result.returncode == 0, result.stderr
        allowlist, trust, count, extra, admin_url, mounted_at = json.loads(
            result.stdout.strip().splitlines()[-1]
        )
        assert allowlist == ["203.0.113.10", "198.51.100.0/24"]
        assert (trust, count, extra, admin_url) == (
            True,
            2,
            ["api/dashboard/"],
            "ops-7f3a/",
        )
        # the route itself follows the setting (it used to read its own copy in core/urls.py)
        assert mounted_at == "/ops-7f3a/"

    def test_unset_environment_gives_the_safe_defaults(self):
        result = self._settings_from_env()
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout.strip().splitlines()[-1]) == [
            [],
            False,
            1,
            [],
            "admin/",
            "/admin/",
        ]

    def test_an_invalid_allowlist_stops_the_application_at_startup(self):
        result = self._settings_from_env(ADMIN_IP_ALLOWLIST="203.0.113.10, oops")
        assert result.returncode != 0
        assert "ADMIN_IP_ALLOWLIST" in result.stderr
